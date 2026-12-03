---
layout: deep-dive
title: "Deep dive: streaming LLM failover"
parent: llm-provider-failover
media: llm-provider-failover
---

{% include video.html name="internals" caption="Seven requests through the failover client: breaker states, the first-chunk timeout and the commit counter." alt="Animated walkthrough of the failover loop, circuit breakers and commit counter across seven scenarios" %}

This page covers how the failover path works inside, the decisions behind it, two bugs that shaped it, and what it deliberately does not do. The code excerpts come from the public example, a from-scratch re-implementation on fake providers. It has no dependencies and 30 offline tests.

## Where the original stopped and the example goes further

I should be precise about what ran in production and what is new here.

The production version was a **per-request, single-shot fallback**. If the primary provider failed and nothing had been written to the client, the request was retried once on the backup. There was no shared state between requests. Every request paid the cost of discovering the outage again, which in the worst case meant a full first-chunk timeout.

The example adds a **three-state circuit breaker per provider**, which is the natural next step. Once a provider has failed a few times in a row, it is skipped without being called. Requests stop paying the timeout tax during an outage. The commit rule, the timeout handling and the credential isolation are the same ideas as the original, written again from scratch.

## Decision 1: the commit counter is the only failover gate

The whole design hangs on one question asked at the moment of failure: *could the user already have seen something?* If not, a retry elsewhere is invisible. If so, a retry elsewhere produces a spliced answer. One model's opening is glued to another model's different answer, often with repeated or contradictory content.

There are smarter-sounding options. You could buffer the first N tokens before releasing anything. You could also try to "resume" on the backup by passing it the partial text. I rejected both:

- **Buffering** gives back exactly the latency that streaming exists to hide. It also only moves the problem: a failure after the buffer is released still has to be handled.
- **Resuming** asks a different model to continue another model's sentence. The result reads like a different author picked up the pen mid-thought, and it is untestable in any meaningful sense.

So the client's loop is short, and the commit check is the only branch that matters:

```python
except (ProviderError, TimeoutError) as error:
    route.breaker.record_failure()
    match (tracker.committed, error):
        case (0, TimeoutError()):
            outcome = "timed-out"
        case (0, _):
            outcome = "failed"
        case _:
            attempts.append(Attempt(name, "interrupted", str(error)))
            raise StreamInterrupted(name, tracker.committed, attempts) from error
    attempts.append(Attempt(name, outcome, str(error)))
    continue
```

A mid-stream failure still counts against the provider's breaker. The request cannot be saved, but the evidence that the provider is unhealthy is real. Every attempt, including skipped ones, goes into a trail that comes back with the result or the exception. That makes "why did this request go to the backup?" a question you can answer from logs.

## Decision 2: count before you write

<div class="callout callout-story"><strong>The counter that was one write too late</strong><p>The first version incremented the write counter <em>after</em> each successful write to the stream store. Review caught the gap: if the store write itself raised, the failure was misattributed to the provider and could trigger provider fallback. The stated rationale for the fix was that a stream-store failure must not trigger provider fallback. Moving the increment above the write, and treating a failed write as committed, closed it. The wrong direction in principle risks a second answer being appended behind bytes that may already have gone out, which is why the rule errs towards one failed request instead.</p></div>

The example keeps the fix and states the asymmetry in the docstring:

```python
async def write(self, chunk: str) -> None:
    self.committed += 1
    try:
        await self._sink.write(chunk)
    except Exception as error:
        raise SinkError(f"downstream write failed: {error}") from error
```

The second half of that method matters as much as the first. A failure writing to the client is wrapped as `SinkError`, and the client handles it before the provider-failure branch. It calls `breaker.release()` and re-raises. `release()` frees a half-open probe slot without recording success or failure. A disconnected user says nothing about the provider's health, and is certainly not a reason to start a second paid request to another provider.

## Decision 3: a timeout that only guards the start

Errors are the easy failure. The harder one is a provider that accepts the connection and then sends nothing. The gateway needs a timeout for that. But a whole-request timeout would cut off legitimately long answers, which for an assistant producing detailed reports could run for minutes.

The answer is a timeout that is armed until the first chunk and then disarmed for good:

```python
async with asyncio.timeout(self._first_chunk_timeout) as silence:
    async with aclosing(provider.stream(prompt)) as chunks:
        async for chunk in chunks:
            silence.reschedule(None)
            await tracker.write(chunk)
```

`reschedule(None)` removes the deadline from the context manager. Calling it on every chunk is redundant but cheap, and it keeps the code obviously correct. `aclosing` makes sure an abandoned provider generator is closed straight away rather than left to the garbage collector, so a timed-out stream releases its connection before the next provider is tried. The original used a 30-second default for the pre-stream silence. The example's tests use 50 ms so the suite stays fast.

<div class="callout callout-story"><strong>The hang test that never hung</strong><p>The first test for the silent-provider case set the fake SDK's stream to <code>asyncio.sleep(999)</code>. That expression creates its coroutine at assignment time, so the fake's behaviour was not what the test name claimed, and the test passed without ever exercising a hang. Replacing it with a real <code>async def</code> that awaits forever made the test honest. A second gap turned up in the same review: a hang during the SDK client's own start-up, before streaming begins, had no test at all. Both are now covered.</p></div>

In the example, the fake provider's hang is `await asyncio.Event().wait()`, an await that can never complete. The test checks the outcome is recorded as `timed-out` and that the backup served the request.

## Decision 4: the circuit breaker

The breaker is a small dataclass with an injected clock, so every transition can be tested without sleeping:

- **closed**: requests flow and consecutive failures are counted. A success resets the count.
- **open**: `try_acquire()` returns false and the provider is skipped. This lasts until `reset_after` seconds have passed since it opened.
- **half-open**: exactly one probe is admitted. Success closes the breaker. Failure re-opens it and restarts the cool-down.

```python
def try_acquire(self) -> bool:
    match (self.state, self._probe_in_flight):
        case (BreakerState.CLOSED, _):
            return True
        case (BreakerState.HALF_OPEN, False):
            self._probe_in_flight = True
            return True
        case _:
            return False
```

The open-to-half-open transition is lazy: it happens when `state` is read, not on a timer. This avoids a background task and keeps the breaker a plain object. The single-probe flag matters under concurrency. Without it, every request that arrived during the first instant of half-open would rush a provider that may still be down. Every acquired probe slot must be given back whatever happens. The client releases it in a catch-all branch, so a cancelled request or an unexpected exception cannot leave the breaker stuck half-open with no probe ever admitted again. An earlier version of the example had exactly that hole, found by a later review of the example and now covered by two tests.

## Decision 5: credentials per subprocess, by allowlist

The provider SDK in the original ran its model loop in a child process and read credentials from well-known environment variable names. Switching provider by setting those names on the gateway's own `os.environ` would have been the shortest change. It would also have been a race: every concurrent request and every later child would inherit whichever provider was set last.

The original instead built the child's environment per request. It overlaid the backup provider's settings on the parent environment and explicitly blanked the primary's key. The primary's child simply inherited the parent environment, so this was one-directional isolation, not symmetric. The backup used its own least-privilege credential, so a leak through the fallback path could reach only what that path needed. `os.environ` was never touched.

The example goes one step stricter and builds the child environment from an **allowlist**:

```python
env = {name: parent_env[name] for name in passthrough if name in parent_env}
env.update(credentials.settings)
for child_name, parent_name in credentials.secret_sources.items():
    env[child_name] = parent_env[parent_name]
```

The trade-off is real. An overlay is convenient: proxies, certificates and locale settings just work. But it fails open, because any secret you forget to blank is inherited. An allowlist fails closed. A missing variable shows up as a loud error in testing, not as a quiet leak in production. For a process holding paid API credentials, I prefer the loud failure. The example also checks the result *by value*: `assert_isolated` raises if any other provider's secret value appears anywhere in the child environment, under any name. One test launches a real subprocess and reads back what it actually sees.

## Was streaming worth it?

Every rule above exists because the answers stream. An internal assessment of streaming this same assistant's responses (written before streaming was built) is useful context, because it came out the other way. It estimated that streaming infrastructure would add **47-78% to infrastructure cost**, for a **2-3 second improvement in perceived latency**. It recommended optimistic UI and progress indicators instead, and streaming was built anyway.

Two caveats. Those figures are planning estimates, not measurements. And the same document quotes a 3-5 second perceived improvement in another section, so even its own numbers do not quite agree. The lesson I take from it is not the exact percentage. Streaming has a running cost and a complexity cost, and the failover rules on this page are part of that complexity cost. Where the answer is short, a non-streamed response can fail over freely at any point, and none of this machinery is needed.

## Testing strategy

All 30 tests run offline in well under a second:

- **Breaker (10)**: every transition, the exact edge of the reset window (29.9 s stays open, 30 s goes half-open), single-probe admission, probe failure restarting the cool-down, `release()` leaving health untouched, and rejection of nonsense configuration.
- **Client (13)**: healthy path; failure before the first chunk; silence until timeout; failure mid-stream (asserting the sink holds only the partial text and the backup's call count is zero); mid-stream failures still tripping the breaker; a slow stream whose total time is 2.4 times the timeout completing normally; an open breaker skipping the provider without calling it; a half-open probe readmitting a recovered provider; all providers failing with the full trail; a broken sink raising `SinkError` with no failover and a closed breaker; a cancelled or crashed half-open probe releasing its slot so the breaker is never wedged.
- **Child environment (7)**: own key under the generic name, unrelated secrets dropped, parent never mutated, missing credential failing at build time, value-based leak detection, and a real subprocess.

The fake providers take a list of failure modes consumed one per call. That makes multi-request scenarios such as "fail, fail, then recover" read as data rather than mock plumbing.

## Limits and threat model

What this protects against:

- Provider outages and silent hangs before the first chunk, at the cost of one timeout per request until the breaker opens.
- Spliced, two-model answers after a mid-stream failure.
- One provider's credential reaching another provider's SDK process, including under a renamed variable.

What it does not:

- **Breaker state is per process and in memory.** Several gateway replicas each learn about an outage on their own, and a restart forgets it.
- **No same-provider retry or backoff.** A transient blip on a healthy provider still moves the request to the backup.
- **Value-based leak checks are exact-match.** A secret that has been encoded or truncated before landing in the environment will not be spotted.
- **The parent still holds every key.** Isolation limits what each child can see. It does not shrink the gateway's own blast radius if the parent is compromised.
- **"Committed" is counted at the gateway.** Bytes buffered in a proxy between the gateway and the user are treated as delivered, which is the safe direction.

## What happened next, and what I would change

The direct fallback was later removed when primary traffic moved behind a dedicated LLM proxy that routes between providers itself. That was the right call: provider selection belongs in one place, and a second copy in the application would only drift. If I were building the application side again today, I would keep three things:

1. The commit-counted stream wrapper, which stays in the application: the proxy cannot know what the application has already shown.
2. The separation of sink failures from provider failures.
3. The first-chunk-only timeout.

With more time on the example, I would move the breaker's state behind a small interface with a shared-store implementation, so replicas agree on provider health. I would add jittered half-open probing so replicas do not all probe at once. And I would emit the attempt trail as structured events, so "how often do we fail over, and how often do we interrupt?" becomes a dashboard rather than a log search.

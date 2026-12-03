---
layout: deep-dive
title: "Deep dive: a lazy-discovery tool gateway"
parent: mcp-search-gateway
media: mcp-search-gateway
---

{% include video.html name="internals" caption="Singleton start-up, PID checks, hybrid ranking, compact output, error recovery and drain-then-stop shutdown." alt="Animated walkthrough of the gateway internals in six scenes" %}

## Context and constraints

The Model Context Protocol (MCP) lets an assistant call tools exposed by separate servers. A client connects to each server, asks for `tools/list`, and puts every returned JSON Schema into the model's context. That design is simple and works well for a few servers. It degrades in three ways as the count grows:

1. **Context cost.** Schemas are paid for up front in every conversation, whether or not a tool is used.
2. **Selection quality.** Models choose less reliably between many similar tools ("search_tickets", "find_ticket", "list_tickets") when all of them are in view.
3. **Process sprawl.** Each editor session spawns its own copy of every stdio server.

The constraints were practical. The gateway had to look like one ordinary MCP server to any client, so no client changes. It had to run on developer laptops with no extra infrastructure. It had to tolerate backends that start slowly, crash, or disappear. And it could not make things worse when it failed: a broken gateway that hides every tool is worse than no gateway.

Everything quoted below comes from the public example in this repo, a from-scratch re-implementation with synthetic backends. Numbers are "measured on the example in this repo" unless stated otherwise.

## Design decisions

### Meta-tools instead of a filtered list

The client sees four tools: `search_tools`, `load_tools`, `run_tool` and `request_shutdown`. I considered two alternatives.

- **Filter `tools/list` dynamically** based on the conversation. Rejected: MCP clients cache the list, and change notifications are not reliably honoured, so the model would see a stale set.
- **Return full schemas from search.** Rejected: a ranked list of ten full schemas costs nearly as much as just loading the right one, and most of the time the top hit is correct. Splitting search from load means the model pays for a schema only once it has committed to a tool.

The trade-off is latency: one task takes three round trips instead of one. For tool calls that themselves take hundreds of milliseconds, that has not mattered in practice.

### The arithmetic

With the example's heuristic tokeniser, eagerly listing all 151 synthetic schemas costs 24,707 tokens. The lazy path costs:

| Step | Tokens |
|---|---:|
| Four meta-tool schemas (once per conversation) | 579 |
| `search_tools("add two numbers")` result | 134 |
| `load_tools(["calculator.add"])` result | 146 |
| `run_tool` result | 10 |
| **One task** | **869** |

That is a 96.5% reduction for a single task. The fixed cost is 579; each further task costs about 290. Lazy remains cheaper while 579 + 290 × n < 24,707, so up to n ≈ 83 tool lookups per conversation. Real conversations use a handful. The heuristic over-counts JSON punctuation, so the report also prints characters ÷ 4; both give the same 96.5% ratio, which is the number that matters.

### Hybrid ranking at 70/30

Pure keyword search fails on paraphrase: "sum two numbers" shares no useful term with "add". Pure embedding search fails the other way: when the model already knows the tool name, a semantic ranker can still put a neighbour above it. Blending fixes both. Each signal is divided by its maximum across the catalogue before mixing, because cosine similarities and TF-IDF scores live on unrelated scales.

```python
q = self._embedder.embed(query)
semantic = _scaled([cosine(q, v) for v in self._vectors])
keyword = _scaled(self._tfidf.scores(query))
...
score=round(self._weight * s + (1 - self._weight) * k, 3),
```

For "sum two numbers" the example ranks `calculator.add` at 1.000, `multiply` at 0.597, `subtract` at 0.371 and `sqrt` at 0.295. The 0.7 weight favours paraphrase recall while leaving keywords enough say to keep exact names on top. It is a judgement call, not a tuned optimum, and the weight is a constructor argument validated to lie in [0, 1].

The example's embedder is a deliberate toy: feature hashing over words plus a small synonym table, so tests are deterministic and offline. A real deployment uses a sentence-embedding model behind the same `embed(text)` interface.

### Header-once tables

Tool output is often a list of records with identical keys. JSON repeats every key on every row; a header-once table writes them once:

```text
[3]{name,score,summary}:
calculator.add,1.0,Add two numbers
calculator.multiply,0.597,Multiply two numbers
```

Ten search hits drop from 498 to 336 tokens (32.5%), and a 20-row note listing from 661 to 304 (54.0%). The gateway only uses the table when the JSON is at least 200 characters and the table is genuinely shorter, and it prefixes a one-line legend so the model knows how to read it:

```python
def render(data: Any, compress: bool) -> str:
    as_json = json.dumps(data, separators=(",", ":"), ensure_ascii=False)
    match (compress, len(as_json)):
        case (False, _):
            return as_json
        case (_, size) if size < COMPRESS_THRESHOLD_CHARS:
            return as_json
        case _:
            tabular = encode(data)
            return TABLE_LEGEND + tabular if len(tabular) < len(as_json) else as_json
```

I rejected YAML (indentation costs tokens and is fragile) and CSV without a header row (the model loses the column names). Cells containing commas, quotes or newlines are emitted as JSON strings, which is what makes an exact decoder possible.

### One daemon per machine

Sessions race to start the gateway. The rule is: take an exclusive `flock` on a lock file, inspect the PID file, reuse or spawn, write the PID file, release the lock.

```python
with pidfile.locked(lock_timeout):
    state, record = pidfile.inspect()
    match (state, record):
        case (PidState.RUNNING, PidRecord(pid=running_pid)):
            return SingletonResult(running_pid, started=False, previous=state)
        case _:
            pid = spawn()
            pidfile.write(PidRecord(pid=pid, marker=marker, started_at=time.time()))
```

The interesting part is `inspect`. A PID file can be absent, unparseable, point to a dead process, or point to a live process that is no longer ours because the operating system reused the number. `kill(pid, 0)` only answers the "alive" question, so the example also checks that the process's command line carries a marker:

```python
match self._probe.is_alive(record.pid):
    case False:
        return PidState.STALE, record
    case _:
        command = self._probe.command_line(record.pid) or ""
        match record.marker in command:
            case False:
                return PidState.FOREIGN, record
            case _:
                return PidState.RUNNING, record
```

Writes go to a temporary file followed by `os.replace`, so a reader sees the old file or the new one, never half. Release deletes the file only if it still names the caller's PID, so a daemon that was replaced cannot delete its successor's record on the way out.

I considered a Unix socket as the liveness check (connect, ping). It is a stronger signal but adds a second resource to clean up, and the lock already serialises start-up. The PID-plus-marker check was enough.

### Shutdown that cannot strand a client

A shared daemon cannot simply exit when one client disconnects, so shutdown is an explicit tool call that requires the exact phrase "stop the gateway now". Anything else is refused with a message saying what to pass. On acceptance the gateway moves from SERVING to DRAINING, refuses new calls, waits for in-flight calls to finish, and then reaches STOPPED.

<div class="callout callout-story"><strong>The gateway that shut itself down after fourteen seconds</strong><p>Early on, the gateway would start, load every backend (the fix's write-up records 16 backends and 195 tools), and then exit about 14 seconds later with no error. Two things were fighting. I had installed my own SIGTERM and SIGINT handlers for a clean exit, but the HTTP server underneath the MCP library already manages signals itself, and the two disagreed about who owned shutdown. Separately, the launcher that spawned the gateway did not give it a stdin of its own, so the gateway inherited the launcher's, and an end-of-file there was a plausible trigger for the server to stop. The fix was in two places: delete my handlers in the gateway and let the server own signals, and, in the hook-side launcher, spawn the gateway with its own stdin pipe. The write-up of the fix names signal conflicts as the cause and the inherited stdin as a potential one; I did not isolate which mattered more. The lesson I kept: in a process that hosts other processes, decide exactly one owner for each lifecycle signal, and treat inherited file descriptors as shared state.</p></div>

That bug was about who owns a signal, not about draining; the drain logic came from separate thinking. The shutdown request is itself an in-flight call, so the gateway counts it, replies, and only then lets the count reach zero. The stdio loop writes and flushes the reply before it checks the phase and exits; the other order would leave the client with a broken pipe instead of an acknowledgement.

### Errors as answers

`Gateway.call` is the error boundary. Unknown tools, bad arguments, backend failures and "gateway is draining" all come back as results with `isError: true` and a readable message, never as protocol errors. A model can fix "Unknown tool 'calculator.ad'. Did you mean: calculator.add, calculator.sqrt, calculator.divide?" or "missing required argument(s): b" on the next turn. It cannot do much with a stack trace.

## Testing strategy

The example ships 90 tests that run offline in under a second with `uv run pytest`.

- **Ranking.** Determinism; paraphrase queries ("jot down a memo", "book a new meeting") must land the right tool in the top three; the blend is asserted to equal 0.7 × semantic + 0.3 × keyword; empty queries and empty catalogues return nothing.
- **Tables.** Exact expected encodings, nested records, awkward cells (commas, quotes, newlines, empty strings, nulls), and a seeded fuzz of 500 random record lists asserting `decode(encode(x)) == x`. Malformed tables raise a specific error.
- **PID file.** Every state through a fake process probe; atomic writes; release-only-ours; lock timeouts; eight threads racing `ensure_singleton` must spawn exactly once; and one test with a real child process that moves through RUNNING, then FOREIGN (marker mismatch), then STALE after the child exits.
- **Lifecycle and gateway.** End-to-end search, load and run; every failure message; shutdown refusing the wrong phrase, delivering its own reply, then refusing new work; stdio framing including parse errors and notifications.
- **Economics.** A test fails if lazy discovery stops being at least ten times cheaper than eager listing on the example catalogue.

## Limitations and threat model

- **Token counts are estimates.** The heuristic is documented and consistent, but it is not a real tokeniser. Treat the figures as ratios.
- **The example's embedder is weak.** "file a bug" ranks the file-storage backend first because "file" is ambiguous. A learned embedding model fixes this class of error; the hashing embedder cannot.
- **Discovery adds round trips.** Three calls per task instead of one. A client that already knows the tool name can skip search, but still has to load.
- **Schema validation is shallow.** The example checks required and unexpected keys, not types. Backends must validate their own input.
- **Trust boundary.** Tool summaries are written by backend authors and are shown to the model verbatim in search results. A malicious or careless backend can put instructions in a summary. The gateway does not sanitise them, so only backends you would trust with a direct connection belong behind it.
- **Shutdown phrase is not authentication.** It stops an over-eager model from killing a shared daemon by accident. Any local process that can talk to the gateway can still stop it, which is acceptable for a per-user daemon and not for a shared server.
- **PID marker checks are best-effort.** The command-line probe uses `ps`; a hostile local process could include the marker in its own arguments. The lock file and per-user directory are the real protection.

## What I'd do next

- Learn the blend weight from logged searches: which result the model actually loaded is a free relevance label.
- Cache recently loaded schemas per session so the second use of a tool skips `load_tools`.
- Add a liveness ping over a socket so a hung daemon is detected, not just a dead one.
- Feed real tokeniser counts into the compression threshold instead of a character count.

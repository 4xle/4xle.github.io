# failover-gateway

A small, dependency-free Python library showing how to fail over between LLM
providers for **streaming** responses without ever showing the user a garbled,
duplicated answer.

It is a generic re-implementation of a pattern, written from scratch on fake
providers. There is no network access and no real credentials anywhere.

## The rule

> A request may move to the next provider only while **nothing has been
> committed downstream**.

Before the first chunk reaches the client, a failure is invisible, so trying
another provider is safe. After it, the user is already reading one model's
answer; splicing a second model's answer onto it produces nonsense. So a
mid-stream failure ends the request with `StreamInterrupted` and the partial
answer stands.

## What is in here

| Module | Responsibility |
|---|---|
| `breaker.py` | `CircuitBreaker`: closed / open / half-open, one probe at a time, injectable clock |
| `client.py` | `FailoverClient`: walks the routes, enforces the commit rule, applies a first-chunk timeout that is disarmed once the stream starts |
| `sink.py` | `CommitTracker`: counts writes *before* they happen, and wraps sink failures as `SinkError` so they are never blamed on a provider |
| `providers.py` | The `Provider` protocol and a `FakeProvider` with scriptable failure modes |
| `child_env.py` | Builds a per-subprocess environment from an allowlist plus one provider's credentials, and checks no other provider's secret value is present |
| `errors.py` | `ProviderError`, `SinkError`, `StreamInterrupted`, `AllProvidersFailed`, and the `Attempt` trail |

## Run it

```bash
uv run pytest                              # 30 tests, offline, under a second
uv run python -m failover_gateway.demo     # the four scenarios, printed
```

Requires Python 3.11+ (`asyncio.timeout`) and [uv](https://docs.astral.sh/uv/).

## Failure modes covered by tests

- primary fails before its first chunk: fails over, the client sees only the secondary's text
- primary goes silent: times out after `first_chunk_timeout`, fails over
- primary fails mid-stream: **does not** fail over; partial output stands; the secondary is never called
- a slow but live stream is not cut off by the first-chunk timeout
- the breaker opens after N consecutive failures and the primary is skipped without being called
- after the cool-down, a single half-open probe lets a recovered primary back in
- the downstream sink failing is not counted against the provider and does not trigger failover
- a child process sees only its own provider's key, under the generic name it expects

## Deliberate limits

- One process, in-memory breaker state. Several gateway replicas each learn
  about an outage independently.
- No retry on the same provider and no backoff; the point here is the
  commit-aware failover decision, not a complete resilience toolkit.
- `assert_isolated` checks exact values. It will not spot a secret that has
  been transformed (base64, a substring) before landing in the environment.

"""Run the four scenarios end to end: `uv run python -m failover_gateway.demo`."""

import asyncio
import time

from failover_gateway.breaker import CircuitBreaker
from failover_gateway.client import FailoverClient, Route
from failover_gateway.clock import MonotonicClock
from failover_gateway.errors import AllProvidersFailed, StreamInterrupted
from failover_gateway.providers import FakeProvider, Mode
from failover_gateway.sink import ListSink

ANSWER_A = ["The capital ", "of France ", "is Paris."]
ANSWER_B = ["Paris is ", "the capital ", "of France."]


def make_client(primary_modes: list[Mode]) -> FailoverClient:
    clock = MonotonicClock()
    primary = FakeProvider("provider-a", ANSWER_A, modes=primary_modes, fail_after=2)
    secondary = FakeProvider("provider-b", ANSWER_B)
    return FailoverClient(
        [
            Route(primary, CircuitBreaker(clock, failure_threshold=3, reset_after=30)),
            Route(
                secondary, CircuitBreaker(clock, failure_threshold=3, reset_after=30)
            ),
        ],
        first_chunk_timeout=0.2,
    )


async def run(label: str, primary_modes: list[Mode]) -> None:
    sink = ListSink()
    started = time.perf_counter()
    try:
        result = await make_client(primary_modes).stream(
            "What is the capital of France?", sink
        )
        verdict = f"served by {result.provider}"
        attempts = result.attempts
    except StreamInterrupted as error:
        verdict = f"interrupted after {error.committed_chunks} chunk(s), no failover"
        attempts = error.attempts
    except AllProvidersFailed as error:
        verdict = "all providers failed"
        attempts = error.attempts
    elapsed_ms = (time.perf_counter() - started) * 1000
    trail = " -> ".join(f"{a.provider}:{a.outcome}" for a in attempts)
    print(f"{label:<26} {verdict:<44} {elapsed_ms:6.0f} ms  [{trail}]  {sink.text!r}")


async def main() -> None:
    await run("healthy", [])
    await run("fails before first chunk", [Mode.FAIL_BEFORE_FIRST_CHUNK])
    await run("hangs before first chunk", [Mode.HANG_BEFORE_FIRST_CHUNK])
    await run("fails mid-stream", [Mode.FAIL_MID_STREAM])


if __name__ == "__main__":
    asyncio.run(main())

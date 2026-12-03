import asyncio

import pytest

from failover_gateway.breaker import BreakerState, CircuitBreaker
from failover_gateway.client import FailoverClient, Route
from failover_gateway.clock import FakeClock
from failover_gateway.errors import AllProvidersFailed, SinkError, StreamInterrupted
from failover_gateway.providers import FakeProvider, Mode
from failover_gateway.sink import ListSink

PRIMARY_TEXT = ["alpha ", "beta ", "gamma"]
SECONDARY_TEXT = ["one ", "two ", "three"]
TIMEOUT = 0.05


class Harness:
    def __init__(
        self, primary_modes: list[Mode], secondary_modes: list[Mode] | None = None
    ):
        self.clock = FakeClock()
        self.primary = FakeProvider("provider-a", PRIMARY_TEXT, modes=primary_modes)
        self.secondary = FakeProvider(
            "provider-b", SECONDARY_TEXT, modes=secondary_modes or []
        )
        self.primary_breaker = CircuitBreaker(
            self.clock, failure_threshold=2, reset_after=60
        )
        self.secondary_breaker = CircuitBreaker(
            self.clock, failure_threshold=2, reset_after=60
        )
        self.client = FailoverClient(
            [
                Route(self.primary, self.primary_breaker),
                Route(self.secondary, self.secondary_breaker),
            ],
            first_chunk_timeout=TIMEOUT,
        )

    def run(self, sink: ListSink | None = None):
        return asyncio.run(self.client.stream("prompt", sink or ListSink()))


def test_healthy_primary_serves_the_request() -> None:
    h = Harness([])
    sink = ListSink()
    result = h.run(sink)
    assert result.provider == "provider-a"
    assert sink.text == "alpha beta gamma"
    assert h.secondary.calls == 0


def test_failure_before_first_chunk_fails_over_cleanly() -> None:
    h = Harness([Mode.FAIL_BEFORE_FIRST_CHUNK])
    sink = ListSink()
    result = h.run(sink)
    assert result.provider == "provider-b"
    assert sink.text == "one two three"  # nothing from the primary leaked through
    assert [a.outcome for a in result.attempts] == ["failed", "ok"]


def test_silent_primary_times_out_then_fails_over() -> None:
    h = Harness([Mode.HANG_BEFORE_FIRST_CHUNK])
    result = h.run()
    assert result.provider == "provider-b"
    assert [a.outcome for a in result.attempts] == ["timed-out", "ok"]


def test_mid_stream_failure_does_not_fail_over() -> None:
    h = Harness([Mode.FAIL_MID_STREAM])
    sink = ListSink()
    with pytest.raises(StreamInterrupted) as caught:
        h.run(sink)
    assert caught.value.provider == "provider-a"
    assert caught.value.committed_chunks == 1
    assert sink.text == "alpha "  # the partial answer stands; nothing is appended
    assert h.secondary.calls == 0


def test_mid_stream_failure_still_counts_against_the_breaker() -> None:
    h = Harness([Mode.FAIL_MID_STREAM, Mode.FAIL_MID_STREAM])
    for _ in range(2):
        with pytest.raises(StreamInterrupted):
            h.run()
    assert h.primary_breaker.state is BreakerState.OPEN


def test_slow_stream_is_not_cut_off_after_first_chunk() -> None:
    h = Harness([])
    h.primary.chunk_delay = (
        TIMEOUT * 0.8
    )  # three chunks take ~2.4x the timeout in total
    result = h.run()
    assert result.provider == "provider-a"
    assert result.chunks == 3


def test_open_breaker_skips_primary_without_calling_it() -> None:
    h = Harness([Mode.FAIL_BEFORE_FIRST_CHUNK, Mode.FAIL_BEFORE_FIRST_CHUNK])
    h.run()
    h.run()
    assert h.primary_breaker.state is BreakerState.OPEN
    calls_before = h.primary.calls
    result = h.run()
    assert h.primary.calls == calls_before
    assert [a.outcome for a in result.attempts] == ["skipped-open", "ok"]


def test_half_open_probe_lets_a_recovered_primary_back_in() -> None:
    h = Harness([Mode.FAIL_BEFORE_FIRST_CHUNK, Mode.FAIL_BEFORE_FIRST_CHUNK])
    h.run()
    h.run()
    h.clock.advance(60)
    result = h.run()
    assert result.provider == "provider-a"
    assert h.primary_breaker.state is BreakerState.CLOSED


def test_every_provider_failing_raises_with_the_full_trail() -> None:
    h = Harness([Mode.FAIL_BEFORE_FIRST_CHUNK], [Mode.HANG_BEFORE_FIRST_CHUNK])
    with pytest.raises(AllProvidersFailed) as caught:
        h.run()
    assert [(a.provider, a.outcome) for a in caught.value.attempts] == [
        ("provider-a", "failed"),
        ("provider-b", "timed-out"),
    ]


class BrokenSink(ListSink):
    async def write(self, chunk: str) -> None:
        raise ConnectionResetError("client went away")


def test_sink_failure_is_not_blamed_on_the_provider() -> None:
    h = Harness([])
    with pytest.raises(SinkError):
        h.run(BrokenSink())
    assert (
        h.secondary.calls == 0
    )  # a dead client is not a reason to call another provider
    assert h.primary_breaker.state is BreakerState.CLOSED
    assert h.primary_breaker.try_acquire()


def test_client_requires_at_least_one_route() -> None:
    with pytest.raises(ValueError):
        FailoverClient([], first_chunk_timeout=1)


class ExplodingProvider:
    """A provider with a bug: raises something that is not a ProviderError."""

    name = "provider-a"

    async def stream(self, prompt: str):
        raise RuntimeError("unexpected bug in the SDK wrapper")
        yield ""  # pragma: no cover - makes this an async generator


def _tripped_harness() -> Harness:
    h = Harness([Mode.FAIL_BEFORE_FIRST_CHUNK, Mode.FAIL_BEFORE_FIRST_CHUNK])
    h.run()
    h.run()
    h.clock.advance(60)  # primary breaker is now half-open
    assert h.primary_breaker.state is BreakerState.HALF_OPEN
    return h


def test_cancelled_half_open_probe_releases_the_probe_slot() -> None:
    h = _tripped_harness()
    h.primary.modes = [Mode.HANG_BEFORE_FIRST_CHUNK]
    h.primary.calls = 0

    async def scenario() -> None:
        task = asyncio.ensure_future(h.client.stream("prompt", ListSink()))
        await asyncio.sleep(0)  # let the probe start and hang
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    h.client._first_chunk_timeout = 30
    asyncio.run(scenario())
    # Health is unjudged and the slot is free: the next request can probe again.
    assert h.primary_breaker.state is BreakerState.HALF_OPEN
    assert h.primary_breaker.try_acquire()


def test_unexpected_exception_in_probe_releases_the_probe_slot() -> None:
    h = _tripped_harness()
    h.client._routes[0] = Route(ExplodingProvider(), h.primary_breaker)
    with pytest.raises(RuntimeError):
        h.run()
    assert h.primary_breaker.state is BreakerState.HALF_OPEN
    assert h.primary_breaker.try_acquire()

"""The failover client.

The rule this module exists to enforce: a request may move to the next provider
only while nothing has been committed downstream. Once a chunk may have reached
the client, a provider failure ends the request with StreamInterrupted instead
of a silent replay that would duplicate or contradict what the user has seen.
"""

import asyncio
from collections.abc import Sequence
from contextlib import aclosing
from dataclasses import dataclass

from failover_gateway.breaker import CircuitBreaker
from failover_gateway.errors import (
    AllProvidersFailed,
    Attempt,
    ProviderError,
    SinkError,
    StreamInterrupted,
)
from failover_gateway.providers import Provider
from failover_gateway.sink import CommitTracker, Sink


@dataclass
class Route:
    provider: Provider
    breaker: CircuitBreaker


@dataclass(frozen=True)
class Result:
    provider: str
    chunks: int
    attempts: list[Attempt]


class FailoverClient:
    def __init__(self, routes: Sequence[Route], first_chunk_timeout: float) -> None:
        if not routes:
            raise ValueError("at least one route is required")
        self._routes = list(routes)
        self._first_chunk_timeout = first_chunk_timeout

    async def stream(self, prompt: str, sink: Sink) -> Result:
        tracker = CommitTracker(sink)
        attempts: list[Attempt] = []

        for route in self._routes:
            name = route.provider.name
            if not route.breaker.try_acquire():
                attempts.append(Attempt(name, "skipped-open"))
                continue

            try:
                await self._pump(route.provider, prompt, tracker)
            except SinkError:
                # The client went away or the store is down: not the provider's fault.
                route.breaker.release()
                raise
            except (ProviderError, TimeoutError) as error:
                route.breaker.record_failure()
                match (tracker.committed, error):
                    case (0, TimeoutError()):
                        outcome = "timed-out"
                    case (0, _):
                        outcome = "failed"
                    case _:
                        attempts.append(Attempt(name, "interrupted", str(error)))
                        raise StreamInterrupted(
                            name, tracker.committed, attempts
                        ) from error
                attempts.append(Attempt(name, outcome, str(error)))
                continue
            except BaseException:
                # Cancellation or an unexpected bug: say nothing about provider
                # health, but never leave the half-open probe slot held forever.
                route.breaker.release()
                raise

            route.breaker.record_success()
            attempts.append(Attempt(name, "ok"))
            return Result(name, tracker.committed, attempts)

        raise AllProvidersFailed(attempts)

    async def _pump(
        self, provider: Provider, prompt: str, tracker: CommitTracker
    ) -> None:
        # The timeout guards only the silent window before the first chunk. Once
        # the provider is talking, a long answer is legitimate and must not be cut.
        async with asyncio.timeout(self._first_chunk_timeout) as silence:
            async with aclosing(provider.stream(prompt)) as chunks:
                async for chunk in chunks:
                    silence.reschedule(None)
                    await tracker.write(chunk)

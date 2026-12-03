"""The provider contract, plus scriptable fakes for tests and demos."""

import asyncio
from collections.abc import AsyncGenerator, Sequence
from dataclasses import dataclass, field
from enum import Enum
from typing import Protocol

from failover_gateway.errors import ProviderError


class Provider(Protocol):
    name: str

    def stream(self, prompt: str) -> AsyncGenerator[str, None]:
        """Yield response text chunks. Raise ProviderError on provider-side failure."""
        ...


class Mode(Enum):
    HEALTHY = "healthy"
    FAIL_BEFORE_FIRST_CHUNK = "fail-before-first-chunk"
    HANG_BEFORE_FIRST_CHUNK = "hang-before-first-chunk"
    FAIL_MID_STREAM = "fail-mid-stream"


@dataclass
class FakeProvider:
    """A provider whose behaviour is chosen per call, so tests can script outages."""

    name: str
    chunks: Sequence[str]
    modes: list[Mode] = field(default_factory=list)
    fail_after: int = 1
    chunk_delay: float = 0.0
    calls: int = field(default=0, init=False)

    def stream(self, prompt: str) -> AsyncGenerator[str, None]:
        mode = self.modes[self.calls] if self.calls < len(self.modes) else Mode.HEALTHY
        self.calls += 1
        return self._run(mode)

    async def _run(self, mode: Mode) -> AsyncGenerator[str, None]:
        if mode is Mode.FAIL_BEFORE_FIRST_CHUNK:
            raise ProviderError(f"{self.name}: 503 service unavailable")
        if mode is Mode.HANG_BEFORE_FIRST_CHUNK:
            await asyncio.Event().wait()  # never set: only a timeout ends this
        for index, chunk in enumerate(self.chunks):
            if mode is Mode.FAIL_MID_STREAM and index == self.fail_after:
                raise ProviderError(f"{self.name}: connection reset mid-stream")
            if self.chunk_delay:
                await asyncio.sleep(self.chunk_delay)
            yield chunk

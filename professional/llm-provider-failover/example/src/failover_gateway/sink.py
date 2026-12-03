"""Downstream consumers of the stream, and the commit counter that guards failover."""

from typing import Protocol

from failover_gateway.errors import SinkError


class Sink(Protocol):
    async def write(self, chunk: str) -> None: ...


class ListSink:
    """Collects chunks in memory; stands in for an SSE response or a stream store."""

    def __init__(self) -> None:
        self.chunks: list[str] = []

    async def write(self, chunk: str) -> None:
        self.chunks.append(chunk)

    @property
    def text(self) -> str:
        return "".join(self.chunks)


class CommitTracker:
    """Wraps a sink and counts every write that *may* have reached the client.

    The counter is bumped before the write, not after. If the write raises
    half-way, we cannot know whether bytes left the process, so the attempt is
    treated as committed. Erring this way costs a failed request; erring the
    other way costs a garbled, duplicated answer.
    """

    def __init__(self, sink: Sink) -> None:
        self._sink = sink
        self.committed = 0

    async def write(self, chunk: str) -> None:
        self.committed += 1
        try:
            await self._sink.write(chunk)
        except Exception as error:
            raise SinkError(f"downstream write failed: {error}") from error

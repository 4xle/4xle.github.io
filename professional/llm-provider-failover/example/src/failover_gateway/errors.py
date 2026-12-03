"""Error types. Each one tells the caller something different about what to do next."""

from dataclasses import dataclass


class ProviderError(Exception):
    """The provider failed (network, 5xx, overload). Eligible for failover."""


class SinkError(Exception):
    """Writing to the downstream consumer failed. Never a reason to switch provider."""


@dataclass(frozen=True)
class Attempt:
    provider: str
    outcome: str  # "ok" | "failed" | "timed-out" | "skipped-open" | "interrupted"
    detail: str = ""


class StreamInterrupted(Exception):
    """A provider failed after output was committed. Replaying elsewhere is unsafe."""

    def __init__(
        self, provider: str, committed_chunks: int, attempts: list[Attempt]
    ) -> None:
        super().__init__(
            f"{provider} failed after {committed_chunks} chunk(s) were committed; not failing over"
        )
        self.provider = provider
        self.committed_chunks = committed_chunks
        self.attempts = attempts


class AllProvidersFailed(Exception):
    """Every route was tried or skipped and none produced a complete response."""

    def __init__(self, attempts: list[Attempt]) -> None:
        summary = ", ".join(f"{a.provider}={a.outcome}" for a in attempts)
        super().__init__(f"no provider succeeded ({summary})")
        self.attempts = attempts

"""Trace scores from user feedback, and failure metrics that ignore orphan traces."""

from __future__ import annotations

from dataclasses import dataclass, field

QUERY_PREFIX = "query-"
FEEDBACK_SCORE = "user_feedback"


@dataclass
class Trace:
    id: str
    name: str
    user_id: str | None = None
    session_id: str | None = None
    output: str | None = None
    cost: float = 0.0
    scores: dict[str, float] = field(default_factory=dict)
    spans: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class Metrics:
    total: int
    failed: int

    @property
    def rate(self) -> float:
        return self.failed / self.total if self.total else 0.0


class TraceStore:
    def __init__(self) -> None:
        self._traces: dict[str, Trace] = {}

    def start_trace(self, name: str, **fields: object) -> Trace:
        trace = Trace(id=f"trace-{len(self._traces) + 1}", name=name, **fields)  # type: ignore[arg-type]
        self._traces[trace.id] = trace
        return trace

    def add_span(self, trace_id: str, name: str) -> bool:
        """Telemetry belongs on a span of the query trace, never on a root trace of its own."""
        trace = self._traces.get(trace_id)
        if trace is None:
            return False
        trace.spans.append(name)
        return True

    def record_feedback(self, trace_id: str, thumbs: str) -> bool:
        """Turn a thumbs up or down into a score on the trace. Unknown input is dropped."""
        trace = self._traces.get(trace_id)
        if trace is None:
            return False
        match thumbs:
            case "up":
                trace.scores[FEEDBACK_SCORE] = 1.0
            case "down":
                trace.scores[FEEDBACK_SCORE] = 0.0
            case _:
                return False
        return True

    def traces(self) -> list[Trace]:
        return list(self._traces.values())


def is_query_trace(trace: Trace) -> bool:
    return trace.name.startswith(QUERY_PREFIX)


def _failed(trace: Trace) -> bool:
    return trace.output is None and trace.cost == 0


def failure_metrics(traces: list[Trace], *, queries_only: bool = True) -> Metrics:
    """Count failures among real queries. ``queries_only=False`` shows the polluted number."""
    counted = [t for t in traces if is_query_trace(t)] if queries_only else traces
    return Metrics(total=len(counted), failed=sum(1 for t in counted if _failed(t)))

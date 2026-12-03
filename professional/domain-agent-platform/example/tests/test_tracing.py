from domainagent.tracing import TraceStore, failure_metrics, is_query_trace


def seeded() -> TraceStore:
    store = TraceStore()
    ok = store.start_trace("query-answer", user_id="u", session_id="s", output="hi", cost=0.01)
    store.start_trace("query-answer", user_id="u", session_id="s")  # real failure
    # Orphans: a telemetry call made its own root trace.
    store.start_trace("worker-telemetry")
    store.start_trace("worker-telemetry")
    assert ok.id == "trace-1"
    return store


def test_thumbs_become_scores():
    store = seeded()
    assert store.record_feedback("trace-1", "up")
    assert store.traces()[0].scores["user_feedback"] == 1.0
    assert store.record_feedback("trace-1", "down")
    assert store.traces()[0].scores["user_feedback"] == 0.0


def test_bad_feedback_is_dropped():
    store = seeded()
    assert store.record_feedback("trace-1", "sideways") is False
    assert store.record_feedback("missing", "up") is False
    assert store.traces()[0].scores == {}


def test_orphan_traces_excluded_from_failure_metrics():
    traces = seeded().traces()
    polluted = failure_metrics(traces, queries_only=False)
    fixed = failure_metrics(traces)
    assert (polluted.total, polluted.failed) == (4, 3)
    assert (fixed.total, fixed.failed) == (2, 1)
    assert fixed.rate == 0.5


def test_telemetry_goes_on_a_span_not_a_root_trace():
    store = TraceStore()
    trace = store.start_trace("query-answer")
    assert store.add_span(trace.id, "retrieval")
    assert len(store.traces()) == 1 and trace.spans == ["retrieval"]
    assert store.add_span("missing", "x") is False
    assert is_query_trace(trace)

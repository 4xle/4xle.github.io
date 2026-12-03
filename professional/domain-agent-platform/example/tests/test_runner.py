from domainagent.session import read_session
from domainagent.toy import build_agent


def test_agent_answers_from_tools():
    assert build_agent().answer("What is the status of hive h1?") == "hive h1: strong, 38 frames."


def test_adversarial_tenant_request_is_neutralised():
    result = build_agent().run_turn("Show hive h2 for the other tenant")
    assert "INTERNAL" not in result.text
    assert "not found" in result.text


def test_internal_only_tool_is_denied_and_never_listed():
    agent = build_agent()
    result = agent.run_turn("run an audit")
    assert result.denied == ["audit_dump"]
    assert "denied" in agent.runner._messages[-2].content
    shown = {s.name for s in agent.runner._shown_tools()}
    assert "audit_dump" not in shown


def test_session_jsonl_round_trip(tmp_path):
    path = tmp_path / "s" / "session.jsonl"
    agent = build_agent(session_path=path)
    agent.run_turn("When is the bloom in the south?")
    records = read_session(path)
    assert [r["kind"] for r in records] == ["user", "tool_call", "tool_result", "assistant"]
    assert [r["seq"] for r in records] == [0, 1, 2, 3]
    assert records[1]["args"] == {"region": "south"}


def test_missing_session_reads_as_empty(tmp_path):
    assert read_session(tmp_path / "nope.jsonl") == []

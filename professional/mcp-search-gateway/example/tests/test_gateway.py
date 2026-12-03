import io
import json

import pytest
from toolgate.backends import demo_backends
from toolgate.gateway import TABLE_LEGEND, Gateway, render
from toolgate.lifecycle import CONFIRMATION_PHRASE, Lifecycle, Phase
from toolgate.report import compression, economics
from toolgate.stdio import METHOD_NOT_FOUND, PARSE_ERROR, handle, serve
from toolgate.tabular import decode


@pytest.fixture
def stops() -> list[int]:
    return []


@pytest.fixture
def gateway(stops) -> Gateway:
    return Gateway(demo_backends(), Lifecycle(on_stopped=lambda: stops.append(1)))


def _table(text: str):
    assert text.startswith(TABLE_LEGEND)
    return decode(text[len(TABLE_LEGEND) :])


def test_client_sees_only_meta_tools(gateway):
    names = [t["name"] for t in gateway.list_tools()]
    assert names == ["search_tools", "load_tools", "run_tool", "request_shutdown"]
    assert len(gateway.catalogue) == 151


def test_search_load_run_end_to_end(gateway):
    found = gateway.call("search_tools", {"query": "sum two numbers", "max_results": 3})
    assert not found.is_error
    rows = _table(found.text)
    assert rows[0]["name"] == "calculator.add"

    loaded = gateway.call("load_tools", {"names": ["calculator.add"]})
    schema = json.loads(loaded.text)[0]["inputSchema"]
    assert schema["required"] == ["a", "b"]

    ran = gateway.call(
        "run_tool", {"name": "calculator.add", "arguments": {"a": 19, "b": 23}}
    )
    assert json.loads(ran.text) == {"result": 42.0}


def test_notes_backend_through_the_gateway(gateway):
    titles = [
        "Groceries",
        "Standup agenda",
        "Ideas, unsorted",
        *(f"Draft {i}" for i in range(5)),
    ]
    for title in titles:
        gateway.call(
            "run_tool",
            {"name": "notes.create_note", "arguments": {"title": title, "body": "-"}},
        )
    listed = gateway.call("run_tool", {"name": "notes.list_notes", "arguments": {}})
    assert [n["id"] for n in _table(listed.text)] == [
        f"note-{i:03d}" for i in range(1, 9)
    ]
    raw = gateway.call(
        "run_tool", {"name": "notes.list_notes", "arguments": {}, "compress": False}
    )
    assert json.loads(raw.text) == _table(listed.text)


def test_unknown_tool_suggests_alternatives(gateway):
    result = gateway.call("run_tool", {"name": "calculator.ad", "arguments": {}})
    assert result.is_error
    assert "Did you mean" in result.text and "calculator.add" in result.text
    result = gateway.call("load_tools", {"names": ["notes.creat_note"]})
    assert result.is_error and "notes.create_note" in result.text


def test_missing_and_unexpected_arguments_are_explained(gateway):
    missing = gateway.call(
        "run_tool", {"name": "calculator.divide", "arguments": {"a": 1}}
    )
    assert missing.is_error and "missing required argument(s): b" in missing.text
    extra = gateway.call(
        "run_tool", {"name": "calculator.sqrt", "arguments": {"x": 4, "y": 1}}
    )
    assert extra.is_error and "does not accept: y" in extra.text


def test_backend_failures_become_error_results(gateway):
    result = gateway.call(
        "run_tool", {"name": "calculator.divide", "arguments": {"a": 1, "b": 0}}
    )
    assert result.is_error and "division by zero" in result.text
    result = gateway.call(
        "run_tool", {"name": "notes.get_note", "arguments": {"id": "note-404"}}
    )
    assert result.is_error and "no note" in result.text


def test_malformed_meta_calls_do_not_raise(gateway):
    assert gateway.call("search_tools", {}).is_error
    assert gateway.call("teleport", {}).is_error


def test_shutdown_reply_is_delivered_then_gateway_refuses_work(gateway, stops):
    refused = gateway.call("request_shutdown", {"confirmation": "stop"})
    assert json.loads(refused.text)["accepted"] is False
    accepted = gateway.call("request_shutdown", {"confirmation": CONFIRMATION_PHRASE})
    assert json.loads(accepted.text)["accepted"] is True
    assert gateway.lifecycle.phase is Phase.STOPPED and stops == [1]
    late = gateway.call("search_tools", {"query": "add"})
    assert late.is_error and "stopped" in late.text


def test_render_only_compresses_when_it_pays():
    assert render({"result": 1}, compress=True) == '{"result":1}'
    rows = [{"id": f"note-{i:03d}", "title": f"Note {i}"} for i in range(20)]
    assert render(rows, compress=True).startswith(TABLE_LEGEND)
    assert render(rows, compress=False).startswith("[{")


# --- stdio framing -----------------------------------------------------------


def _rpc(method, params=None, request_id=1):
    message = {"jsonrpc": "2.0", "id": request_id, "method": method}
    if params is not None:
        message["params"] = params
    return json.dumps(message)


def test_stdio_handles_the_basic_methods(gateway):
    init = handle(gateway, _rpc("initialize", {}))
    assert init["result"]["serverInfo"]["name"] == "toolgate"
    listed = handle(gateway, _rpc("tools/list"))
    assert len(listed["result"]["tools"]) == 4
    called = handle(
        gateway,
        _rpc(
            "tools/call",
            {
                "name": "run_tool",
                "arguments": {"name": "calculator.sqrt", "arguments": {"x": 9}},
            },
        ),
    )
    assert called["result"]["isError"] is False
    assert json.loads(called["result"]["content"][0]["text"]) == {"result": 3.0}


def test_stdio_errors_and_notifications(gateway):
    assert handle(gateway, "{oops")["error"]["code"] == PARSE_ERROR
    assert handle(gateway, _rpc("resources/list"))["error"]["code"] == METHOD_NOT_FOUND
    assert (
        handle(
            gateway,
            json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}),
        )
        is None
    )


def test_stdio_writes_the_shutdown_reply_before_exiting(gateway):
    lines = [
        _rpc("initialize", {}, 1),
        _rpc(
            "tools/call",
            {
                "name": "request_shutdown",
                "arguments": {"confirmation": CONFIRMATION_PHRASE},
            },
            2,
        ),
        _rpc("tools/list", None, 3),  # never read: the loop has exited
    ]
    out = io.StringIO()
    serve(gateway, io.StringIO("\n".join(lines) + "\n"), out)
    replies = [json.loads(line) for line in out.getvalue().splitlines()]
    assert [r["id"] for r in replies] == [1, 2]
    assert json.loads(replies[1]["result"]["content"][0]["text"])["accepted"] is True


# --- economics ---------------------------------------------------------------


def test_lazy_discovery_is_an_order_of_magnitude_cheaper():
    result = economics()
    assert result["tools"] == 151
    assert result["lazy_total"] * 10 < result["eager"].tokens
    assert result["saving"] > 0.9


def test_tabular_output_is_smaller_for_lists():
    for _, as_json, tabular in compression():
        assert tabular < as_json

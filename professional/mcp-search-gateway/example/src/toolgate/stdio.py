"""A minimal MCP-style stdio transport: newline-delimited JSON-RPC 2.0.

Only the handful of methods a client needs to use the gateway are handled:
``initialize``, ``tools/list`` and ``tools/call``. Notifications (messages with
no ``id``) get no reply. This is deliberately protocol-light; a production
server would use an MCP SDK.

Run it with ``uv run python -m toolgate.stdio`` and type JSON lines.
"""

from __future__ import annotations

import json
import sys
from typing import IO, Any

from toolgate.backends import demo_backends
from toolgate.gateway import Gateway
from toolgate.lifecycle import Lifecycle, Phase

PROTOCOL_VERSION = "2025-06-18"
PARSE_ERROR = -32700
INVALID_REQUEST = -32600
METHOD_NOT_FOUND = -32601


def _error(request_id: Any, code: int, message: str) -> dict[str, Any]:
    return {
        "jsonrpc": "2.0",
        "id": request_id,
        "error": {"code": code, "message": message},
    }


def _ok(request_id: Any, result: dict[str, Any]) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": request_id, "result": result}


def handle(gateway: Gateway, line: str) -> dict[str, Any] | None:
    """Turn one request line into one response object (or None for notifications)."""
    try:
        message = json.loads(line)
    except json.JSONDecodeError as exc:
        return _error(None, PARSE_ERROR, f"parse error: {exc.msg}")
    if not isinstance(message, dict) or "method" not in message:
        return _error(None, INVALID_REQUEST, "expected a JSON-RPC request object")
    if "id" not in message:
        return None
    request_id, method = message["id"], message["method"]
    params = message.get("params") or {}
    if method == "initialize":
        return _ok(
            request_id,
            {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "toolgate", "version": "0.1.0"},
            },
        )
    if method == "tools/list":
        return _ok(request_id, {"tools": gateway.list_tools()})
    if method == "tools/call":
        result = gateway.call(params.get("name", ""), params.get("arguments") or {})
        return _ok(
            request_id,
            {
                "content": [{"type": "text", "text": result.text}],
                "isError": result.is_error,
            },
        )
    return _error(request_id, METHOD_NOT_FOUND, f"method not found: {method}")


def serve(gateway: Gateway, stdin: IO[str], stdout: IO[str]) -> None:
    """Read until EOF or until the gateway stops; every reply is flushed first."""
    for line in stdin:
        if not line.strip():
            continue
        response = handle(gateway, line)
        if response is not None:
            stdout.write(json.dumps(response, separators=(",", ":")) + "\n")
            stdout.flush()
        if gateway.lifecycle.phase is Phase.STOPPED:
            break


def main() -> None:
    gateway = Gateway(demo_backends(), Lifecycle(on_stopped=lambda: None))
    serve(gateway, sys.stdin, sys.stdout)


if __name__ == "__main__":
    main()

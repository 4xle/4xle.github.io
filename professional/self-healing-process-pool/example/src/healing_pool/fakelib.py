"""A stand-in for a native I/O library that only offers process-global config.

Real raster libraries often expose settings such as HTTP headers as global
key/value config: set once, applied to every subsequent request in the
process, regardless of which caller set it. Nothing here does real I/O.

``provider-b`` behaves like an object store that rejects requests carrying an
authentication scheme it does not support, answering ``501 Not Implemented``
rather than the 4xx a human would expect. That mismatch is what makes this
class of leak so hard to diagnose.
"""

from __future__ import annotations

from typing import Any

_CONFIG: dict[str, str] = {}


def set_config(key: str, value: str) -> None:
    _CONFIG[key] = value


def get_config(key: str) -> str | None:
    return _CONFIG.get(key)


def read(url: str) -> dict[str, Any]:
    header = _CONFIG.get("HTTP_HEADER")
    rejects_auth = url.startswith("store://provider-b/")
    status = 501 if rejects_auth and header is not None else 200
    return {"url": url, "status": status, "sent_header": header is not None}

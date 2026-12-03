"""A parser backed by generated source. It never runs in the host process."""

from __future__ import annotations

from citeheal.contract import Entry, validate_entries
from citeheal.parsers import BlockParser
from citeheal.sandbox import Sandbox, SandboxStatus


class SandboxedParser(BlockParser):
    def __init__(self, name: str, code: str, sandbox: Sandbox) -> None:
        self.name = name
        self._code = code
        self._sandbox = sandbox

    def parse(self, block: str) -> list[Entry]:
        result = self._sandbox.run(self._code, [block])
        if result.status is not SandboxStatus.OK or len(result.outputs) != 1:
            return []
        entries, _error = validate_entries(block, result.outputs[0])
        return entries

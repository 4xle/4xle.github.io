"""Run untrusted parser code in a fresh subprocess.

What this does guarantee:
  * the code runs in a separate interpreter, so a crash or an exception cannot take the
    host down, and a hang is killed on a wall-clock timeout;
  * the child gets an empty environment, a throwaway working directory, a CPU-time
    limit and a zero file-size limit (POSIX), and only ``re`` and ``typing`` import;
  * its output is decoded as JSON and then checked by the host, never trusted.

What this does NOT guarantee:
  * it is not a security boundary. The child runs as the same user on the same machine
    with the same network and file-system access the interpreter itself has. The
    restricted builtins slow an attacker down; they are well known to be escapable in
    CPython. Static checks and the empty environment reduce what a mistake can reach.
    They do not make hostile code safe;
  * there is no memory limit (address-space limits are unreliable on macOS);
  * a result that passes tells you the code ran and produced well-formed output, not
    that it is correct.
For code from a source you do not trust at all, use a container or a VM instead.
"""

from __future__ import annotations

import enum
import json
import subprocess
import sys
import tempfile
from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path

from citeheal.contract import parse_json

HARNESS = Path(__file__).with_name("_harness.py")
MARKER = "RESULT:"
MAX_OUTPUT_CHARS = 1_000_000


class SandboxStatus(enum.Enum):
    OK = "ok"
    TIMEOUT = "timeout"
    CRASH = "crash"
    BAD_OUTPUT = "bad output"


@dataclass(frozen=True)
class SandboxResult:
    status: SandboxStatus
    name: str = ""
    outputs: tuple[object, ...] = ()
    detail: str = ""


class Sandbox(ABC):
    @abstractmethod
    def run(self, code: str, blocks: list[str]) -> SandboxResult:
        """Run ``parse`` from ``code`` over each block and return the raw outputs."""


class SubprocessSandbox(Sandbox):
    def __init__(self, timeout: float = 5.0) -> None:
        self.timeout = timeout

    def run(self, code: str, blocks: list[str]) -> SandboxResult:
        payload = {"code": code, "blocks": blocks, "cpu_seconds": max(1, int(self.timeout))}
        with tempfile.TemporaryDirectory(prefix="citeheal-sandbox-") as workdir:
            proc = self._spawn(json.dumps(payload), workdir)
        if proc is None:
            return SandboxResult(SandboxStatus.TIMEOUT, detail=f"no result in {self.timeout}s")
        return _interpret(proc)

    def _spawn(self, stdin: str, workdir: str) -> subprocess.CompletedProcess[str] | None:
        """Start the child; None means it overran the wall-clock timeout and was killed."""
        command = [sys.executable, "-I", str(HARNESS)]
        try:
            return subprocess.run(
                command,
                input=stdin,
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=self.timeout,
                env={},
                cwd=workdir,
                check=False,
            )
        except subprocess.TimeoutExpired:
            return None


def _interpret(proc: subprocess.CompletedProcess[str]) -> SandboxResult:
    if proc.returncode != 0:
        tail = proc.stderr.strip().splitlines()[-1:] or [f"exit code {proc.returncode}"]
        return SandboxResult(SandboxStatus.CRASH, detail=tail[0][:200])
    lines = [ln for ln in proc.stdout.splitlines() if ln.startswith(MARKER)]
    if len(lines) != 1 or len(proc.stdout) > MAX_OUTPUT_CHARS:
        return SandboxResult(SandboxStatus.BAD_OUTPUT, detail="expected exactly one RESULT line")
    data, error = parse_json(lines[0][len(MARKER) :])
    if error is not None or not isinstance(data, dict):
        return SandboxResult(SandboxStatus.BAD_OUTPUT, detail=error or "result is not an object")
    outputs = data.get("outputs")
    if not isinstance(outputs, list):
        return SandboxResult(SandboxStatus.BAD_OUTPUT, detail="outputs is not a list")
    return SandboxResult(SandboxStatus.OK, str(data.get("name")), tuple(outputs))

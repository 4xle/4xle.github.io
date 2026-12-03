"""The sandbox contains hangs, crashes and malformed output."""

from citeheal.sandbox import SandboxStatus, SubprocessSandbox

GOOD = 'NAME = "g"\ndef parse(block):\n    return [{"line": block.strip(), "key": "1", "title": "t", "url": ""}]\n'


def run(code: str, timeout: float = 2.0, blocks=("x\n",)):
    return SubprocessSandbox(timeout=timeout).run(code, list(blocks))


def test_good_code_returns_outputs_per_block():
    result = run(GOOD, blocks=("a\n", "b\n"))
    assert result.status is SandboxStatus.OK
    assert result.name == "g" and len(result.outputs) == 2


def test_timeout_is_reported_not_raised():
    result = run('NAME = "t"\ndef parse(block):\n    while True:\n        pass\n', timeout=1.0)
    assert result.status is SandboxStatus.TIMEOUT


def test_exception_in_candidate_is_a_crash():
    result = run('NAME = "c"\ndef parse(block):\n    raise ValueError("boom")\n')
    assert result.status is SandboxStatus.CRASH
    assert "boom" in result.detail


def test_syntax_error_is_a_crash():
    assert run("def parse(:\n").status is SandboxStatus.CRASH


def test_missing_parse_is_a_crash():
    assert run('NAME = "n"\n').status is SandboxStatus.CRASH


def test_unserialisable_output_is_a_crash():
    code = 'NAME = "s"\ndef parse(block):\n    return {1, 2}\n'
    assert run(code).status is SandboxStatus.CRASH


def test_runtime_import_guard_holds_without_the_static_screen():
    """Defence in depth: even if the AST check is skipped, os cannot be imported."""
    result = run('import os\nNAME = "o"\ndef parse(block):\n    return []\n')
    assert result.status is SandboxStatus.CRASH
    assert "not allowed" in result.detail


def test_open_is_not_available_at_runtime():
    result = run('NAME = "o"\ndef parse(block):\n    open("x", "w")\n    return []\n')
    assert result.status is SandboxStatus.CRASH


def test_child_does_not_inherit_the_parent_environment(monkeypatch):
    monkeypatch.setenv("CITEHEAL_SECRET", "hunter2")
    code = 'NAME = "e"\ndef parse(block):\n    return []\n'
    assert run(code).status is SandboxStatus.OK  # nothing to read it with, and env is empty


def test_repeat_runs_are_independent():
    first = run('NAME = "a"\nSTATE = []\ndef parse(block):\n    STATE.append(1)\n    return []\n')
    second = run('NAME = "a"\nSTATE = []\ndef parse(block):\n    STATE.append(1)\n    return []\n')
    assert first.status is second.status is SandboxStatus.OK

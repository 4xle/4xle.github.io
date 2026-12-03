"""CLI behaviour, output formats and exit codes."""

import json
import subprocess
import sys

import pytest

from pystandards.cli import EXIT_OK, EXIT_USAGE, EXIT_VIOLATIONS, main

CLEAN = "x = 1\n"
WARN_ONLY = "from . import a\n"  # relative-import: warning
HAS_ERROR = "eval('1')\n"  # metaprogramming: error


@pytest.fixture
def project(write_tree, monkeypatch):
    """A temp dir used as cwd so config auto-discovery is isolated from the real repo."""

    def make(files):
        root = write_tree(files)
        monkeypatch.chdir(root)
        return root

    return make


def test_clean_exit_zero(project, capsys):
    project({"a.py": CLEAN})
    assert main(["a.py"]) == EXIT_OK
    assert "0 violations in 1 file(s)" in capsys.readouterr().out


def test_violation_exit_one_and_text_format(project, capsys):
    project({"a.py": WARN_ONLY})
    assert main(["a.py"]) == EXIT_VIOLATIONS
    out = capsys.readouterr().out
    assert "a.py:1:1: relative-import [warning]" in out
    assert "1 violation in 1 file(s)" in out


def test_json_output_is_valid_and_complete(project, capsys):
    project({"a.py": WARN_ONLY, "b.py": CLEAN})
    assert main(["a.py", "b.py", "--format", "json"]) == EXIT_VIOLATIONS
    data = json.loads(capsys.readouterr().out)
    assert data["summary"] == {
        "files_checked": 2,
        "violations": 1,
        "errors": 0,
        "by_rule": {"relative-import": 1},
    }
    violation = data["files"][0]["violations"][0]
    assert set(violation) == {"path", "line", "column", "rule", "message", "severity"}


def test_json_is_deterministic(project, capsys):
    project({"a.py": WARN_ONLY, "b.py": WARN_ONLY})
    main(["b.py", "a.py", "--format", "json"])
    first = capsys.readouterr().out
    main(["b.py", "a.py", "--format", "json"])
    assert capsys.readouterr().out == first


def test_missing_path_exit_two(project, capsys):
    project({})
    assert main(["nope.py"]) == EXIT_USAGE
    assert "no such path" in capsys.readouterr().err


def test_syntax_error_exit_two_even_without_violations(project, capsys):
    project({"a.py": "def (:\n"})
    assert main(["a.py"]) == EXIT_USAGE
    assert "syntax error" in capsys.readouterr().out


def test_tool_error_outranks_violations(project):
    project({"bad.py": "def (:\n", "a.py": WARN_ONLY})
    assert main(["bad.py", "a.py"]) == EXIT_USAGE


def test_no_paths_is_a_usage_error(project):
    project({})
    with pytest.raises(SystemExit) as exc:
        main([])
    assert exc.value.code == 2


def test_fail_on_error_ignores_warnings(project):
    project({"a.py": WARN_ONLY})
    assert main(["a.py", "--fail-on", "error"]) == EXIT_OK


def test_fail_on_error_still_fails_on_errors(project):
    project({"a.py": HAS_ERROR})
    assert main(["a.py", "--fail-on", "error"]) == EXIT_VIOLATIONS


def test_select_and_ignore(project, capsys):
    project({"a.py": "import os.path\nfrom . import a\n"})
    assert main(["a.py", "--select", "os-path"]) == EXIT_VIOLATIONS
    out = capsys.readouterr().out
    assert "os-path" in out and "relative-import" not in out
    assert main(["a.py", "--ignore", "os-path,relative-import"]) == EXIT_OK


def test_unknown_rule_code_is_a_usage_error(project, capsys):
    project({"a.py": CLEAN})
    assert main(["a.py", "--select", "nope"]) == EXIT_USAGE
    assert "unknown rule code" in capsys.readouterr().err


def test_config_autodiscovered_from_cwd(project):
    project({"a.py": WARN_ONLY, ".pystandards.json": json.dumps({"ignore": ["relative-import"]})})
    assert main(["a.py"]) == EXIT_OK


def test_no_config_flag_skips_discovery(project):
    project({"a.py": WARN_ONLY, ".pystandards.json": json.dumps({"ignore": ["relative-import"]})})
    assert main(["a.py", "--no-config"]) == EXIT_VIOLATIONS


def test_explicit_config(project):
    project({"a.py": WARN_ONLY, "alt.json": json.dumps({"ignore": ["relative-import"]})})
    assert main(["a.py", "--config", "alt.json"]) == EXIT_OK


def test_invalid_config_exit_two(project, capsys):
    project({"a.py": CLEAN, ".pystandards.json": json.dumps({"bogus": 1})})
    assert main(["a.py"]) == EXIT_USAGE
    assert "unknown config key" in capsys.readouterr().err


def test_missing_explicit_config_exit_two(project):
    project({"a.py": CLEAN})
    assert main(["a.py", "--config", "missing.json"]) == EXIT_USAGE


def test_cli_select_overrides_config_select(project):
    project({"a.py": WARN_ONLY, ".pystandards.json": json.dumps({"select": ["os-path"]})})
    assert main(["a.py"]) == EXIT_OK
    assert main(["a.py", "--select", "relative-import"]) == EXIT_VIOLATIONS


def test_cli_ignore_adds_to_config_ignore(project):
    project(
        {
            "a.py": "import os.path\nfrom . import a\n",
            ".pystandards.json": json.dumps({"ignore": ["os-path"]}),
        }
    )
    assert main(["a.py", "--ignore", "relative-import"]) == EXIT_OK


def test_config_options_change_behaviour(project):
    project(
        {
            "a.py": "def f():\n    a = 1\n    return a\n",
            ".pystandards.json": json.dumps({"options": {"max_function_lines": 1}}),
        }
    )
    assert main(["a.py"]) == EXIT_VIOLATIONS


def test_explicit_test_file_is_skipped(project, capsys):
    """Regression for the hook case: a single test file passed by name is not analysed."""
    project({"tests/test_a.py": WARN_ONLY})
    assert main(["tests/test_a.py"]) == EXIT_OK
    assert "0 violations in 0 file(s)" in capsys.readouterr().out


def test_directory_run_skips_tests_by_default(project):
    project({"src/a.py": CLEAN, "tests/test_a.py": WARN_ONLY})
    assert main(["."]) == EXIT_OK


def test_list_rules_shows_origins(capsys):
    assert main(["--list-rules"]) == EXIT_OK
    out = capsys.readouterr().out
    assert out.count("original rule") == 10
    assert out.count("example-only") >= 1
    assert "if-chain" in out


def test_module_entry_point_runs_as_subprocess(tmp_path):
    (tmp_path / "a.py").write_text(WARN_ONLY, encoding="utf-8")
    proc = subprocess.run(
        [sys.executable, "-m", "pystandards", "a.py", "--no-config"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == EXIT_VIOLATIONS
    assert "relative-import" in proc.stdout

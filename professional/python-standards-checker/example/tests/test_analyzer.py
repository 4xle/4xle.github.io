"""Analyser behaviour: parsing errors, ordering, suppression, exclusion and file discovery."""

from pathlib import Path

import pytest

from pystandards.analyzer import (
    analyse_file,
    analyse_paths,
    analyse_source,
    collect_files,
    glob_to_regex,
    is_excluded,
)
from pystandards.config import Config

BAD = "import os.path\nfrom . import x\n"


def test_syntax_error_is_recorded_not_raised():
    report = analyse_source("def broken(:\n", Path("x.py"), Config())
    assert report.violations == []
    assert report.error is not None and "syntax error" in report.error


def test_null_bytes_are_an_error_not_a_crash():
    report = analyse_source("x = 1\0\n", Path("x.py"), Config())
    assert report.error is not None


def test_undecodable_file_is_an_error(tmp_path):
    target = tmp_path / "bad.py"
    target.write_bytes(b"x = '\xff\xfe'\n")
    report = analyse_file(target, Config())
    assert report.error is not None and "cannot read" in report.error


def test_missing_file_is_an_error(tmp_path):
    report = analyse_file(tmp_path / "nope.py", Config())
    assert report.error is not None


def test_violations_sorted_by_position():
    src = "from . import b\nimport os.path\nfrom . import a\n"
    report = analyse_source(src, Path("x.py"), Config())
    assert [v.line for v in report.violations] == [1, 2, 3]


def test_same_line_sorted_by_column_then_rule():
    src = "import os.path; from . import a\n"
    report = analyse_source(src, Path("x.py"), Config())
    assert [v.column for v in report.violations] == sorted(v.column for v in report.violations)
    assert len(report.violations) == 2


def test_select_limits_rules():
    report = analyse_source(BAD, Path("x.py"), Config(select=frozenset({"os-path"})))
    assert {v.rule for v in report.violations} == {"os-path"}


def test_ignore_removes_rules():
    report = analyse_source(BAD, Path("x.py"), Config(ignore=frozenset({"os-path"})))
    assert {v.rule for v in report.violations} == {"relative-import"}


def test_select_then_ignore():
    config = Config(select=frozenset({"os-path", "relative-import"}), ignore=frozenset({"os-path"}))
    report = analyse_source(BAD, Path("x.py"), config)
    assert {v.rule for v in report.violations} == {"relative-import"}


# -------------------------------------------------------------- suppression
class TestSuppression:
    def test_bare_ignore_silences_every_rule_on_the_line(self):
        src = "import os.path  # pystandards: ignore\n"
        assert analyse_source(src, Path("x.py"), Config()).violations == []

    def test_specific_code_silences_only_that_rule(self):
        src = "import os.path; from . import a  # pystandards: ignore[os-path]\n"
        report = analyse_source(src, Path("x.py"), Config())
        assert {v.rule for v in report.violations} == {"relative-import"}

    def test_multiple_codes(self):
        src = "import os.path; from . import a  # pystandards: ignore[os-path, relative-import]\n"
        assert analyse_source(src, Path("x.py"), Config()).violations == []

    def test_wrong_code_does_not_silence(self):
        src = "import os.path  # pystandards: ignore[relative-import]\n"
        assert len(analyse_source(src, Path("x.py"), Config()).violations) == 1

    def test_only_the_marked_line(self):
        src = "import os.path  # pystandards: ignore\nfrom os.path import join\n"
        report = analyse_source(src, Path("x.py"), Config())
        assert [v.line for v in report.violations] == [2]

    def test_marker_inside_a_string_is_not_a_comment(self):
        src = 'x = "# pystandards: ignore"; import os.path\n'
        assert len(analyse_source(src, Path("x.py"), Config()).violations) == 1

    def test_suppress_function_level_rule_on_def_line(self):
        src = "def f():  # pystandards: ignore[fn-length]\n    a = 1\n    return a\n"
        report = analyse_source(src, Path("x.py"), Config(max_function_lines=1))
        assert [v for v in report.violations if v.rule == "fn-length"] == []

    def test_marker_must_be_a_comment_token_even_with_odd_spacing(self):
        src = "import os.path  #pystandards:ignore\n"
        assert analyse_source(src, Path("x.py"), Config()).violations == []


# ----------------------------------------------------------------- globbing
class TestGlobs:
    @pytest.mark.parametrize(
        ("pattern", "path", "expected"),
        [
            ("**/test_*.py", "a/b/test_x.py", True),
            ("**/test_*.py", "test_x.py", True),
            ("**/test_*.py", "a/b/x_test.py", False),
            ("**/tests/**", "pkg/tests/unit/a.py", True),
            ("**/tests/**", "pkg/testsuite/a.py", False),
            ("**/conftest.py", "pkg/conftest.py", True),
            ("build/*", "build/x.py", True),
            ("build/*", "build/sub/x.py", False),
            ("build/**", "build/sub/x.py", True),
            ("?.py", "a.py", True),
            ("?.py", "ab.py", False),
            ("a.b", "axb", False),
        ],
    )
    def test_glob_matching(self, pattern, path, expected):
        assert bool(glob_to_regex(pattern).fullmatch(path)) is expected

    def test_absolute_paths_match_by_suffix(self):
        assert is_excluded(Path("/abs/project/build/x.py"), ["build/*"])
        assert is_excluded(Path("/abs/project/tests/unit/a.py"), ["**/tests/**"])

    def test_non_matching_path_not_excluded(self):
        assert not is_excluded(Path("/abs/project/src/a.py"), ["**/tests/**", "**/test_*.py"])


# ----------------------------------------------------------------- discovery
class TestCollect:
    def test_directory_expansion_is_sorted_and_python_only(self, write_tree):
        root = write_tree({"b.py": "", "a.py": "", "notes.txt": "", "sub/c.py": ""})
        files = collect_files([root], Config(exclude=()))
        assert [f.name for f in files] == ["a.py", "b.py", "c.py"]

    def test_skip_dirs(self, write_tree):
        root = write_tree(
            {"keep.py": "", ".venv/lib/x.py": "", "__pycache__/y.py": "", "node_modules/z.py": ""}
        )
        assert [f.name for f in collect_files([root], Config(exclude=()))] == ["keep.py"]

    def test_default_excludes_test_files_found_by_directory(self, write_tree):
        root = write_tree(
            {"src/app.py": "", "tests/test_app.py": "", "src/test_inline.py": "", "conftest.py": ""}
        )
        assert [f.name for f in collect_files([root], Config())] == ["app.py"]

    def test_default_excludes_test_files_named_explicitly(self, write_tree):
        """Regression: editor/pre-commit hooks pass single files, which used to bypass exclusion."""
        root = write_tree({"src/app.py": "", "tests/test_app.py": ""})
        named = [root / "src/app.py", root / "tests/test_app.py"]
        assert [f.name for f in collect_files(named, Config())] == ["app.py"]

    def test_exclusion_can_be_cleared(self, write_tree):
        root = write_tree({"tests/test_app.py": ""})
        assert len(collect_files([root / "tests/test_app.py"], Config(exclude=()))) == 1

    def test_custom_exclude(self, write_tree):
        root = write_tree({"gen/a.py": "", "src/b.py": ""})
        files = collect_files([root], Config(exclude=("**/gen/**",)))
        assert [f.name for f in files] == ["b.py"]

    def test_duplicates_collapsed(self, write_tree):
        root = write_tree({"a.py": ""})
        assert len(collect_files([root, root / "a.py"], Config(exclude=()))) == 1

    def test_analyse_paths_reports_all_files(self, write_tree):
        root = write_tree({"a.py": BAD, "b.py": "x = 1\n", "broken.py": "def (:\n"})
        report = analyse_paths([root], Config(exclude=()))
        assert len(report.files) == 3
        assert len(report.violations) == 2
        assert len(report.errors) == 1

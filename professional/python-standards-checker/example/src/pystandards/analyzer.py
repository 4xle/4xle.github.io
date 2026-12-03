"""Turn source text or files into a :class:`Report`."""

import ast
import io
import re
import tokenize
from collections.abc import Iterable
from pathlib import Path

from pystandards.config import Config
from pystandards.models import FileReport, Report, Violation
from pystandards.registry import active_rules
from pystandards.rules.base import Context, Rule

SKIP_DIRS = frozenset(
    {".git", ".venv", "venv", "__pycache__", "node_modules", ".tox", ".pytest_cache", ".ruff_cache"}
)

_SUPPRESS = re.compile(r"#\s*pystandards:\s*ignore(?:\[([^\]]*)\])?")


def glob_to_regex(pattern: str) -> re.Pattern[str]:
    """Translate ``**``, ``*`` and ``?`` globs to a regex.

    Written by hand because ``PurePath.match`` treats ``**`` like ``*`` before Python 3.13,
    which would make the default ``**/tests/**`` exclusion behave differently by version.
    """
    out: list[str] = []
    i = 0
    while i < len(pattern):
        match pattern[i : i + 3], pattern[i : i + 2], pattern[i]:
            case "**/", _, _:
                out.append("(?:.*/)?")
                i += 3
            case _, "**", _:
                out.append(".*")
                i += 2
            case _, _, "*":
                out.append("[^/]*")
                i += 1
            case _, _, "?":
                out.append("[^/]")
                i += 1
            case _, _, char:
                out.append(re.escape(char))
                i += 1
    return re.compile("".join(out))


def is_excluded(path: Path, patterns: Iterable[str]) -> bool:
    """True if any suffix of ``path`` fully matches any pattern.

    Trying every suffix lets ``build/*`` match ``/abs/project/build/x.py`` as well as
    the relative form.
    """
    parts = path.as_posix().strip("/").split("/")
    suffixes = ["/".join(parts[i:]) for i in range(len(parts))]
    return any(
        regex.fullmatch(suffix) for regex in map(glob_to_regex, patterns) for suffix in suffixes
    )


def _suppressions(source: str) -> dict[int, frozenset[str] | None]:
    """Line -> codes suppressed there (None means every rule). Real comments only."""
    found: dict[int, frozenset[str] | None] = {}
    try:
        for tok in tokenize.generate_tokens(io.StringIO(source).readline):
            if tok.type != tokenize.COMMENT:
                continue
            hit = _SUPPRESS.search(tok.string)
            if hit is None:
                continue
            codes = hit.group(1)
            found[tok.start[0]] = (
                None
                if codes is None
                else frozenset(c.strip() for c in codes.split(",") if c.strip())
            )
    except (tokenize.TokenError, SyntaxError):
        return {}
    return found


def _suppressed(violation: Violation, table: dict[int, frozenset[str] | None]) -> bool:
    if violation.line not in table:
        return False
    codes = table[violation.line]
    return codes is None or violation.rule in codes


def analyse_source(
    source: str, path: Path, config: Config, rules: list[Rule] | None = None
) -> FileReport:
    """Parse ``source`` and run ``rules`` (default: those ``config`` enables)."""
    report = FileReport(path=path)
    try:
        tree = ast.parse(source, filename=str(path))
    except SyntaxError as exc:
        report.error = f"syntax error: {exc.msg} (line {exc.lineno})"
        return report
    except ValueError as exc:
        report.error = f"cannot parse: {exc}"
        return report

    ctx = Context(path=path, source=source, config=config)
    table = _suppressions(source)
    found: list[Violation] = []
    for rule in rules if rules is not None else active_rules(config):
        found.extend(rule.check(tree, ctx))
    kept = [v for v in found if not _suppressed(v, table)]
    report.violations = sorted(kept, key=lambda v: (v.line, v.column, v.rule))
    return report


def analyse_file(path: Path, config: Config, rules: list[Rule] | None = None) -> FileReport:
    try:
        source = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        return FileReport(path=path, error=f"cannot read: {exc}")
    return analyse_source(source, path, config, rules)


def collect_files(paths: Iterable[Path], config: Config) -> list[Path]:
    """Expand directories to ``*.py`` files and apply exclusions to every file.

    Exclusion applies to explicitly named files too. An editor hook or pre-commit passes
    individual files, and a test file handed over by name must still be skipped.
    """
    files: list[Path] = []
    for path in paths:
        if path.is_dir():
            for candidate in sorted(path.rglob("*.py")):
                if SKIP_DIRS.intersection(candidate.relative_to(path).parts):
                    continue
                files.append(candidate)
        else:
            files.append(path)
    unique = dict.fromkeys(files)
    return [f for f in unique if not is_excluded(f, config.exclude)]


def analyse_paths(paths: Iterable[Path], config: Config) -> Report:
    rules = active_rules(config)
    return Report(files=[analyse_file(f, config, rules) for f in collect_files(paths, config)])

"""Command-line entry point.

Exit codes:

* 0 - nothing at or above ``--fail-on``
* 1 - at least one violation at or above ``--fail-on``
* 2 - the tool could not do its job: bad config, missing path, unparseable file

A tool failure beats a violation count: a file that could not be parsed was *not
checked*, so reporting "clean" for it would be a false all-clear.
"""

import argparse
import sys
from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path

from pystandards.analyzer import analyse_paths
from pystandards.config import Config, ConfigError, check_codes, load_config
from pystandards.models import Report, Severity
from pystandards.registry import all_rules, known_codes
from pystandards.report import format_json, format_text

EXIT_OK = 0
EXIT_VIOLATIONS = 1
EXIT_USAGE = 2


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="pystandards", description="Check Python files against a set of coding rules."
    )
    parser.add_argument("paths", nargs="*", type=Path, help="files or directories to check")
    parser.add_argument("--config", type=Path, help="path to a config file")
    parser.add_argument("--no-config", action="store_true", help="ignore any config file")
    parser.add_argument("--select", help="comma-separated rule codes to run (overrides config)")
    parser.add_argument("--ignore", help="comma-separated rule codes to skip (adds to config)")
    parser.add_argument("--format", choices=("text", "json"), default="text")
    parser.add_argument("--fail-on", choices=[s.value for s in Severity], dest="fail_on")
    parser.add_argument("--list-rules", action="store_true", help="list rules and exit")
    return parser


def _codes(raw: str, key: str) -> frozenset[str]:
    return check_codes([c.strip() for c in raw.split(",") if c.strip()], known_codes(), key)


def _resolve_config(args: argparse.Namespace) -> Config:
    if args.no_config:
        config = Config()
    else:
        config = load_config(args.config, Path.cwd(), known_codes())
    if args.select:
        config = replace(config, select=_codes(args.select, "--select"))
    if args.ignore:
        config = replace(config, ignore=config.ignore | _codes(args.ignore, "--ignore"))
    if args.fail_on:
        config = replace(config, fail_on=Severity(args.fail_on))
    return config


def _list_rules() -> str:
    rows = []
    for rule in all_rules():
        source = f"original rule {rule.original_rule}" if rule.original_rule else rule.origin.value
        rows.append(f"{rule.code:<18} {rule.severity.value:<8} {source:<18} {rule.summary}")
    return "\n".join(rows)


def exit_code(report: Report, config: Config) -> int:
    if report.errors:
        return EXIT_USAGE
    threshold = config.fail_on.rank
    if any(v.severity.rank >= threshold for v in report.violations):
        return EXIT_VIOLATIONS
    return EXIT_OK


def main(argv: Sequence[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    if args.list_rules:
        print(_list_rules())
        return EXIT_OK
    if not args.paths:
        parser.error("no paths given")

    try:
        config = _resolve_config(args)
    except ConfigError as exc:
        print(f"pystandards: {exc}", file=sys.stderr)
        return EXIT_USAGE

    missing = [p for p in args.paths if not p.exists()]
    if missing:
        print(f"pystandards: no such path: {', '.join(map(str, missing))}", file=sys.stderr)
        return EXIT_USAGE

    report = analyse_paths(args.paths, config)
    match args.format:
        case "json":
            print(format_json(report))
        case _:
            print(format_text(report))
    return exit_code(report, config)

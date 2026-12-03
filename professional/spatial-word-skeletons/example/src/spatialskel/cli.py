"""Command line: skeleton, expand, rel, hook and proxy.

Exit codes: 0 success, 1 a handled failure (stale tag, unknown feature, bad file),
2 usage error. ``hook`` always exits 0, because a failing hook can block the agent.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
from pathlib import Path

from spatialskel.geometry import Document, load_json, parse_geojson_collection
from spatialskel.hook import DEFAULT_MAX_BYTES, CachedRenderer, DiskSizes, process
from spatialskel.proxy import MIN_REPLACE_BYTES, run_proxied
from spatialskel.relate import relate
from spatialskel.skeleton import StaleSkeleton, build_skeleton, expand, render_document

EXIT_OK, EXIT_FAIL, EXIT_USAGE = 0, 1, 2
_RANGE = "A..B, e.g. 0..20 (start inclusive, end exclusive)"


class SubprocessRunner:
    def run(self, argv: list[str]) -> tuple[int, str]:
        done = subprocess.run(argv, stdout=subprocess.PIPE, text=True, encoding="utf-8")
        return done.returncode, done.stdout


def _load(path: str) -> Document | None:
    target = Path(path)
    if not target.is_file():
        print(f"error: {path} is not a file", file=sys.stderr)
        return None
    doc = parse_geojson_collection(target.read_text(encoding="utf-8"))
    if doc is None:
        print(f"error: {path} is not a FeatureCollection this example can read", file=sys.stderr)
    return doc


def _parse_range(text: str) -> tuple[int, int] | None:
    start, sep, end = text.partition("..")
    if not (sep and start.isdigit() and end.isdigit()):
        return None
    return int(start), int(end)


def _cmd_skeleton(args: argparse.Namespace) -> int:
    doc = _load(args.file)
    if doc is None:
        return EXIT_FAIL
    sys.stdout.write(render_document(doc, Path(args.file).name, args.levels))
    return EXIT_OK


def _cmd_expand(args: argparse.Namespace) -> int:
    doc = _load(args.file)
    bounds = _parse_range(args.range)
    if doc is None:
        return EXIT_FAIL
    if bounds is None:
        print(f"error: range must look like {_RANGE}", file=sys.stderr)
        return EXIT_USAGE
    feature = doc.get(args.fid)
    if feature is None:
        print(f"error: no feature {args.fid}", file=sys.stderr)
        return EXIT_FAIL
    try:
        lines = expand(feature, bounds[0], bounds[1], args.tag)
    except (StaleSkeleton, IndexError) as problem:  # reported to the agent as text
        print(f"error: {problem}", file=sys.stderr)
        return EXIT_FAIL
    print("\n".join(lines))
    return EXIT_OK


def _cmd_rel(args: argparse.Namespace) -> int:
    doc = _load(args.file)
    if doc is None:
        return EXIT_FAIL
    a, b = doc.get(args.a), doc.get(args.b)
    if a is None or b is None:
        print("error: unknown feature id", file=sys.stderr)
        return EXIT_FAIL
    result = relate(build_skeleton(a), build_skeleton(b))
    print(result.render(args.a, args.b))
    return EXIT_OK


def _cmd_hook(args: argparse.Namespace) -> int:
    text = sys.stdin.read(1_048_576)
    payload = load_json(text)
    cache = Path(args.cache_dir) if args.cache_dir else Path(tempfile.gettempdir()) / "spatialskel"
    reply = process(payload, DiskSizes(), CachedRenderer(cache), args.max_bytes)
    if reply is not None:
        print(json.dumps(reply))
    return EXIT_OK


def _cmd_proxy(args: argparse.Namespace) -> int:
    argv = [a for a in args.command if a != "--"]
    if not argv:
        print("error: give a command after --", file=sys.stderr)
        return EXIT_USAGE
    code, text = run_proxied(argv, SubprocessRunner(), args.threshold)
    sys.stdout.write(text)
    return code


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="spatialskel", description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)
    skel = sub.add_parser("skeleton", help="one row per feature")
    skel.add_argument("file")
    skel.add_argument("--levels", type=int, default=None, help="cell depth below the cover")
    exp = sub.add_parser("expand", help="numbered raw vertices")
    exp.add_argument("file")
    exp.add_argument("fid")
    exp.add_argument("range", help=_RANGE)
    exp.add_argument("--tag", default=None, help="tag seen in the skeleton; stale if it differs")
    rel = sub.add_parser("rel", help="coarse relation between two features")
    rel.add_argument("file")
    rel.add_argument("a")
    rel.add_argument("b")
    hook = sub.add_parser("hook", help="pre-tool-use handler: JSON on stdin")
    hook.add_argument("--cache-dir", default=None)
    hook.add_argument("--max-bytes", type=int, default=DEFAULT_MAX_BYTES)
    proxy = sub.add_parser("proxy", help="run a command and summarise geometry values")
    proxy.add_argument("--threshold", type=int, default=MIN_REPLACE_BYTES)
    proxy.add_argument("command", nargs=argparse.REMAINDER)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    match args.cmd:
        case "skeleton":
            return _cmd_skeleton(args)
        case "expand":
            return _cmd_expand(args)
        case "rel":
            return _cmd_rel(args)
        case "hook":
            return _cmd_hook(args)
        case "proxy":
            return _cmd_proxy(args)
        case _:
            return EXIT_USAGE

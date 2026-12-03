"""Command line: generate a corpus, run phases, report, measure memory."""

import argparse
import json
import sys
from pathlib import Path

from docgraph.anchor import StubFallback
from docgraph.bench import hold_all_peak, two_pass_peak
from docgraph.corpus import CorpusPlan, generate, write_corpus
from docgraph.embed import HashingEmbedder
from docgraph.extract import StubExtractor
from docgraph.ingest import IngestService
from docgraph.pipeline import LocalIngestClient, Pipeline, RunConfig, parse_range
from docgraph.state import WorkStore
from docgraph.text import split_sections

DEMO_KEY = b"example-demo-key-not-a-secret"


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="docgraph")
    sub = parser.add_subparsers(dest="command", required=True)
    gen = sub.add_parser("generate", help="write a synthetic corpus")
    gen.add_argument("out", type=Path)
    gen.add_argument("--docs", type=int, default=200)
    gen.add_argument("--seed", type=int, default=7)
    run = sub.add_parser("run", help="run pipeline phases")
    run.add_argument("--corpus", type=Path, required=True)
    run.add_argument("--work", type=Path, default=Path("work.db"))
    run.add_argument("--target", type=Path, default=Path("graph.db"))
    run.add_argument("--phase-range", default="all", help="e.g. extract:load, :anchor, cluster")
    run.add_argument("--force", action="store_true", help="clear markers in the range first")
    run.add_argument("--llm-anchor", action="store_true", help="enable the anchoring fallback")
    sub.add_parser("bench", help="two-pass versus hold-all memory")
    return parser


def _run(args: argparse.Namespace) -> int:
    parsed = parse_range(args.phase_range)
    if parsed.error is not None:
        print(f"error: {parsed.error}", file=sys.stderr)
        return 2
    if not args.corpus.is_dir():
        print(f"error: {args.corpus} is not a directory", file=sys.stderr)
        return 2
    work = WorkStore(args.work)
    service = IngestService(args.target, DEMO_KEY)
    pipeline = Pipeline(work, args.corpus, HashingEmbedder(), StubExtractor(), StubFallback(),
                        LocalIngestClient(service, DEMO_KEY))
    report = pipeline.run(RunConfig(parsed.phases, args.force, args.llm_anchor))
    print(json.dumps(report.__dict__, indent=2, sort_keys=True))
    return 1 if report.blocked else 0


def _bench() -> int:
    docs = generate(CorpusPlan(docs=60, exact_duplicates=0, nul_variants=0, pii_docs=0))
    pool = [s for text in docs.values() for s in split_sections(text)]
    rows = []
    for n in (2_000, 8_000, 32_000):
        rows.append({"sections": n, "two_pass_kib": two_pass_peak(n, pool) // 1024,
                     "hold_all_kib": hold_all_peak(n, pool) // 1024})
    print(json.dumps(rows, indent=2))
    return 0


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    match args.command:
        case "generate":
            count = write_corpus(CorpusPlan(docs=args.docs, seed=args.seed), args.out)
            print(f"wrote {count} documents to {args.out}")
            return 0
        case "run":
            return _run(args)
        case _:
            return _bench()

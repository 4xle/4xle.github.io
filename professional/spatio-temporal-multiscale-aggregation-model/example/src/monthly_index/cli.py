"""``monthly-index demo``: build synthetic data, backfill, then run a monthly tick."""

from __future__ import annotations

import argparse
import time
from datetime import date
from pathlib import Path

from monthly_index.assess import assess_trailing
from monthly_index.backfill import COLLECTION_START, backfill_stats, write_assessments
from monthly_index.bucket import LocalBucket
from monthly_index.manifest import build_manifest, write_manifest
from monthly_index.months import Month
from monthly_index.results import ResultStore
from monthly_index.scheduler import run_monthly
from monthly_index.synthetic import parcels, populate


def demo(root: Path) -> None:
    bucket = LocalBucket(root)
    history_end = Month(2024, 8)
    populate(bucket, COLLECTION_START, history_end)
    manifest = build_manifest(bucket)
    write_manifest(bucket, manifest)
    print(f"manifest: {len(manifest.months)} months, {len(manifest.orphans)} orphans")

    started = time.perf_counter()
    report = backfill_stats(bucket, manifest, parcels(), COLLECTION_START, history_end)
    elapsed = time.perf_counter() - started
    print(
        f"backfill: computed={report.computed} skipped={report.skipped} in {elapsed:.2f}s"
    )

    rerun = backfill_stats(bucket, manifest, parcels(), COLLECTION_START, history_end)
    print(f"re-run:   computed={rerun.computed} skipped={rerun.skipped}")

    write_assessments(bucket, parcels(), history_end)
    ResultStore(bucket).mark_completed(history_end)

    plan, _ = run_monthly(date(2024, 10, 3), bucket, parcels())
    print(f"tick 2024-10-03: {plan.action} ({plan.reason})")
    populate(bucket, Month(2024, 9), Month(2024, 9))
    plan, tick = run_monthly(date(2024, 10, 9), bucket, parcels())
    print(f"tick 2024-10-09: {plan.action} ({plan.reason}), computed={tick.computed}")

    print("\n12-month view ending 2024-09 (z-score vs same month in earlier years):")
    results = ResultStore(bucket)
    for parcel in parcels():
        row = assess_trailing(results.series(parcel.parcel_id), Month(2024, 9), 12)
        cells = " ".join(f"{a.z:+5.1f}" if a.z is not None else "  n/a" for a in row)
        print(f"  {parcel.parcel_id}  {cells}")


def main() -> None:
    parser = argparse.ArgumentParser(prog="monthly-index")
    sub = parser.add_subparsers(dest="command", required=True)
    run_demo = sub.add_parser("demo", help="run the end-to-end demo on synthetic data")
    run_demo.add_argument(
        "--out", type=Path, required=True, help="directory to use as the bucket"
    )
    args = parser.parse_args()
    if args.command == "demo":
        demo(args.out)


if __name__ == "__main__":
    main()

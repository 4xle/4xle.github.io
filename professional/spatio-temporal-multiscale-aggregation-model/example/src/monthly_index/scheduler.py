"""The monthly trigger.

Run on a timer (cron, a task queue beat, anything). Each tick decides what to
do from three facts: today's date, which months the manifest lists, and the
ledger's high-water mark. It never assumes the upstream raster arrived on
time, and it catches up on any months a previous tick missed.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from enum import StrEnum

from monthly_index.backfill import RunReport, backfill_stats, write_assessments
from monthly_index.bucket import LocalBucket
from monthly_index.manifest import Manifest, build_manifest, write_manifest
from monthly_index.months import Month, last_complete_month, month_range
from monthly_index.results import ResultStore
from monthly_index.zonal import Parcel


class Action(StrEnum):
    RUN = "run"
    WAITING = "waiting"
    UP_TO_DATE = "up_to_date"
    NEEDS_BACKFILL = "needs_backfill"


@dataclass(frozen=True)
class RunPlan:
    action: Action
    target: Month
    months: tuple[Month, ...]
    reason: str


def plan_monthly_run(
    today: date, manifest: Manifest, completed: Month | None
) -> RunPlan:
    target = last_complete_month(today)
    if completed is None:
        return RunPlan(
            Action.NEEDS_BACKFILL, target, (), "no history yet: run the backfill first"
        )
    if completed >= target:
        return RunPlan(Action.UP_TO_DATE, target, (), f"completed through {completed}")
    ready: list[Month] = []
    for month in month_range(completed.shift(1), target):
        match manifest.get(month):
            case None:
                break  # keep the ledger contiguous: never skip over a hole
            case _:
                ready.append(month)
    if not ready:
        return RunPlan(
            Action.WAITING, target, (), f"{completed.shift(1)} not published yet"
        )
    return RunPlan(
        Action.RUN, target, tuple(ready), f"processing {len(ready)} month(s)"
    )


def run_monthly(
    today: date, bucket: LocalBucket, parcels: Sequence[Parcel]
) -> tuple[RunPlan, RunReport]:
    manifest = build_manifest(bucket)
    write_manifest(bucket, manifest)
    results = ResultStore(bucket)
    plan = plan_monthly_run(today, manifest, results.last_completed())
    report = RunReport()
    if plan.action is not Action.RUN:
        return plan, report
    for month in plan.months:
        month_report = backfill_stats(bucket, manifest, parcels, month, month)
        report.computed += month_report.computed
        report.skipped += month_report.skipped
        if not month_report.clean:
            report.failed_months.update(month_report.failed_months)
            break  # the ledger stays at the last good month; next tick retries
        write_assessments(bucket, parcels, month)
        results.mark_completed(month)
    return plan, report

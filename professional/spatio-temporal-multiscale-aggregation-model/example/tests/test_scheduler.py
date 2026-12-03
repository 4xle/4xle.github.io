import json
from datetime import date

from conftest import constant_raster

from monthly_index.bucket import LocalBucket
from monthly_index.manifest import build_manifest
from monthly_index.months import Month, month_range
from monthly_index.raster import raster_keys, write_raster
from monthly_index.results import ResultStore
from monthly_index.scheduler import Action, plan_monthly_run, run_monthly
from monthly_index.zonal import Parcel, Polygon

PARCELS = [Parcel("parcel-a", (Polygon(((0, 0), (100, 0), (100, 100), (0, 100))),))]


def publish(bucket: LocalBucket, start: Month, end: Month) -> None:
    for month in month_range(start, end):
        write_raster(bucket, month, constant_raster(0.5))


def test_plans_the_previous_full_month(bucket: LocalBucket) -> None:
    publish(bucket, Month(2024, 1), Month(2024, 5))
    plan = plan_monthly_run(date(2024, 6, 2), build_manifest(bucket), Month(2024, 4))
    assert plan.action is Action.RUN
    assert plan.months == (Month(2024, 5),)


def test_waits_when_upstream_has_not_published(bucket: LocalBucket) -> None:
    publish(bucket, Month(2024, 1), Month(2024, 4))
    plan = plan_monthly_run(date(2024, 6, 2), build_manifest(bucket), Month(2024, 4))
    assert plan.action is Action.WAITING


def test_catches_up_on_missed_months(bucket: LocalBucket) -> None:
    publish(bucket, Month(2023, 10), Month(2024, 2))
    plan = plan_monthly_run(date(2024, 3, 15), build_manifest(bucket), Month(2023, 11))
    assert plan.months == (Month(2023, 12), Month(2024, 1), Month(2024, 2))


def test_never_skips_over_a_hole(bucket: LocalBucket) -> None:
    publish(bucket, Month(2024, 1), Month(2024, 1))
    publish(bucket, Month(2024, 3), Month(2024, 3))
    plan = plan_monthly_run(date(2024, 4, 1), build_manifest(bucket), Month(2023, 12))
    assert plan.months == (Month(2024, 1),)


def test_requires_backfill_before_first_tick(bucket: LocalBucket) -> None:
    plan = plan_monthly_run(date(2024, 4, 1), build_manifest(bucket), None)
    assert plan.action is Action.NEEDS_BACKFILL


def test_run_advances_ledger_and_writes_assessments(bucket: LocalBucket) -> None:
    publish(bucket, Month(2020, 1), Month(2024, 5))
    results = ResultStore(bucket)
    results.mark_completed(Month(2024, 4))
    plan, report = run_monthly(date(2024, 6, 2), bucket, PARCELS)
    assert plan.action is Action.RUN
    assert report.computed == 1
    assert results.last_completed() == Month(2024, 5)
    body = json.loads(bucket.get("results/assessments/parcel=parcel-a/2024-05.json"))
    assert len(body["twelve_month"]) == 12
    assert body["one_month"]["month"] == "2024-05"


def test_failed_month_holds_the_ledger_back(bucket: LocalBucket) -> None:
    publish(bucket, Month(2024, 1), Month(2024, 3))
    bucket.put(raster_keys(Month(2024, 2))[0], b"corrupt")
    results = ResultStore(bucket)
    results.mark_completed(Month(2024, 1))
    _, report = run_monthly(date(2024, 4, 1), bucket, PARCELS)
    assert Month(2024, 2) in report.failed_months
    assert results.last_completed() == Month(2024, 1)

from monthly_index.assess import Status, assess_month
from monthly_index.backfill import COLLECTION_START, backfill_stats
from monthly_index.bucket import LocalBucket
from monthly_index.manifest import build_manifest
from monthly_index.months import Month, month_range
from monthly_index.results import ResultStore
from monthly_index.synthetic import DISTURBANCE_FROM, parcels, populate


def test_disturbed_parcel_is_the_outlier_after_the_event(bucket: LocalBucket) -> None:
    end = Month(2024, 8)
    populate(bucket, COLLECTION_START, end)
    report = backfill_stats(
        bucket, build_manifest(bucket), parcels(), COLLECTION_START, end
    )
    assert report.clean

    results = ResultStore(bucket)
    series = {p.parcel_id: results.series(p.parcel_id) for p in parcels()}
    for month in month_range(DISTURBANCE_FROM, end):
        z = {pid: assess_month(s, month).z for pid, s in series.items()}
        assert all(v is not None for v in z.values())
        assert min(z, key=lambda pid: z[pid]) == "parcel-003", month
        assert z["parcel-003"] < 0


def test_first_three_years_have_no_baseline(bucket: LocalBucket) -> None:
    populate(bucket, COLLECTION_START, Month(2019, 1))
    backfill_stats(
        bucket, build_manifest(bucket), parcels(), COLLECTION_START, Month(2019, 1)
    )
    series = ResultStore(bucket).series("parcel-001")
    assert assess_month(series, Month(2018, 12)).status is Status.INSUFFICIENT_HISTORY
    assert assess_month(series, Month(2019, 1)).status is Status.OK

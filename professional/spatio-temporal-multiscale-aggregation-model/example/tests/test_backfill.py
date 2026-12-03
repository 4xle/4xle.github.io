from pathlib import Path

import pytest
from conftest import constant_raster

from monthly_index.backfill import backfill_stats
from monthly_index.bucket import LocalBucket
from monthly_index.manifest import build_manifest
from monthly_index.months import Month, month_range
from monthly_index.raster import raster_keys, write_raster
from monthly_index.results import STATS_PREFIX, ResultStore
from monthly_index.zonal import Parcel, Polygon

START, END = Month(2016, 1), Month(2016, 6)
PARCELS = [
    Parcel("parcel-a", (Polygon(((0, 50), (50, 50), (50, 100), (0, 100))),)),
    Parcel("parcel-b", (Polygon(((50, 0), (100, 0), (100, 50), (50, 50))),)),
]


class FlakyBucket(LocalBucket):
    """Simulates a crash: raises after ``allowed`` result writes."""

    def __init__(self, root: Path, allowed: int) -> None:
        super().__init__(root)
        self.allowed = allowed

    def put(self, key: str, data: bytes) -> None:
        if key.startswith(STATS_PREFIX):
            if self.allowed == 0:
                raise RuntimeError("worker killed")
            self.allowed -= 1
        super().put(key, data)


def seed(bucket: LocalBucket) -> None:
    for i, month in enumerate(month_range(START, END)):
        write_raster(bucket, month, constant_raster(0.1 * (i + 1)))


def snapshot(bucket: LocalBucket) -> dict[str, bytes]:
    return {k: bucket.get(k) for k in bucket.list(STATS_PREFIX)}


def test_full_run_then_rerun_is_a_no_op(bucket: LocalBucket) -> None:
    seed(bucket)
    manifest = build_manifest(bucket)
    first = backfill_stats(bucket, manifest, PARCELS, START, END)
    assert (first.computed, first.skipped) == (12, 0)
    before = snapshot(bucket)
    second = backfill_stats(bucket, manifest, PARCELS, START, END)
    assert (second.computed, second.skipped) == (0, 12)
    assert snapshot(bucket) == before


def test_interrupted_run_resumes_to_identical_output(tmp_path: Path) -> None:
    reference = LocalBucket(tmp_path / "reference")
    seed(reference)
    backfill_stats(reference, build_manifest(reference), PARCELS, START, END)

    flaky = FlakyBucket(tmp_path / "flaky", allowed=5)
    seed(flaky)
    manifest = build_manifest(flaky)
    with pytest.raises(RuntimeError, match="worker killed"):
        backfill_stats(flaky, manifest, PARCELS, START, END)
    assert len(snapshot(flaky)) == 5

    flaky.allowed = 1_000
    resumed = backfill_stats(flaky, manifest, PARCELS, START, END)
    assert (resumed.computed, resumed.skipped) == (7, 5)
    assert snapshot(flaky) == snapshot(reference)


def test_reprocessed_month_is_recomputed(bucket: LocalBucket) -> None:
    seed(bucket)
    backfill_stats(bucket, build_manifest(bucket), PARCELS, START, END)
    write_raster(bucket, Month(2016, 3), constant_raster(0.9))
    report = backfill_stats(bucket, build_manifest(bucket), PARCELS, START, END)
    assert report.computed == 2
    assert ResultStore(bucket).series("parcel-a")[Month(2016, 3)] == pytest.approx(0.9)


def test_corrupt_month_is_reported_and_others_continue(bucket: LocalBucket) -> None:
    seed(bucket)
    data_key, _ = raster_keys(Month(2016, 2))
    bucket.put(data_key, b"not a numpy file")
    report = backfill_stats(bucket, build_manifest(bucket), PARCELS, START, END)
    assert list(report.failed_months) == [Month(2016, 2)]
    assert report.computed == 10
    assert Month(2016, 2) not in ResultStore(bucket).series("parcel-a")


def test_unpublished_months_are_reported_as_missing(bucket: LocalBucket) -> None:
    seed(bucket)
    report = backfill_stats(
        bucket, build_manifest(bucket), PARCELS, START, Month(2016, 8)
    )
    assert report.missing_months == [Month(2016, 7), Month(2016, 8)]
    assert not report.clean


def test_raster_swapped_after_manifest_is_refused(bucket: LocalBucket) -> None:
    seed(bucket)
    manifest = build_manifest(bucket)
    write_raster(bucket, Month(2016, 4), constant_raster(0.0))
    report = backfill_stats(bucket, manifest, PARCELS, START, END)
    assert report.failed_months == {
        Month(2016, 4): "raster changed since manifest was built"
    }

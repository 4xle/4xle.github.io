from conftest import constant_raster

from monthly_index.bucket import LocalBucket
from monthly_index.manifest import build_manifest
from monthly_index.months import Month
from monthly_index.raster import raster_keys, write_raster


def test_lists_complete_months_in_order(bucket: LocalBucket) -> None:
    for month in (Month(2016, 3), Month(2016, 1), Month(2016, 2)):
        write_raster(bucket, month, constant_raster(0.5))
    manifest = build_manifest(bucket)
    assert manifest.months == (Month(2016, 1), Month(2016, 2), Month(2016, 3))
    assert manifest.orphans == ()


def test_reports_gaps_from_collection_start(bucket: LocalBucket) -> None:
    write_raster(bucket, Month(2016, 1), constant_raster(0.5))
    write_raster(bucket, Month(2016, 4), constant_raster(0.5))
    assert build_manifest(bucket).gaps(Month(2016, 1)) == [
        Month(2016, 2),
        Month(2016, 3),
    ]


def test_half_written_month_is_an_orphan_not_an_entry(bucket: LocalBucket) -> None:
    write_raster(bucket, Month(2016, 1), constant_raster(0.5))
    data_key, _ = raster_keys(Month(2016, 2))
    bucket.put(data_key, b"partial upload, no sidecar yet")
    manifest = build_manifest(bucket)
    assert manifest.months == (Month(2016, 1),)
    assert manifest.orphans == (data_key,)


def test_misfiled_object_is_an_orphan(bucket: LocalBucket) -> None:
    bucket.put("index/year=2016/month=02/index_201603.npy", b"wrong partition")
    bucket.put("index/notes.txt", b"stray")
    manifest = build_manifest(bucket)
    assert manifest.months == ()
    assert len(manifest.orphans) == 2


def test_fingerprint_changes_when_raster_is_reprocessed(bucket: LocalBucket) -> None:
    write_raster(bucket, Month(2016, 1), constant_raster(0.5))
    before = build_manifest(bucket).get(Month(2016, 1))
    write_raster(bucket, Month(2016, 1), constant_raster(0.6))
    after = build_manifest(bucket).get(Month(2016, 1))
    assert before is not None and after is not None
    assert before.fingerprint != after.fingerprint

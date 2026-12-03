"""Resumable, idempotent computation of per-parcel monthly statistics.

Work unit: one (parcel, month). A unit is skipped when a stored result exists
*and* was computed from the same raster bytes the manifest lists now. So:

* re-running after a crash picks up exactly where it stopped;
* re-running a finished job writes nothing;
* a month whose raster is reprocessed upstream is recomputed automatically.

A bad month is recorded and skipped; it never aborts the other months.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field

from monthly_index.assess import assess_month, assess_trailing
from monthly_index.bucket import LocalBucket
from monthly_index.manifest import Manifest
from monthly_index.months import Month, month_range
from monthly_index.raster import RasterFormatError, read_raster
from monthly_index.results import ResultStore
from monthly_index.zonal import MaskCache, Parcel, zonal_stats

COLLECTION_START = Month(2016, 1)


@dataclass
class RunReport:
    computed: int = 0
    skipped: int = 0
    missing_months: list[Month] = field(default_factory=list)
    failed_months: dict[Month, str] = field(default_factory=dict)

    @property
    def clean(self) -> bool:
        return not self.missing_months and not self.failed_months


def backfill_stats(
    bucket: LocalBucket,
    manifest: Manifest,
    parcels: Sequence[Parcel],
    start: Month,
    end: Month,
    masks: MaskCache | None = None,
) -> RunReport:
    results = ResultStore(bucket)
    masks = masks if masks is not None else MaskCache()
    report = RunReport()
    for month in month_range(start, end):
        entry = manifest.get(month)
        if entry is None:
            report.missing_months.append(month)
            continue
        todo = [
            p
            for p in parcels
            if results.source_of(p.parcel_id, month) != entry.fingerprint
        ]
        report.skipped += len(parcels) - len(todo)
        if not todo:
            continue
        try:
            raster, read_fingerprint = read_raster(bucket, month)
        except RasterFormatError as exc:
            report.failed_months[month] = str(exc)
            continue
        if read_fingerprint != entry.fingerprint:
            report.failed_months[month] = "raster changed since manifest was built"
            continue
        for parcel in todo:
            stats = zonal_stats(raster, masks.get(parcel, raster.grid))
            results.write_stats(parcel.parcel_id, month, stats, entry.fingerprint)
            report.computed += 1
    return report


def write_assessments(
    bucket: LocalBucket, parcels: Sequence[Parcel], month: Month
) -> None:
    """Store the 1-month and trailing 12-month assessments for ``month``."""
    results = ResultStore(bucket)
    for parcel in parcels:
        series = results.series(parcel.parcel_id)
        results.write_assessments(
            parcel.parcel_id,
            month,
            {
                "one_month": assess_month(series, month).to_dict(),
                "twelve_month": [
                    a.to_dict() for a in assess_trailing(series, month, 12)
                ],
            },
        )

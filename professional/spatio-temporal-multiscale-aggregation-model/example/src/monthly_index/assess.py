"""Turn a parcel's monthly series into anomaly assessments.

The question an assessment answers: "is this parcel's index unusual for this
time of year?" Seasonality dominates a monthly vegetation index, so a month is
only ever compared with the same calendar month in earlier years. Using only
*earlier* years keeps the assessment of a past month identical whether it is
computed today or recomputed later during a backfill.
"""

from __future__ import annotations

import statistics
from collections.abc import Mapping
from dataclasses import asdict, dataclass
from enum import StrEnum

from monthly_index.months import Month, trailing

MIN_BASELINE_YEARS = 3
Z_LIMIT = 4.0
_FLAT = 1e-9


class Status(StrEnum):
    OK = "ok"
    NO_DATA = "no_data"
    INSUFFICIENT_HISTORY = "insufficient_history"
    FLAT_BASELINE = "flat_baseline"


@dataclass(frozen=True)
class Assessment:
    month: Month
    status: Status
    value: float | None
    baseline_mean: float | None
    baseline_std: float | None
    baseline_years: int
    z: float | None
    band: str | None

    def to_dict(self) -> dict:
        body = asdict(self)
        body["month"] = str(self.month)
        body["status"] = self.status.value
        return body


def band(z: float) -> str:
    if z <= -2:
        return "well below normal"
    if z <= -1:
        return "below normal"
    if z < 1:
        return "typical"
    if z < 2:
        return "above normal"
    return "well above normal"


def baseline(series: Mapping[Month, float | None], month: Month) -> list[float]:
    """Same calendar month, strictly earlier years, missing values dropped."""
    return [
        value
        for m, value in series.items()
        if m.month == month.month and m.year < month.year and value is not None
    ]


def assess_month(series: Mapping[Month, float | None], month: Month) -> Assessment:
    value = series.get(month)
    history = baseline(series, month)
    years = len(history)
    match (value, years):
        case (None, _):
            return Assessment(
                month, Status.NO_DATA, None, None, None, years, None, None
            )
        case (_, n) if n < MIN_BASELINE_YEARS:
            return Assessment(
                month, Status.INSUFFICIENT_HISTORY, value, None, None, years, None, None
            )
        case _:
            mean = statistics.fmean(history)
            std = statistics.stdev(history)
            match std:
                case s if s < _FLAT:
                    return Assessment(
                        month, Status.FLAT_BASELINE, value, mean, std, years, None, None
                    )
                case _:
                    z = max(-Z_LIMIT, min(Z_LIMIT, (value - mean) / std))
                    return Assessment(
                        month, Status.OK, value, mean, std, years, round(z, 3), band(z)
                    )


def assess_trailing(
    series: Mapping[Month, float | None], end: Month, count: int
) -> list[Assessment]:
    """One assessment per month for the ``count`` months ending at ``end``, oldest first."""
    return [assess_month(series, m) for m in trailing(end, count)]

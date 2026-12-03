"""Raw disturbance layers and their reclassification into a change model.

The raw layers mirror the public NASA/JPL OPERA DIST-ALERT product:

* ``status`` (VEG-DIST-STATUS, uint8): 0 = no disturbance; 1/2/3 = first,
  provisional and confirmed detection below 50 % vegetation-cover loss;
  4/5/6 = the same three stages at or above 50 %; 7/8 = confirmed and
  finished (below / at or above 50 %); 255 = no data.
* ``date_days`` (VEG-DIST-DATE, int16): days since 2020-12-31 of the first
  anomalous observation; 0 = no disturbance, -1 = no data.
* ``confidence`` (VEG-DIST-CONF, int16): anomaly-strength score; 0 = none,
  -1 = no data.

Only status codes 3 and 6 (confirmed and still ongoing) count as change in
this re-implementation. First and provisional detections (1, 2, 4, 5) are
ignored because they have not yet been confirmed; the finished codes 7 and 8
are also excluded here, which is a simplification worth knowing about.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray

STATUS_NODATA = 255
CONFIRMED_ONGOING = (3, 6)
DATE_EPOCH = np.datetime64("2020-12-31", "D")
DATE_NONE = 0
CONF_NODATA = -1

NOT_A_DATE = np.datetime64("NaT", "D")


@dataclass(frozen=True)
class DistLayers:
    """One vintage of raw DIST layers on a common pixel grid."""

    status: NDArray[np.uint8]
    date_days: NDArray[np.int16]
    confidence: NDArray[np.int16]

    def __post_init__(self) -> None:
        if self.status.ndim != 2:
            raise ValueError(f"layers must be 2D, got status shape {self.status.shape}")
        shapes = {self.status.shape, self.date_days.shape, self.confidence.shape}
        if len(shapes) != 1:
            raise ValueError(f"layer shapes differ: {sorted(shapes)}")

    @property
    def shape(self) -> tuple[int, int]:
        return (int(self.status.shape[0]), int(self.status.shape[1]))


@dataclass(frozen=True)
class ChangeLayers:
    """Reclassified change model: what changed, when, and how confidently.

    ``change_date`` is ``NaT`` and ``confidence`` is 0 wherever
    ``confirmed`` is False, so callers never have to re-check sentinels.
    """

    valid: NDArray[np.bool_]
    confirmed: NDArray[np.bool_]
    change_date: NDArray[np.datetime64]
    confidence: NDArray[np.int16]

    @property
    def shape(self) -> tuple[int, int]:
        return (int(self.valid.shape[0]), int(self.valid.shape[1]))


def decode_dates(date_days: NDArray[np.int16]) -> NDArray[np.datetime64]:
    """Turn days-since-epoch integers into ``datetime64[D]``; sentinels become NaT."""
    dates = DATE_EPOCH + date_days.astype("timedelta64[D]")
    return np.where(date_days > DATE_NONE, dates, NOT_A_DATE)


def reclassify(raw: DistLayers) -> ChangeLayers:
    """Collapse the alert lifecycle into confirmed / not confirmed.

    A confirmed status without a usable date is treated as not confirmed:
    a change we cannot place in time cannot contribute to freshness.
    """
    valid = raw.status != STATUS_NODATA
    dated = raw.date_days > DATE_NONE
    confirmed = valid & np.isin(raw.status, CONFIRMED_ONGOING) & dated

    change_date = np.where(confirmed, decode_dates(raw.date_days), NOT_A_DATE)
    confidence = np.where(confirmed & (raw.confidence > 0), raw.confidence, 0).astype(
        np.int16
    )
    return ChangeLayers(
        valid=valid,
        confirmed=confirmed,
        change_date=change_date,
        confidence=confidence,
    )

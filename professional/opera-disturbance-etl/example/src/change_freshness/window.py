"""The time window a freshness answer is allowed to look back over."""

from __future__ import annotations

import datetime as dt

# Roughly four years. Older change is history, not freshness, and the
# archive's early years are the least consistent.
LOOKBACK_CAP_DAYS = 1460


def clamp_window_start(
    requested_start: dt.date, as_of: dt.date, max_lookback_days: int
) -> dt.date:
    """Return the later of ``requested_start`` and ``as_of - max_lookback_days``."""
    if max_lookback_days < 0:
        raise ValueError(f"max_lookback_days must be >= 0, got {max_lookback_days}")
    if requested_start > as_of:
        raise ValueError(f"requested_start {requested_start} is after as_of {as_of}")
    floor = as_of - dt.timedelta(days=max_lookback_days)
    return max(requested_start, floor)

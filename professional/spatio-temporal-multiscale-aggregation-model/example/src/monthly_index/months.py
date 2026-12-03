"""Calendar-month arithmetic.

Every job in the pipeline is keyed by a calendar month, so months get a small
value type instead of being passed around as strings or datetimes.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date

_MONTH_RE = re.compile(r"^(\d{4})-(\d{2})$")


@dataclass(frozen=True, order=True)
class Month:
    year: int
    month: int

    def __post_init__(self) -> None:
        if not 1 <= self.month <= 12:
            raise ValueError(f"month must be 1..12, got {self.month}")
        if not 1 <= self.year <= 9999:
            raise ValueError(f"year out of range: {self.year}")

    @classmethod
    def parse(cls, text: str) -> Month:
        match = _MONTH_RE.match(text)
        if match is None:
            raise ValueError(f"expected YYYY-MM, got {text!r}")
        return cls(int(match.group(1)), int(match.group(2)))

    @classmethod
    def of(cls, day: date) -> Month:
        return cls(day.year, day.month)

    @property
    def compact(self) -> str:
        """``YYYYMM``, as used in object keys."""
        return f"{self.year:04d}{self.month:02d}"

    def shift(self, months: int) -> Month:
        index = self.year * 12 + (self.month - 1) + months
        return Month(index // 12, index % 12 + 1)

    def __str__(self) -> str:
        return f"{self.year:04d}-{self.month:02d}"


def month_range(start: Month, end: Month) -> list[Month]:
    """Inclusive, chronological range. Empty when ``end`` precedes ``start``."""
    months: list[Month] = []
    current = start
    while current <= end:
        months.append(current)
        current = current.shift(1)
    return months


def trailing(end: Month, count: int) -> list[Month]:
    """The ``count`` months ending at ``end``, oldest first."""
    if count < 1:
        raise ValueError("count must be >= 1")
    return month_range(end.shift(-(count - 1)), end)


def last_complete_month(today: date) -> Month:
    """The most recent month that has fully ended on ``today``."""
    return Month.of(today).shift(-1)

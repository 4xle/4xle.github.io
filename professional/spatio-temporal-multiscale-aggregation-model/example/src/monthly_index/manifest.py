"""Manifest: the single listing of which months exist, built from the bucket.

Jobs never list the bucket themselves. They ask the manifest, which makes
"is this month published?" one explicit, inspectable answer rather than a
scattered set of existence checks. Anything under the prefix that does not
form a complete, well-named month is reported as an orphan instead of being
silently ignored.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass

from monthly_index.bucket import LocalBucket
from monthly_index.months import Month, month_range
from monthly_index.raster import PREFIX, fingerprint

MANIFEST_KEY = f"{PREFIX}_manifest.json"
_KEY_RE = re.compile(
    r"^index/year=(?P<y>\d{4})/month=(?P<m>\d{2})/index_(?P<stamp>\d{6})\.(?P<ext>npy|json)$"
)


@dataclass(frozen=True)
class MonthEntry:
    month: Month
    data_key: str
    fingerprint: str


@dataclass(frozen=True)
class Manifest:
    entries: tuple[MonthEntry, ...]
    orphans: tuple[str, ...]

    @property
    def months(self) -> tuple[Month, ...]:
        return tuple(e.month for e in self.entries)

    def get(self, month: Month) -> MonthEntry | None:
        for entry in self.entries:
            if entry.month == month:
                return entry
        return None

    def gaps(self, start: Month) -> list[Month]:
        """Months between ``start`` and the latest entry that are not present."""
        if not self.entries:
            return []
        present = set(self.months)
        return [
            m for m in month_range(start, self.entries[-1].month) if m not in present
        ]

    def to_json(self) -> str:
        return json.dumps(
            {
                "months": [
                    {
                        "month": str(e.month),
                        "data_key": e.data_key,
                        "fingerprint": e.fingerprint,
                    }
                    for e in self.entries
                ],
                "orphans": list(self.orphans),
            },
            indent=2,
        )


def build_manifest(bucket: LocalBucket) -> Manifest:
    pairs: dict[Month, dict[str, str]] = {}
    orphans: list[str] = []
    for key in bucket.list(PREFIX):
        if key == MANIFEST_KEY:
            continue
        match = _KEY_RE.match(key)
        if match is None or match["stamp"] != match["y"] + match["m"]:
            orphans.append(key)
            continue
        month = Month(int(match["y"]), int(match["m"]))
        pairs.setdefault(month, {})[match["ext"]] = key

    entries: list[MonthEntry] = []
    for month in sorted(pairs):
        found = pairs[month]
        match sorted(found):
            case ["json", "npy"]:
                stamp = fingerprint(bucket.get(found["npy"]), bucket.get(found["json"]))
                entries.append(
                    MonthEntry(month=month, data_key=found["npy"], fingerprint=stamp)
                )
            case _:
                orphans.extend(found.values())
    return Manifest(entries=tuple(entries), orphans=tuple(sorted(orphans)))


def write_manifest(bucket: LocalBucket, manifest: Manifest) -> None:
    bucket.put(MANIFEST_KEY, manifest.to_json().encode("utf-8"))

"""Per-parcel, per-month results stored as one small object each.

One object per (parcel, month) is deliberately boring: the existence of the
object, together with the source fingerprint inside it, is the backfill's
checkpoint. There is no separate progress file to fall out of step.
"""

from __future__ import annotations

import json
from dataclasses import asdict

from monthly_index.bucket import LocalBucket
from monthly_index.months import Month
from monthly_index.zonal import ZonalStats

STATS_PREFIX = "results/stats/"
LEDGER_KEY = "results/_ledger.json"


def stats_key(parcel_id: str, month: Month) -> str:
    return f"{STATS_PREFIX}parcel={parcel_id}/{month}.json"


class ResultStore:
    def __init__(self, bucket: LocalBucket) -> None:
        self.bucket = bucket

    def write_stats(
        self, parcel_id: str, month: Month, stats: ZonalStats, source: str
    ) -> None:
        body = {"month": str(month), "source_fingerprint": source, **asdict(stats)}
        self.bucket.put(
            stats_key(parcel_id, month),
            json.dumps(body, sort_keys=True).encode("utf-8"),
        )

    def source_of(self, parcel_id: str, month: Month) -> str | None:
        """Fingerprint of the raster a stored result was computed from, if any."""
        key = stats_key(parcel_id, month)
        if not self.bucket.exists(key):
            return None
        return json.loads(self.bucket.get(key))["source_fingerprint"]

    def series(self, parcel_id: str) -> dict[Month, float | None]:
        """Monthly mean index for a parcel; ``None`` where no pixel was valid."""
        out: dict[Month, float | None] = {}
        for key in self.bucket.list(f"{STATS_PREFIX}parcel={parcel_id}/"):
            body = json.loads(self.bucket.get(key))
            out[Month.parse(body["month"])] = body["mean"]
        return dict(sorted(out.items()))

    def write_assessments(self, parcel_id: str, month: Month, payload: dict) -> None:
        key = f"results/assessments/parcel={parcel_id}/{month}.json"
        self.bucket.put(
            key, json.dumps(payload, indent=2, sort_keys=True).encode("utf-8")
        )

    def last_completed(self) -> Month | None:
        if not self.bucket.exists(LEDGER_KEY):
            return None
        return Month.parse(json.loads(self.bucket.get(LEDGER_KEY))["completed_through"])

    def mark_completed(self, month: Month) -> None:
        self.bucket.put(
            LEDGER_KEY, json.dumps({"completed_through": str(month)}).encode("utf-8")
        )

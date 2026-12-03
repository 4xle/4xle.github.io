"""Spill sorted edge runs to Parquet and stream them back in global order.

This is a classic external merge sort, done in vectorised batches rather than
one edge at a time:

1. Each strip's edges are sorted in memory (bounded by strip size) and written
   as one Parquet "run".
2. ``merge_runs`` holds one batch per run. The smallest *last* key across the
   loaded batches is a safe watermark: no unread row in any run can sort below
   it, because every run is sorted and each batch's tail is at or above the
   watermark. Everything at or below the watermark is emitted, sorted, and
   the exhausted batch is refilled.

Working memory is ``runs x batch_rows`` edges, independent of raster size.
"""

from collections.abc import Iterator
from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
from streamseg.edges import EdgeBatch

EDGE_SCHEMA = pa.schema([("weight", pa.float32()), ("edge_id", pa.int64())])
ROW_GROUP_ROWS = 256_000


def write_run(path: Path, edges: EdgeBatch) -> int:
    """Sort ``edges`` and write them as a single Parquet run. Returns bytes on disk."""
    ordered = edges.sorted(presorted_runs=False)
    table = pa.table(
        {"weight": ordered.weight, "edge_id": ordered.edge_id}, schema=EDGE_SCHEMA
    )
    pq.write_table(table, path, row_group_size=ROW_GROUP_ROWS, compression="zstd")
    return path.stat().st_size


class _RunCursor:
    """A sorted run read one record batch at a time."""

    def __init__(self, path: Path, batch_rows: int) -> None:
        self._batches = pq.ParquetFile(path).iter_batches(batch_size=batch_rows)
        self.weight = np.empty(0, np.float32)
        self.edge_id = np.empty(0, np.int64)
        self.exhausted = False
        self.refill()

    def refill(self) -> None:
        """Load the next non-empty batch, or mark the run exhausted."""
        for batch in self._batches:
            if batch.num_rows:
                self.weight = batch.column(0).to_numpy()
                self.edge_id = batch.column(1).to_numpy()
                return
        self.exhausted = True

    def last_key(self) -> tuple[float, int]:
        return float(self.weight[-1]), int(self.edge_id[-1])

    def take_through(self, weight: float, edge_id: int) -> EdgeBatch:
        """Remove and return the prefix whose keys are <= (weight, edge_id)."""
        lo = int(np.searchsorted(self.weight, weight, side="left"))
        hi = int(np.searchsorted(self.weight, weight, side="right"))
        cut = lo + int(np.searchsorted(self.edge_id[lo:hi], edge_id, side="right"))
        taken = EdgeBatch(self.weight[:cut], self.edge_id[:cut])
        self.weight = self.weight[cut:]
        self.edge_id = self.edge_id[cut:]
        if self.weight.size == 0:
            self.refill()
        return taken


def merge_runs(paths: list[Path], batch_rows: int) -> Iterator[EdgeBatch]:
    """Yield the edges of all runs as batches in global (weight, edge_id) order."""
    if batch_rows < 1:
        raise ValueError(f"batch_rows must be positive, got {batch_rows}")
    cursors = [_RunCursor(path, batch_rows) for path in paths]
    cursors = [cursor for cursor in cursors if not cursor.exhausted]
    while cursors:
        watermark = min(cursor.last_key() for cursor in cursors)
        parts = [cursor.take_through(*watermark) for cursor in cursors]
        yield EdgeBatch(
            np.concatenate([part.weight for part in parts]),
            np.concatenate([part.edge_id for part in parts]),
        ).sorted(presorted_runs=True)
        cursors = [cursor for cursor in cursors if not cursor.exhausted]

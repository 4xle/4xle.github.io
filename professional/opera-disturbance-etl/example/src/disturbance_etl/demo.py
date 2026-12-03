"""Run one synthetic month twice over six cells and print what happened."""

from __future__ import annotations

import tempfile
from pathlib import Path

import numpy as np

from disturbance_etl.grid import mean_downsample, mode_downsample
from disturbance_etl.pipeline import run
from disturbance_etl.store import LocalObjectStore, object_key
from disturbance_etl.synthetic import MONTH, catalogue, cells, landcover


def histogram(arr: np.ndarray) -> str:
    codes, counts = np.unique(arr, return_counts=True)
    return " ".join(f"{c}:{n}" for c, n in zip(codes, counts, strict=True))


def main() -> None:
    block = np.array([[6, 6, 0, 0], [6, 0, 6, 0]], dtype=np.uint8)
    print("resampling a 2x4 patch to 1x2")
    print(f"  input {block.tolist()}")
    print(
        f"  mean  {mean_downsample(block, 2).tolist()}   <- codes 4 and 2 never occurred"
    )
    print(f"  mode  {mode_downsample(block, 2).tolist()}")
    print()

    items = catalogue(corrupt_cell="r1c1")
    with tempfile.TemporaryDirectory() as root:
        store = LocalObjectStore(Path(root))
        for attempt in (1, 2):
            print(f"run {attempt}  ({MONTH.start:%Y-%m-%d} .. {MONTH.end:%Y-%m-%d})")
            for r in run(cells(), items, landcover, store, MONTH):
                note = f"  [{'; '.join(r.notes)}]" if r.notes else ""
                print(f"  {r.cell}  {r.outcome.value:<8} granules={r.n_granules}{note}")
            print()

        print("monthly status codes per written cell (code:pixels)")
        for cell in cells():
            key = object_key(MONTH.prefix, cell.label, MONTH.date, "status")
            if store.is_complete(key):
                print(f"  {cell.label}  {histogram(np.load(store.path(key)))}")


if __name__ == "__main__":
    main()

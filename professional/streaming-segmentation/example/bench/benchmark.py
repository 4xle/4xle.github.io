"""Benchmark the example: peak memory and time of in-memory vs streaming, and mode vs median filter.

Run from the example directory:  uv run python bench/benchmark.py [--size 2048]

Each segmentation mode runs in a fresh subprocess so peak RSS is not polluted
by the other. Numba kernels are compiled on a tiny raster first; the reported
figure is peak RSS *above* that warmed-up baseline.
"""

import argparse
import hashlib
import json
import resource
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import numpy as np
from scipy.ndimage import generic_filter, median_filter
from streamseg.modefilter import mode_filter
from streamseg.segment import Params, segment_in_memory, segment_streaming
from streamseg.synthetic import make_raster

PARAMS = Params(scale=40.0, sigma=0.8, min_size=50)


def _peak_rss_mib() -> float:
    # ru_maxrss is bytes on macOS and KiB on Linux.
    scale = 1 if sys.platform == "darwin" else 1024
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * scale / 2**20


def _raster(size: int) -> np.ndarray:
    return make_raster(size, size, regions=60, noise=0.8, quantum=0.25, seed=42)


def run_one(mode: str, size: int, strip_rows: int) -> dict:
    """Child-process body: warm up, then segment once and report."""
    with tempfile.TemporaryDirectory() as warm:
        segment_streaming(
            _raster(32), PARAMS, strip_rows=8, batch_rows=100, workdir=Path(warm)
        )
    segment_in_memory(_raster(32), PARAMS)
    image = _raster(size)
    baseline = _peak_rss_mib()

    start = time.perf_counter()
    if mode == "in-memory":
        labels = segment_in_memory(image, PARAMS)
        extra: dict = {}
    else:
        with tempfile.TemporaryDirectory() as work:
            labels, stats = segment_streaming(
                image,
                PARAMS,
                strip_rows=strip_rows,
                batch_rows=500_000,
                workdir=Path(work),
            )
        extra = {
            "strips": stats.strips,
            "spilled_mib": round(stats.spilled_bytes / 2**20, 1),
        }
    elapsed = time.perf_counter() - start
    return {
        "mode": mode,
        "seconds": round(elapsed, 2),
        "peak_rss_above_baseline_mib": round(_peak_rss_mib() - baseline, 1),
        "segments": int(labels.max()) + 1,
        "sha256": hashlib.sha256(labels.tobytes()).hexdigest()[:16],
        **extra,
    }


def bench_filters(size: int) -> dict:
    labels = segment_in_memory(_raster(size), PARAMS)
    mode_filter(labels[:64, :64], 2)  # compile
    timings = {}
    for name, fn in {
        "mode_filter_numba": lambda: mode_filter(labels, 2),
        "scipy_median_filter": lambda: median_filter(labels, size=5, mode="nearest"),
    }.items():
        best = min(_timed(fn) for _ in range(3))
        timings[name] = round(best, 3)
    crop = labels[:256, :256]
    timings["scipy_generic_filter_mode_256px_crop"] = round(
        _timed(
            lambda: generic_filter(
                crop, lambda w: np.bincount(w.astype(np.int64)).argmax(), size=5
            )
        ),
        3,
    )
    timings["mode_filter_numba_256px_crop"] = round(
        min(_timed(lambda: mode_filter(crop, 2)) for _ in range(3)), 4
    )
    return timings


def _timed(fn) -> float:
    start = time.perf_counter()
    fn()
    return time.perf_counter() - start


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--size", type=int, default=2048)
    parser.add_argument("--strip-rows", type=int, default=256)
    parser.add_argument("--child", choices=["in-memory", "streaming"])
    args = parser.parse_args()

    if args.child:
        print(json.dumps(run_one(args.child, args.size, args.strip_rows)))
        return

    print(
        f"raster {args.size}x{args.size} ({args.size**2 / 1e6:.1f} Mpx), strip_rows={args.strip_rows}"
    )
    results = []
    for mode in ("in-memory", "streaming"):
        out = subprocess.run(
            [
                sys.executable,
                __file__,
                "--child",
                mode,
                "--size",
                str(args.size),
                "--strip-rows",
                str(args.strip_rows),
            ],
            check=True,
            capture_output=True,
            text=True,
        )
        results.append(json.loads(out.stdout.strip().splitlines()[-1]))
        print(json.dumps(results[-1]))
    if results[0]["sha256"] != results[1]["sha256"]:
        raise SystemExit("streaming and in-memory results differ")
    print("identical labels: yes")
    print(json.dumps(bench_filters(args.size)))


if __name__ == "__main__":
    main()

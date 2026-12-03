"""Generate the real data the animations replay, and inject it into the HTML.

Run from this directory:
    uv run --project ../example python gen_data.py

Every number the animations show (heights, edge weights, merge decisions,
labels) comes from the example package, so the pictures cannot drift from
the code. The replay below re-runs the merge with logging and is checked
against ``segment_streaming`` before anything is written.
"""

import json
import re
import tempfile
from pathlib import Path

import numpy as np
from streamseg.edges import DIRECTIONS, strip_edges
from streamseg.modefilter import mode_filter
from streamseg.segment import Params, segment_in_memory, segment_streaming
from streamseg.spill import merge_runs, write_run
from streamseg.synthetic import make_raster

HERE = Path(__file__).resolve().parent
ANIMATIONS = HERE.parents[2] / "assets" / "animations" / "streaming-segmentation"


def _endpoints(edge_id: int, width: int) -> tuple[int, int]:
    src, direction = divmod(edge_id, 4)
    dy, dx = DIRECTIONS[direction]
    return src, src + dy * width + dx


def replay(
    weights: np.ndarray,
    ids: np.ndarray,
    height: int,
    width: int,
    params: Params,
    keep=None,
) -> dict:
    """Felzenszwalb with a decision log. ``keep`` optionally filters edges (for the tiling failure)."""
    n = height * width
    parent, size, internal = list(range(n)), [1] * n, [0.0] * n

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    log, merges = [], []
    for w, e in zip(weights.tolist(), ids.tolist(), strict=True):
        u, v = _endpoints(e, width)
        if keep is not None and not keep(u, v):
            continue
        a, b = find(u), find(v)
        if a == b:
            log.append([e, w, u, v, -1, -1, 0])
            continue
        ta, tb = (
            internal[a] + params.scale / size[a],
            internal[b] + params.scale / size[b],
        )
        ok = w <= ta and w <= tb
        log.append([e, w, u, v, round(ta, 3), round(tb, 3), 1 if ok else 0])
        if ok:
            if size[a] < size[b]:
                a, b = b, a
            parent[b], size[a], internal[a] = a, size[a] + size[b], w
            merges.append([u, v])
    small = []
    for e in ids.tolist():
        u, v = _endpoints(e, width)
        if keep is not None and not keep(u, v):
            continue
        a, b = find(u), find(v)
        if a != b and (size[a] < params.min_size or size[b] < params.min_size):
            if size[a] < size[b]:
                a, b = b, a
            parent[b], size[a] = a, size[a] + size[b]
            small.append([u, v])
    roots: dict[int, int] = {}
    labels = [roots.setdefault(find(i), len(roots)) for i in range(n)]
    return {"log": log, "merges": merges, "small": small, "labels": labels}


def overview_data() -> dict:
    height, width = 18, 32
    image = make_raster(height, width, regions=7, noise=0.9, quantum=0.5, seed=4)
    params = Params(scale=9.0, sigma=0.6, min_size=8)
    edges = strip_edges(image, 0, height, params.sigma).sorted(presorted_runs=False)
    run = replay(edges.weight, edges.edge_id, height, width, params)
    with tempfile.TemporaryDirectory() as work:
        labels, _ = segment_streaming(
            image, params, strip_rows=6, batch_rows=64, workdir=Path(work)
        )
    assert run["labels"] == labels.ravel().tolist(), "replay diverged from the package"
    smoothed = mode_filter(labels, 1)
    return {
        "h": height,
        "w": width,
        "values": np.round(image, 1).ravel().tolist(),
        "merges": run["merges"] + run["small"],
        "labels": run["labels"],
        "smoothed": smoothed.ravel().tolist(),
    }


def internals_data() -> dict:
    height, width, strip_rows = 6, 8, 2
    # Two fields split by a diagonal that crosses both seams, plus mild noise.
    rng = np.random.default_rng(11)
    rows, cols = np.mgrid[0:height, 0:width]
    image = np.where(cols < 2 + rows * 0.8, 10.0, 30.0) + rng.integers(
        0, 3, (height, width)
    )
    image = image.astype(np.float32)
    params = Params(scale=20.0, sigma=0.0, min_size=4)
    with tempfile.TemporaryDirectory() as work:
        workdir = Path(work)
        runs = []
        for index, start in enumerate(range(0, height, strip_rows)):
            edges = strip_edges(image, start, start + strip_rows, 0.0).sorted(
                presorted_runs=False
            )
            write_run(workdir / f"run-{index}.parquet", edges)
            runs.append(
                [
                    [float(w), int(e)]
                    for w, e in zip(edges.weight, edges.edge_id, strict=True)
                ]
            )
        merged = list(merge_runs(sorted(workdir.glob("run-*.parquet")), 6))
        stream_w = np.concatenate([b.weight for b in merged])
        stream_e = np.concatenate([b.edge_id for b in merged])
    run = replay(stream_w, stream_e, height, width, params)
    assert run["labels"] == segment_in_memory(image, params).ravel().tolist()

    def same_strip(u: int, v: int) -> bool:
        return u // width // strip_rows == v // width // strip_rows

    tiled = replay(stream_w, stream_e, height, width, params, keep=same_strip)
    return {
        "h": height,
        "w": width,
        "strip": strip_rows,
        "k": params.scale,
        "min_size": params.min_size,
        "values": image.astype(int).ravel().tolist(),
        "runs": runs,
        "batches": [len(b) for b in merged],
        "log": run["log"],
        "labels": run["labels"],
        "tiled": tiled["labels"],
    }


def inject(path: Path, data: dict) -> None:
    html = path.read_text(encoding="utf-8")
    payload = "/*DATA*/" + json.dumps(data, separators=(",", ":")) + "/*END*/"
    updated, count = re.subn(
        r"/\*DATA\*/.*?/\*END\*/", lambda _: payload, html, flags=re.S
    )
    if count != 1:
        raise SystemExit(
            f"{path} needs exactly one /*DATA*/.../*END*/ marker, found {count}"
        )
    path.write_text(updated, encoding="utf-8")


if __name__ == "__main__":
    over, inner = overview_data(), internals_data()
    print("overview segments:", max(over["labels"]) + 1, "merges:", len(over["merges"]))
    print(
        "internals segments:",
        max(inner["labels"]) + 1,
        "tiled:",
        max(inner["tiled"]) + 1,
        "edges:",
        len(inner["log"]),
        "batches:",
        inner["batches"],
    )
    print("values:", np.array(inner["values"]).reshape(inner["h"], inner["w"]))
    print("labels:", np.array(inner["labels"]).reshape(inner["h"], inner["w"]))
    print("tiled:", np.array(inner["tiled"]).reshape(inner["h"], inner["w"]))
    print("overview labels:\n", np.array(over["labels"]).reshape(over["h"], over["w"]))
    for name, data in (("overview.html", over), ("internals.html", inner)):
        target = ANIMATIONS / name
        if target.exists():
            inject(target, data)
            print("injected", target.name)

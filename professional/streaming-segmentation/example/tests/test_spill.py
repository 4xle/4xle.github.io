from pathlib import Path

import numpy as np
import pytest
from streamseg.edges import EdgeBatch
from streamseg.spill import merge_runs, write_run


def _tied_runs(tmp_path: Path, runs: int, rows: int) -> tuple[list[Path], EdgeBatch]:
    """Runs whose weights come from a tiny alphabet, so almost every key ties on weight."""
    rng = np.random.default_rng(7)
    ids = rng.permutation(runs * rows).astype(np.int64)
    paths, batches = [], []
    for index in range(runs):
        batch = EdgeBatch(
            rng.choice(np.array([0.0, 0.5, 1.0, 2.5], np.float32), rows),
            ids[index * rows : (index + 1) * rows],
        )
        path = tmp_path / f"run-{index}.parquet"
        write_run(path, batch)
        paths.append(path)
        batches.append(batch)
    everything = EdgeBatch(
        np.concatenate([b.weight for b in batches]),
        np.concatenate([b.edge_id for b in batches]),
    )
    return paths, everything.sorted(presorted_runs=False)


@pytest.mark.parametrize("batch_rows", [1, 3, 64, 10_000])
def test_merge_yields_one_global_order_whatever_the_batch_size(
    tmp_path: Path, batch_rows: int
) -> None:
    paths, expected = _tied_runs(tmp_path, runs=6, rows=500)
    batches = list(merge_runs(paths, batch_rows))

    weight = np.concatenate([b.weight for b in batches])
    edge_id = np.concatenate([b.edge_id for b in batches])
    np.testing.assert_array_equal(weight, expected.weight)
    np.testing.assert_array_equal(edge_id, expected.edge_id)


def test_merge_of_no_runs_is_empty() -> None:
    assert list(merge_runs([], 10)) == []


def test_merge_skips_empty_runs(tmp_path: Path) -> None:
    empty = tmp_path / "empty.parquet"
    write_run(empty, EdgeBatch(np.empty(0, np.float32), np.empty(0, np.int64)))
    full = tmp_path / "full.parquet"
    write_run(
        full, EdgeBatch(np.array([2.0, 1.0], np.float32), np.array([5, 9], np.int64))
    )
    (batch,) = merge_runs([empty, full], 10)
    np.testing.assert_array_equal(batch.edge_id, [9, 5])


def test_rejects_non_positive_batch_size(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="batch_rows"):
        list(merge_runs([], 0))

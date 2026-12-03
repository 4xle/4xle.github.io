"""A local-directory stand-in for an object store, with success markers.

Keys are deterministic: ``{prefix}/{cell}/{date}/{name}__{cell}__{date}.npy``,
so any reader can compute where a cell's month lives without a lookup.

An object counts as complete only once its marker exists. The marker is
written after the object, so a crash between the two leaves an object
without a marker, which the next run treats as missing and redoes.
"""

from __future__ import annotations

import os
import shutil
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path
from types import TracebackType


def object_key(prefix: str, cell: str, date: str, name: str) -> str:
    return f"{prefix}/{cell}/{date}/{name}__{cell}__{date}.npy"


def marker_key(key: str) -> str:
    head, _, filename = key.rpartition("/")
    stem = filename.rsplit(".", 1)[0]
    return f"{head}/success_{stem}.txt"


class LocalObjectStore:
    def __init__(self, root: Path) -> None:
        self.root = Path(root)

    def path(self, key: str) -> Path:
        return self.root / key

    def put_file(self, src: Path, key: str) -> None:
        dest = self.path(key)
        dest.parent.mkdir(parents=True, exist_ok=True)
        partial = dest.with_name(dest.name + ".partial")
        shutil.copyfile(src, partial)
        os.replace(partial, dest)
        self.path(marker_key(key)).write_text(str(dest.stat().st_size))

    def is_complete(self, key: str) -> bool:
        return self.path(key).exists() and self.path(marker_key(key)).exists()


class UploadError(Exception):
    pass


class Uploader:
    """Background uploads that must all finish before the scratch directory goes.

    Use it *inside* the temporary-directory context so ``__exit__`` joins
    every upload while the source files still exist.
    """

    def __init__(self, store: LocalObjectStore, workers: int = 2) -> None:
        self.store = store
        self._pool = ThreadPoolExecutor(max_workers=workers)
        self._pending: dict[str, Future[None]] = {}

    def submit(self, src: Path, key: str) -> None:
        self._pending[key] = self._pool.submit(self.store.put_file, src, key)

    def __enter__(self) -> Uploader:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self._pool.shutdown(wait=True)
        failures = {k: f.exception() for k, f in self._pending.items() if f.exception()}
        if failures and exc is None:
            raise UploadError(f"{len(failures)} upload(s) failed: {failures}")

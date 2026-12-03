"""Shared rig: a pipeline wired to temporary databases and replaceable stubs."""

import sqlite3
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path

import pytest

from docgraph.anchor import AnchorFallback, StubFallback
from docgraph.corpus import CorpusPlan, write_corpus
from docgraph.embed import Embedder, HashingEmbedder
from docgraph.extract import Extractor, StubExtractor
from docgraph.ingest import IngestService
from docgraph.pipeline import LocalIngestClient, Pipeline, RunConfig, RunReport
from docgraph.state import WorkStore

KEY = b"test-key"


class SimulatedCrash(Exception):
    pass


@dataclass
class Rig:
    work: WorkStore
    service: IngestService
    pipeline: Pipeline
    target: Path

    def run(self, **kwargs: object) -> RunReport:
        return self.pipeline.run(RunConfig(**kwargs))  # type: ignore[arg-type]

    def dump(self) -> dict[str, list]:
        with closing(sqlite3.connect(self.target)) as conn:
            return {
                "fact": conn.execute("SELECT * FROM fact ORDER BY 1, 2, 3, 4").fetchall(),
                "vocabulary": conn.execute("SELECT * FROM vocabulary ORDER BY 1").fetchall(),
                "quarantine": conn.execute("SELECT * FROM quarantine ORDER BY 1, 2").fetchall(),
            }


def build_rig(tmp_path: Path, corpus: Path, *, extractor: Extractor | None = None,
              embedder: Embedder | None = None, fallback: AnchorFallback | None = None) -> Rig:
    work = WorkStore(tmp_path / "work.db")
    target = tmp_path / "graph.db"
    service = IngestService(target, KEY)
    pipeline = Pipeline(work, corpus, embedder or HashingEmbedder(), extractor or StubExtractor(),
                        fallback or StubFallback(), LocalIngestClient(service, KEY))
    return Rig(work, service, pipeline, target)


@pytest.fixture(scope="session")
def corpus_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    out = tmp_path_factory.mktemp("corpus")
    write_corpus(CorpusPlan(), out)
    return out


@pytest.fixture
def rig(tmp_path: Path, corpus_dir: Path) -> Rig:
    return build_rig(tmp_path, corpus_dir)

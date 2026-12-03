from pathlib import Path

import numpy as np

from docgraph.anchor import AnchorFallback
from docgraph.corpus import CorpusPlan, generate
from docgraph.embed import HashingEmbedder
from docgraph.extract import Extractor, StubExtractor
from docgraph.models import RawFact
from docgraph.pipeline import parse_range
from docgraph.state import PHASES

from conftest import Rig, SimulatedCrash, build_rig


class CrashingExtractor(StubExtractor):
    def __init__(self, crash_on_call: int) -> None:
        super().__init__()
        self._crash_on = crash_on_call

    def extract(self, text: str) -> list[RawFact]:
        if self.calls + 1 == self._crash_on:
            raise SimulatedCrash
        return super().extract(text)


class PhantomExtractor(Extractor):
    def extract(self, text: str) -> list[RawFact]:
        return [RawFact("Alder Works", "owns", "Elm Ltd", "a quote that is nowhere in the text")]


class SpyFallback(AnchorFallback):
    def __init__(self) -> None:
        self.calls = 0

    def locate(self, text: str, quote: str) -> tuple[int, int] | None:
        self.calls += 1
        return None


class FlakyEmbedder(HashingEmbedder):
    def __init__(self, fail_on_call: int) -> None:
        super().__init__()
        self._n, self._fail = 0, fail_on_call

    def embed(self, texts: list[str]) -> np.ndarray:
        self._n += 1
        if self._n == self._fail:
            raise SimulatedCrash
        return super().embed(texts)


def test_full_run(rig: Rig) -> None:
    report = rig.run()
    assert report.blocked is None
    assert report.processed["ingest"] == 200 and report.processed["extract"] == 184
    assert report.duplicates == 16  # 12 exact copies + 4 copies with NUL bytes inserted
    assert report.extractor_calls == report.clusters < rig.work.section_count()
    assert report.quarantined == 6
    assert report.vocab_added == ["sponsors"]


def test_nul_variants_dedup_against_their_originals(rig: Rig) -> None:
    rig.run(phases=PHASES[:2])
    duplicates = [d for d in rig.work.doc_ids() if rig.work.doc_row(d)[3] is not None]
    nul_docs = [d for d in rig.work.doc_ids() if rig.work.doc_row(d)[1] > 0]
    assert len(nul_docs) == 4 and set(nul_docs) <= set(duplicates)
    assert all("\x00" not in rig.work.doc_row(d)[2] for d in rig.work.doc_ids())
    assert rig.work.verify_hashes() == []


def test_no_pii_reaches_the_target(rig: Rig) -> None:
    rig.run()
    dump = repr(rig.dump())
    assert "@" not in dump and "555-" not in dump
    assert "contact" not in rig.service.vocabulary()


def test_each_model_loads_once_per_phase(rig: Rig) -> None:
    assert rig.run().model_loads == ["embedder", "extractor"]


def test_idempotent_rerun(rig: Rig) -> None:
    rig.run()
    before = rig.dump()
    again = rig.run()
    assert again.extractor_calls == 0 and again.model_loads == [] and again.loaded == 0
    assert all(n == 0 for p, n in again.processed.items() if p != "ingest")
    assert rig.dump() == before


def test_resume_after_crash_matches_a_clean_run(tmp_path: Path, corpus_dir: Path) -> None:
    clean = build_rig(tmp_path / "clean", corpus_dir) if (tmp_path / "clean").mkdir() is None else None
    clean.run()
    (tmp_path / "crashy").mkdir()
    crashy = build_rig(tmp_path / "crashy", corpus_dir, extractor=CrashingExtractor(300))
    try:
        crashy.run()
        raise AssertionError("expected a simulated crash")
    except SimulatedCrash:
        pass
    done = crashy.work.done_count("extract")
    assert 0 < done < 184 and crashy.work.done_count("load") == 0
    resumed = build_rig(tmp_path / "crashy", corpus_dir)
    report = resumed.run()
    assert report.processed["extract"] == 184 - done
    assert report.extractor_calls == clean.pipeline._report.clusters - 299
    assert resumed.dump() == clean.dump()


def test_cluster_barrier_is_atomic(tmp_path: Path, corpus_dir: Path) -> None:
    flaky = build_rig(tmp_path, corpus_dir, embedder=FlakyEmbedder(fail_on_call=20))
    try:
        flaky.run(phases=PHASES[:3])
        raise AssertionError("expected a simulated crash")
    except SimulatedCrash:
        pass
    assert flaky.work.cluster_count() == 0 and flaky.work.done_count("cluster") == 0
    assert build_rig(tmp_path, corpus_dir).run(phases=PHASES[:3]).clusters > 0


def test_force_reruns_only_the_range_and_support_counts_do_not_inflate(rig: Rig) -> None:
    rig.run()
    before = rig.dump()
    report = rig.run(phases=parse_range("anchor:load").phases, force=True)
    assert report.processed["anchor"] == 184 and report.processed["load"] == 184
    assert "extract" not in report.processed and report.extractor_calls == 0
    assert rig.dump() == before


def test_phase_range_parsing() -> None:
    assert parse_range("all").phases == PHASES
    assert parse_range("extract").phases == ("extract",)
    assert parse_range("extract:load").phases == PHASES[3:]
    assert parse_range(":dedup").phases == PHASES[:2]
    assert parse_range("anchor:").phases == PHASES[4:]
    assert parse_range("load:ingest").error is not None
    assert "unknown phase" in (parse_range("nope").error or "")


def test_range_blocked_when_a_prerequisite_phase_is_missing(rig: Rig) -> None:
    rig.run(phases=PHASES[:2])
    report = rig.run(phases=("extract",))
    assert report.blocked is not None and "cluster" in report.blocked


def test_new_document_reruns_the_barrier_but_not_old_extractions(tmp_path: Path) -> None:
    corpus = tmp_path / "c"
    docs = generate(CorpusPlan(docs=40, exact_duplicates=2, nul_variants=1, pii_docs=1))
    corpus.mkdir()
    for name, text in list(docs.items())[:-1]:
        (corpus / f"{name}.txt").write_bytes(text.encode())
    rig = build_rig(tmp_path, corpus)
    rig.run()
    (corpus / "doc999.txt").write_bytes(b"Alder Works owns Elm Ltd.\n\nThe board approved the budget.")
    report = rig.run()
    assert report.processed["ingest"] == 1 and report.processed["cluster"] == 1
    assert report.extractor_calls <= 2


def test_unanchored_facts_are_not_loaded_and_fallback_is_off_by_default(tmp_path: Path,
                                                                        corpus_dir: Path) -> None:
    spy = SpyFallback()
    rig = build_rig(tmp_path, corpus_dir, extractor=PhantomExtractor(), fallback=spy)
    report = rig.run()
    assert spy.calls == 0
    assert report.anchor_methods == {"unanchored": report.unanchored_skipped}
    assert report.loaded == 0 and rig.dump()["fact"] == []


def test_fallback_is_called_only_when_enabled(tmp_path: Path, corpus_dir: Path) -> None:
    spy = SpyFallback()
    rig = build_rig(tmp_path, corpus_dir, extractor=PhantomExtractor(), fallback=spy)
    report = rig.run(llm_anchor=True)
    assert spy.calls == report.unanchored_skipped > 0
    assert report.model_loads.count("anchor-llm") == 1

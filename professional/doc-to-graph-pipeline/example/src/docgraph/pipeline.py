"""The phase runner: per-document markers, resume, --force, phase ranges, model swaps.

Phases run phase-major (every document through phase N before phase N+1), so each
model is loaded once per phase rather than once per document. ``cluster`` is a
barrier: it needs the whole corpus, so it runs once, atomically, or not at all.
"""

import json
import time
from abc import ABC, abstractmethod
from collections.abc import Callable
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path

from docgraph.anchor import AnchorFallback, anchor_quote
from docgraph.cluster import StreamingClusterer
from docgraph.embed import Embedder, Model
from docgraph.extract import Extractor
from docgraph.ingest import IngestResponse, IngestService, sign
from docgraph.models import RawFact, Span, StagedFact
from docgraph.state import PHASES, WorkStore
from docgraph.text import content_hash, normalise_for_match, split_sections, strip_nul


@dataclass(frozen=True)
class RangeParse:
    phases: tuple[str, ...]
    error: str | None = None


def parse_range(spec: str) -> RangeParse:
    """``all``, ``extract``, ``extract:load``, ``:anchor`` or ``anchor:`` (inclusive)."""
    if spec in ("", "all"):
        return RangeParse(PHASES)
    first, sep, last = spec.partition(":")
    lo, hi = first or PHASES[0], last or PHASES[-1]
    if not sep:
        hi = lo
    for name in (lo, hi):
        if name not in PHASES:
            return RangeParse((), f"unknown phase {name!r}; choose from {', '.join(PHASES)}")
    a, b = PHASES.index(lo), PHASES.index(hi)
    if a > b:
        return RangeParse((), f"phase range {spec!r} runs backwards")
    return RangeParse(PHASES[a:b + 1])


class IngestClient(ABC):
    @abstractmethod
    def send(self, doc_id: str, content_hash_: str, facts: list[dict]) -> IngestResponse: ...


class LocalIngestClient(IngestClient):
    """Signs a request exactly as an HTTP client would, then calls the service in-process."""

    def __init__(self, service: IngestService, key: bytes,
                 clock: Callable[[], float] = time.time) -> None:
        self._service, self._key, self._clock = service, key, clock

    def send(self, doc_id: str, content_hash_: str, facts: list[dict]) -> IngestResponse:
        body = json.dumps({"doc_id": doc_id, "content_hash": content_hash_, "facts": facts},
                          sort_keys=True).encode("utf-8")
        stamp = int(self._clock())
        headers = {"x-timestamp": str(stamp), "x-signature": sign(self._key, stamp, body)}
        return self._service.handle(body, headers)


@dataclass(frozen=True)
class RunConfig:
    phases: tuple[str, ...] = PHASES
    force: bool = False
    llm_anchor: bool = False


@dataclass
class RunReport:
    processed: dict[str, int] = field(default_factory=dict)
    model_loads: list[str] = field(default_factory=list)
    extractor_calls: int = 0
    duplicates: int = 0
    clusters: int = 0
    anchor_methods: dict[str, int] = field(default_factory=dict)
    loaded: int = 0
    quarantined: int = 0
    rejected: int = 0
    unanchored_skipped: int = 0
    vocab_added: list[str] = field(default_factory=list)
    blocked: str | None = None


class Pipeline:
    def __init__(self, work: WorkStore, corpus: Path, embedder: Embedder, extractor: Extractor,
                 fallback: AnchorFallback, client: IngestClient, *, threshold: float = 0.9,
                 chunk_size: int = 64) -> None:
        self._work, self._corpus = work, corpus
        self._embedder, self._extractor, self._fallback = embedder, extractor, fallback
        self._client = client
        self._clusterer = StreamingClusterer(embedder, threshold, chunk_size)
        self._report = RunReport()
        self._config = RunConfig()

    def run(self, config: RunConfig) -> RunReport:
        self._config, self._report = config, RunReport()
        if config.force:
            self._work.clear_markers(config.phases)
        for phase in config.phases:
            problem = self._prerequisite(phase)
            if problem is not None:
                self._report.blocked = problem
                break
            self._run_phase(phase)
        return self._report

    # -- dispatch --------------------------------------------------------------------
    def _run_phase(self, phase: str) -> None:
        match phase:
            case "ingest":
                self._ingest()
            case "dedup":
                self._dedup()
            case "cluster":
                self._cluster()
            case "extract":
                self._each_doc("extract", self._extractor, self._extract_doc)
            case "anchor":
                fallback = self._fallback if self._config.llm_anchor else None
                self._each_doc("anchor", fallback, self._anchor_doc)
            case _:
                self._each_doc("load", None, self._load_doc)

    def _prerequisite(self, phase: str) -> str | None:
        at = PHASES.index(phase)
        if at == 0:
            return None
        before = PHASES[at - 1]
        if before == "ingest" and not self._work.doc_ids():
            return "no documents ingested"
        missing = self._work.pending(before)
        if missing:
            return f"{phase} blocked: {len(missing)} document(s) have not completed {before}"
        return None

    @contextmanager
    def _loaded(self, model: Model | None):
        if model is None:
            yield
            return
        model.load()
        self._report.model_loads.append(model.name)
        try:
            yield
        finally:
            model.unload()

    def _each_doc(self, phase: str, model: Model | None, step: Callable[[str], None]) -> None:
        todo = self._work.pending(phase)
        self._report.processed[phase] = len(todo)
        if not todo:
            return
        with self._loaded(model):
            for doc_id in todo:
                step(doc_id)
                self._work.mark(doc_id, phase)

    # -- phases ----------------------------------------------------------------------
    def _ingest(self) -> None:
        done = set(self._work.doc_ids()) - set(self._work.pending("ingest"))
        todo = [f for f in sorted(self._corpus.glob("*.txt")) if f.stem not in done]
        self._report.processed["ingest"] = len(todo)
        for path in todo:
            raw = path.read_bytes().decode("utf-8", errors="replace")
            text = strip_nul(raw)  # first, before the hash and before anything is stored
            self._work.put_doc(path.stem, str(path), content_hash(text), raw.count("\x00"),
                               text, split_sections(text))

    def _dedup(self) -> None:
        todo = self._work.pending("dedup")
        self._report.processed["dedup"] = len(todo)
        if todo:
            self._report.duplicates = self._work.resolve_duplicates()

    def _cluster(self) -> None:
        todo = self._work.pending("cluster")
        self._report.processed["cluster"] = len(todo)
        if not todo:
            return
        with self._loaded(self._embedder):
            self._cluster_barrier()

    def _cluster_barrier(self) -> None:
        work = self._work
        with work.transaction() as conn:
            conn.execute("DELETE FROM cluster")

            def sink(section_id: str, cluster_id: int) -> None:
                conn.execute("INSERT INTO cluster VALUES (?, ?, NULL, NULL)",
                             (section_id, cluster_id))

            model = self._clusterer.fit(
                lambda: ((s, normalise_for_match(t)) for s, t in work.iter_canonical_sections()),
                sink)
            for cluster_id, rep in model.representatives.items():
                key = content_hash(normalise_for_match(work.section_text(rep)))
                conn.execute("UPDATE cluster SET rep_section = ?, rep_key = ? WHERE cluster_id = ?",
                             (rep, key, cluster_id))
            # Cluster ids changed, so everything downstream of the barrier is stale.
            conn.execute("DELETE FROM phase_done WHERE phase IN ('extract', 'anchor', 'load')")
            conn.execute("INSERT OR REPLACE INTO phase_done SELECT doc_id, 'cluster' FROM doc"
                         " WHERE duplicate_of IS NULL")
        self._report.clusters = len(model.sizes)

    def _extract_doc(self, doc_id: str) -> None:
        for section_id, _ in self._work.sections_of(doc_id):
            rep_section, rep_key = self._work.cluster_of(section_id)
            if self._work.has_extraction(rep_key):
                continue
            facts = self._extractor.extract(self._work.section_text(rep_section))
            self._report.extractor_calls += 1
            self._work.put_extraction(rep_key, facts)

    def _anchor_doc(self, doc_id: str) -> None:
        staged: list[StagedFact] = []
        for section_id, text in self._work.sections_of(doc_id):
            _, rep_key = self._work.cluster_of(section_id)
            for fact in self._work.extraction(rep_key):
                span = self._locate(text, fact)
                method = span.method if span else "unanchored"
                counts = self._report.anchor_methods
                counts[method] = counts.get(method, 0) + 1
                staged.append(StagedFact(section_id, fact, span))
        self._work.replace_staged(doc_id, staged)

    def _locate(self, text: str, fact: RawFact) -> Span | None:
        span = anchor_quote(text, fact.quote)
        if span is not None or not self._config.llm_anchor:
            return span
        hit = self._fallback.locate(text, fact.quote)
        return Span(hit[0], hit[1], "fallback") if hit else None

    def _load_doc(self, doc_id: str) -> None:
        by_key: dict[tuple[str, str, str], dict] = {}
        for s in self._work.staged(doc_id):
            f = s.fact
            if s.span is None:  # the quote is not in this section: not evidence for it
                self._report.unanchored_skipped += 1
                continue
            row = by_key.setdefault((f.subject, f.predicate, f.obj), {
                "subject": f.subject, "predicate": f.predicate, "obj": f.obj,
                "quote": f.quote, "start": None, "end": None, "sections": set()})
            row["sections"].add(s.section_id)
            if row["start"] is None:
                row["start"], row["end"] = s.span.start, s.span.end
        facts = [{**{k: v for k, v in r.items() if k != "sections"},
                  "support_count": len(r["sections"])} for r in by_key.values()]
        response = self._client.send(doc_id, self._work.doc_row(doc_id)[0], facts)
        if response.status != 200:
            raise RuntimeError(f"ingest refused {doc_id}: {response.status} {response.detail}")
        self._report.loaded += response.loaded
        self._report.quarantined += response.quarantined
        self._report.rejected += response.rejected
        self._report.vocab_added.extend(response.vocab_added)

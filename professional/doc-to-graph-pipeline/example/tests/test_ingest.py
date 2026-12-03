import json
import threading
from pathlib import Path

import pytest

from docgraph.ingest import IngestResponse, IngestService, merge_support, sign

KEY = b"k"
NOW = 1_700_000_000


def fact(s="Alder Works", p="supplies", o="Birch Ltd", q="Alder Works supplies Birch Ltd", n=1):
    return {"subject": s, "predicate": p, "obj": o, "quote": q, "start": 0, "end": 5,
            "support_count": n}


def post(service: IngestService, facts: list[dict], doc_id: str = "d1", *, key: bytes = KEY,
         stamp: int = NOW) -> IngestResponse:
    body = json.dumps({"doc_id": doc_id, "content_hash": "h", "facts": facts}).encode()
    headers = {"x-timestamp": str(stamp), "x-signature": sign(key, stamp, body)}
    return service.handle(body, headers)


@pytest.fixture
def service(tmp_path: Path) -> IngestService:
    return IngestService(tmp_path / "g.db", KEY, clock=lambda: NOW)


def test_valid_request_loads(service: IngestService) -> None:
    assert post(service, [fact()]).loaded == 1
    assert service.facts("d1") == [("Alder Works", "supplies", "Birch Ltd", 1)]


@pytest.mark.parametrize("key,stamp,detail", [
    (b"other", NOW, "bad signature"), (KEY, NOW - 10_000, "stale timestamp")])
def test_unauthenticated_requests_are_refused(service, key, stamp, detail) -> None:
    response = post(service, [fact()], key=key, stamp=stamp)
    assert (response.status, response.detail) == (401, detail)
    assert service.facts("d1") == []


def test_missing_timestamp_is_refused(service: IngestService) -> None:
    assert service.handle(b"{}", {}).status == 401


def test_pii_is_quarantined_and_never_stored(service: IngestService) -> None:
    pii = fact(p="contact", o="person1.test@example.invalid", q="x contact: person1.test@example.invalid")
    response = post(service, [pii, fact()])
    assert (response.loaded, response.quarantined) == (1, 1)
    rows = service.quarantined("d1")
    assert rows[0][1] == "pii:email"
    assert "example.invalid" not in json.dumps(rows)


def test_pii_filter_runs_before_the_vocabulary_check(service: IngestService) -> None:
    pii = fact(p="contact", o="x", q="call 555-0142 now")
    response = post(service, [pii])
    assert response.quarantined == 1 and response.vocab_added == ()
    assert "contact" not in service.vocabulary()


def test_open_vocabulary_adds_clean_terms(service: IngestService) -> None:
    response = post(service, [fact(p="Sponsors")])
    assert response.vocab_added == ("sponsors",)
    assert service.vocabulary()["sponsors"] == "open"


def test_bad_shaped_terms_are_rejected(service: IngestService) -> None:
    response = post(service, [fact(p="drop table!!")])
    assert (response.loaded, response.rejected) == (0, 1)


def test_closed_vocabulary_rejects_new_terms(tmp_path: Path) -> None:
    closed = IngestService(tmp_path / "c.db", KEY, open_vocabulary=False, clock=lambda: NOW)
    assert post(closed, [fact(p="sponsors")]).rejected == 1


def test_normalisation(service: IngestService) -> None:
    post(service, [fact(s="  Alder  Works ", p=" SUPPLIES ", o="Ｂirch   Ltd")])
    assert service.facts("d1") == [("Alder Works", "supplies", "Birch Ltd", 1)]


def test_nul_bytes_are_refused_loudly(service: IngestService) -> None:
    assert post(service, [fact(o="Bir\x00ch")]).status == 400


def test_concurrent_open_vocabulary_additions(service: IngestService) -> None:
    results: list[IngestResponse] = []

    def worker(n: int) -> None:
        results.append(post(service, [fact(p="sponsors")], doc_id=f"d{n}"))

    threads = [threading.Thread(target=worker, args=(n,)) for n in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert [r.status for r in results] == [200] * 8
    assert sorted(t for r in results for t in r.vocab_added) == ["sponsors"]
    assert list(service.vocabulary().values()).count("open") == 1


def test_replace_is_atomic(tmp_path: Path) -> None:
    armed = []

    def hook(doc_id: str) -> None:
        if armed:
            raise RuntimeError("boom")

    svc = IngestService(tmp_path / "a.db", KEY, clock=lambda: NOW, before_commit=hook)
    post(svc, [fact(o="B1"), fact(o="B2")])
    armed.append(1)
    with pytest.raises(RuntimeError):
        post(svc, [fact(o="B2"), fact(o="B3")])
    assert [f[2] for f in svc.facts("d1")] == ["B1", "B2"]
    armed.clear()
    post(svc, [fact(o="B2"), fact(o="B3")])
    assert [f[2] for f in svc.facts("d1")] == ["B2", "B3"]


def test_support_count_merges_with_max_not_sum(service: IngestService) -> None:
    post(service, [fact(n=3)])
    post(service, [fact(n=3)])
    assert service.facts("d1")[0][3] == 3
    post(service, [fact(n=2)])
    assert service.facts("d1")[0][3] == 3
    post(service, [fact(n=5)])
    assert service.facts("d1")[0][3] == 5


def test_duplicates_in_one_payload_merge_with_max(service: IngestService) -> None:
    post(service, [fact(n=2), fact(n=4), fact(n=1)])
    assert service.facts("d1")[0][3] == 4


def test_merge_support_is_idempotent_where_sum_is_not() -> None:
    assert merge_support(3, 3) == 3
    assert 3 + 3 == 6  # what a sum-merge would have stored on a plain re-run

"""Seeded synthetic corpus with planted boilerplate, duplicates, NULs and PII-like text.

Everything here is invented: entity names come from two short word lists, and the
"contact details" use the reserved ``example.invalid`` domain and a toy phone shape.
"""

import random
import textwrap
from dataclasses import dataclass
from pathlib import Path

FIRST = ("Alder", "Birch", "Cedar", "Dunmore", "Elm", "Fenwick", "Garnet", "Hollin", "Iris",
         "Juniper", "Kestrel", "Larch")
SECOND = ("Works", "Ltd", "Holdings", "Trust", "Mills", "Partners")
VERBS = ("supplies", "owns", "audits", "licenses", "partners with")
SUBJECTS = ("committee", "panel", "working group", "board", "review team", "secretariat",
            "steering group", "audit group")
ACTIONS = ("examined", "debated", "approved", "deferred", "revisited", "circulated", "amended",
           "endorsed")
TOPICS = ("the budget", "the timetable", "the staffing plan", "the risk register",
          "the procurement route", "the site visit", "the reporting format", "the data protocol",
          "the training offer", "the quarterly summary")
WHEN = ("on Monday", "before lunch", "in the spring", "last quarter", "after some delay",
        "without objection", "at short notice", "in full session")
BOILERPLATE = (
    "This document is provided for information only and does not constitute advice. "
    "Meridian Registry audits Annual Returns under this notice. Redistribution is permitted "
    "with attribution and without alteration to the text of the notice.",
    "Confidential. Copyright is held by the issuing body and all rights are reserved. "
    "Meridian Registry licenses Standard Forms to approved parties. Unauthorised copying of "
    "this material is prohibited and may be reported.",
    "Page footer: filed under the open schedule. See the appendix for definitions of every "
    "term used above. Values are rounded to the nearest unit and totals may not sum exactly "
    "because of that rounding.",
    "Notice to readers: figures were prepared from submitted returns and may be revised. "
    "Northgate Board sponsors Annual Review each year. Readers should check the current "
    "edition before relying on any figure in this document.",
)


@dataclass(frozen=True)
class CorpusPlan:
    docs: int = 200
    exact_duplicates: int = 12
    nul_variants: int = 4  # duplicates of another doc with NUL bytes inserted
    pii_docs: int = 6
    seed: int = 7


def _entities(rng: random.Random, n: int) -> list[str]:
    pool = [f"{a} {b}" for a in FIRST for b in SECOND]
    return rng.sample(pool, n)


def _fact_sentence(rng: random.Random, a: str, b: str) -> str:
    verb = rng.choice(VERBS)
    if rng.random() < 0.1:
        verb = verb.title()
    return f"{a} {verb} {b}."


def _filler(rng: random.Random) -> str:
    return (f"The {rng.choice(SUBJECTS)} {rng.choice(ACTIONS)} {rng.choice(TOPICS)} "
            f"{rng.choice(WHEN)}.")


def _paragraph(rng: random.Random) -> str:
    sentences = [_filler(rng)]
    for _ in range(rng.randint(1, 2)):
        a, b = _entities(rng, 2)
        sentences.append(_fact_sentence(rng, a, b))
    sentences.append(_filler(rng))
    return " ".join(sentences)


def _boilerplate_variant(rng: random.Random, index: int) -> str:
    text = BOILERPLATE[index]
    match rng.randint(0, 3):
        case 0:
            return text
        case 1:
            return textwrap.fill(text, width=52)
        case 2:
            return text.replace(". ", ".  ").replace("the ", "the  ", 2)
        case _:
            return text.replace("provided", "supplied").replace("Notice", "Statement")


def _base_doc(rng: random.Random) -> str:
    body = [_paragraph(rng) for _ in range(rng.randint(3, 5))]
    extra = rng.sample(range(len(BOILERPLATE)), rng.randint(1, 2))
    for index in extra:
        body.insert(rng.randint(0, len(body)), _boilerplate_variant(rng, index))
    return "\n\n".join(body)


def _pii_paragraph(rng: random.Random, n: int) -> str:
    a = _entities(rng, 1)[0]
    return f"Enquiries: {a} contact: person{n}.test@example.invalid. Call 555-01{n:02d} today."


def _insert_nuls(rng: random.Random, text: str) -> str:
    chars = list(text)
    for _ in range(3):
        chars.insert(rng.randrange(len(chars)), "\x00")
    return "".join(chars)


def generate(plan: CorpusPlan) -> dict[str, str]:
    """Return {doc_id: text}. Deterministic for a given plan."""
    rng = random.Random(plan.seed)
    unique = plan.docs - plan.exact_duplicates - plan.nul_variants
    docs = [_base_doc(rng) for _ in range(unique)]
    for n in range(plan.pii_docs):
        docs[n * 7] = docs[n * 7] + "\n\n" + _pii_paragraph(rng, n)
    for k in range(plan.exact_duplicates):
        docs.append(docs[(k * 13) % unique])
    for k in range(plan.nul_variants):
        docs.append(_insert_nuls(rng, docs[(k * 17 + 3) % unique]))
    return {f"doc{i:03d}": text for i, text in enumerate(docs)}


def write_corpus(plan: CorpusPlan, out_dir: Path) -> int:
    """Write one .txt per document as raw bytes, so planted NULs survive."""
    out_dir.mkdir(parents=True, exist_ok=True)
    docs = generate(plan)
    for doc_id, text in docs.items():
        (out_dir / f"{doc_id}.txt").write_bytes(text.encode("utf-8"))
    return len(docs)

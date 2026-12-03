"""Plain data records shared across the pipeline."""

from dataclasses import dataclass


@dataclass(frozen=True)
class RawFact:
    """What an extractor returns: a claim plus the quote it believes supports it."""

    subject: str
    predicate: str
    obj: str
    quote: str


@dataclass(frozen=True)
class Span:
    """Character offsets into a section's stored (NUL-stripped) text."""

    start: int
    end: int
    method: str  # exact | normalised | fallback


@dataclass(frozen=True)
class StagedFact:
    section_id: str
    fact: RawFact
    span: Span | None

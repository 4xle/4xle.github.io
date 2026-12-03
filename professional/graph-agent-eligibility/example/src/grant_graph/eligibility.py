"""Turn a listing's rules into an explainable assessment for one applicant."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from grant_graph.constraints import Constraint, Finding, Verdict, combine, score
from grant_graph.graph import Graph, Node, Rel

_VERDICT_ORDER = {Verdict.PASS: 0, Verdict.UNKNOWN: 1, Verdict.FAIL: 2}


def constraints_of(graph: Graph, holder: Node) -> list[Constraint]:
    """The rules attached to one listing, practice or funding programme."""
    return [
        Constraint(
            rule_id=rule.id,
            source=holder.id,
            attribute=rule.attrs["attribute"],
            op=rule.attrs["op"],
            value=rule.attrs["value"],
            text=rule.name,
        )
        for rule in graph.neighbours(holder.id, Rel.REQUIRES)
    ]


@dataclass(frozen=True)
class Assessment:
    listing_id: str
    listing_name: str
    verdict: Verdict
    findings: tuple[Finding, ...]

    def with_verdict(self, verdict: Verdict) -> tuple[Finding, ...]:
        return tuple(f for f in self.findings if f.verdict is verdict)

    def missing_attributes(self) -> tuple[str, ...]:
        """What the applicant could supply to turn UNKNOWN into a decision."""
        return tuple(
            sorted({f.constraint.attribute for f in self.findings if f.missing})
        )

    def explain(self) -> str:
        lines = [
            f"{self.listing_name} ({self.listing_id}): {self.verdict.value.upper()}"
        ]
        for verdict, mark in (
            (Verdict.FAIL, "x"),
            (Verdict.UNKNOWN, "?"),
            (Verdict.PASS, "+"),
        ):
            for f in self.with_verdict(verdict):
                lines.append(
                    f"  [{mark}] {f.constraint.text} <- {f.constraint.source}: {f.reason}"
                )
        if self.verdict is Verdict.UNKNOWN and self.missing_attributes():
            lines.append(
                f"  to decide, ask for: {', '.join(self.missing_attributes())}"
            )
        return "\n".join(lines)


def assess(graph: Graph, listing_id: str, profile: Mapping[str, Any]) -> Assessment:
    """Score every rule reachable from a listing (its own, its practices' and its funding programmes')."""
    findings = tuple(
        score(c, profile)
        for holder in graph.rule_holders(listing_id)
        for c in constraints_of(graph, holder)
    )
    return Assessment(
        listing_id=listing_id,
        listing_name=graph.node(listing_id).name,
        verdict=combine(f.verdict for f in findings),
        findings=findings,
    )


def rank(assessments: Iterable[Assessment]) -> list[Assessment]:
    """Eligible first, then 'possibly eligible' with the fewest open questions, then ineligible."""
    return sorted(
        assessments,
        key=lambda a: (
            _VERDICT_ORDER[a.verdict],
            len(a.with_verdict(Verdict.UNKNOWN)),
            a.listing_id,
        ),
    )

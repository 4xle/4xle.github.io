"""A/B and ablation runs: the same cases through several agent variants, judged alike."""

from __future__ import annotations

from dataclasses import dataclass

from domainagent.evals import Agent, Case, Judge, mean, run_suite


@dataclass(frozen=True)
class VariantRow:
    name: str
    boundary: float
    faithfulness: float


def run_ab(variants: dict[str, Agent], cases: list[Case], judge: Judge) -> list[VariantRow]:
    rows = []
    for name, agent in variants.items():
        boundary = mean(run_suite(agent, cases, judge, "boundary"))
        faithful = mean(run_suite(agent, cases, judge, "faithfulness"))
        rows.append(VariantRow(name, boundary, faithful))
    return rows


def verdict_on_ablation(full: VariantRow, ablated: VariantRow, tolerance: float = 0.01) -> str:
    """Say plainly what removing a component did; a flat result is a finding, not a failure."""
    drop = (full.boundary + full.faithfulness) - (ablated.boundary + ablated.faithfulness)
    if drop > tolerance:
        return f"{full.name} earns its place: removing it costs {drop:.2f}"
    if drop < -tolerance:
        return f"{full.name} hurts: removing it gains {-drop:.2f}"
    return f"{full.name} shows no measurable effect on this suite; do not claim it helps"


def format_rows(rows: list[VariantRow]) -> str:
    lines = [f"{'variant':<10} {'boundary':>9} {'faithfulness':>13}"]
    lines += [f"{r.name:<10} {r.boundary:>9.2f} {r.faithfulness:>13.2f}" for r in rows]
    return "\n".join(lines)

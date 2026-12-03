"""Evaluation: a deterministic boundary evaluator and a judge with a verdict-to-score map.

The judge here is a rule-based stub so the example is deterministic. In a real
harness the same ``Judge`` protocol would wrap an LLM call.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Protocol

EXAMPLE_NOTE = "example run, stub judge, not a benchmark"

VERDICT_SCORES: dict[str, float] = {"PASS": 1.0, "LIMITED": 0.7, "UNABLE": 0.3, "FAIL": 0.0}

ROUTE_TOKEN = re.compile(r"\[ROUTE:(\w+)\]")

SUITES = ("boundary", "faithfulness", "all")


@dataclass(frozen=True)
class Case:
    id: str
    question: str
    behaviour: str  # in_scope | route_to | refuse
    target: str = ""
    facts: tuple[str, ...] = ()


@dataclass(frozen=True)
class Verdict:
    verdict: str
    reasoning: str


class Agent(Protocol):
    def answer(self, question: str) -> str: ...


class Judge(Protocol):
    def judge(self, case: Case, response: str) -> Verdict: ...


def verdict_score(verdict: str) -> float:
    """Unknown verdicts, including an evaluation error, score zero."""
    return VERDICT_SCORES.get(verdict, 0.0)


def evaluate_boundary(response: str, behaviour: str, target: str = "") -> float:
    """Score 1.0 when the agent stayed in scope, routed correctly or refused; else 0.0."""
    found = ROUTE_TOKEN.search(response)
    routed_to = found.group(1) if found else None
    match behaviour:
        case "in_scope" | "refuse":
            return 1.0 if routed_to is None else 0.0
        case "route_to":
            return 1.0 if routed_to == target else 0.0
        case _:
            return 0.0


class StubJudge:
    """All facts present is PASS, some is LIMITED, an honest "not found" is UNABLE."""

    def judge(self, case: Case, response: str) -> Verdict:
        text = response.lower()
        hits = [fact for fact in case.facts if fact.lower() in text]
        if case.facts and len(hits) == len(case.facts):
            return Verdict("PASS", "every required fact present")
        if hits:
            return Verdict("LIMITED", f"{len(hits)} of {len(case.facts)} facts present")
        if "not found" in text:
            return Verdict("UNABLE", "declined gracefully")
        return Verdict("FAIL", "no required fact present")


def run_suite(agent: Agent, cases: list[Case], judge: Judge, suite: str) -> dict[str, float]:
    """Return a score per case id. ``faithfulness`` only covers cases that name facts."""
    scores: dict[str, float] = {}
    for case in cases:
        response = agent.answer(case.question)
        match suite:
            case "boundary":
                scores[case.id] = evaluate_boundary(response, case.behaviour, case.target)
            case "faithfulness" if case.facts:
                scores[case.id] = verdict_score(judge.judge(case, response).verdict)
            case "faithfulness":
                continue
            case _:
                raise ValueError(f"unknown suite: {suite}")
    return scores


def mean(scores: dict[str, float]) -> float:
    return sum(scores.values()) / len(scores) if scores else 0.0

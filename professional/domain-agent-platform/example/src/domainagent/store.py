"""Experiment storage, baselines and the regression gate."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from domainagent.evals import EXAMPLE_NOTE

REGRESSION_THRESHOLD = 0.10


@dataclass(frozen=True)
class Delta:
    case_id: str
    baseline: float
    current: float

    @property
    def relative_drop(self) -> float:
        return (self.baseline - self.current) / self.baseline if self.baseline > 0 else 0.0


def make_experiment(name: str, agent: str, suite: str, scores: dict[str, float]) -> dict[str, Any]:
    return {
        "experiment": name,
        "metadata": {"agent": agent, "suite": suite, "is_baseline": False, "note": EXAMPLE_NOTE},
        "scores": scores,
    }


class ExperimentStore:
    def __init__(self, root: Path) -> None:
        self._root = root

    def _path(self, name: str) -> Path:
        return self._root / f"{name}.json"

    def save(self, experiment: dict[str, Any]) -> Path:
        self._root.mkdir(parents=True, exist_ok=True)
        path = self._path(experiment["experiment"])
        path.write_text(json.dumps(experiment, indent=2, sort_keys=True), encoding="utf-8")
        return path

    def load(self, name: str) -> dict[str, Any] | None:
        path = self._path(name)
        if not path.exists():
            return None
        return json.loads(path.read_text(encoding="utf-8"))

    def _all(self) -> list[dict[str, Any]]:
        if not self._root.exists():
            return []
        return [
            json.loads(p.read_text(encoding="utf-8")) for p in sorted(self._root.glob("*.json"))
        ]

    def find_baseline(self, agent: str, suite: str) -> dict[str, Any] | None:
        for experiment in self._all():
            meta = experiment["metadata"]
            if meta["agent"] == agent and meta["suite"] == suite and meta["is_baseline"]:
                return experiment
        return None

    def set_baseline(self, name: str) -> bool:
        """Make one experiment the baseline; the previous baseline for its agent and suite is cleared."""
        chosen = self.load(name)
        if chosen is None:
            return False
        meta = chosen["metadata"]
        for other in self._all():
            same = other["metadata"]["agent"] == meta["agent"]
            same = same and other["metadata"]["suite"] == meta["suite"]
            if same and other["metadata"]["is_baseline"]:
                other["metadata"]["is_baseline"] = False
                self.save(other)
        chosen["metadata"]["is_baseline"] = True
        self.save(chosen)
        return True


def deltas(baseline: dict[str, Any], current: dict[str, Any]) -> list[Delta]:
    shared = sorted(set(baseline["scores"]) & set(current["scores"]))
    return [Delta(k, baseline["scores"][k], current["scores"][k]) for k in shared]


def regressions(found: list[Delta], threshold: float = REGRESSION_THRESHOLD) -> list[Delta]:
    """A regression is a per-case score that fell by more than ``threshold`` of its baseline."""
    return [d for d in found if d.relative_drop > threshold]

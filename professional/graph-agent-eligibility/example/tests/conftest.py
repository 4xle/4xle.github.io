"""Shared fixtures. Unit tests use the small hand-written sample graph or a 300-listing generated one."""

from __future__ import annotations

import pytest
from grant_graph.graph import Graph, load_graph
from grant_graph.synthetic import GeneratorConfig, generate

SAMPLE_PROFILE = {
    "region": "north",
    "org_type": "charity",
    "annual_budget": 42_000,
    "years_operating": 3,
    "volunteers": 12,
    "has_insurance": True,
    "has_safeguarding_policy": False,
    # site_secured and participants_under_18 deliberately not supplied
}
SAMPLE_QUESTION = "Which grants could we apply for to plant trees or start a garden?"

SMALL = GeneratorConfig(listings=300, practices=24, funding_programs=12, standard_rules=8)
SMALL_PROFILE = {
    "region": "north",
    "sector": "trees",
    "headcount": 12,
    "turnover_k": 180,
    "years_trading": 4,
    "project_cost_k": 60,
    "registered_charity": True,
    "has_insurance": True,
}


@pytest.fixture(scope="session")
def sample() -> Graph:
    return load_graph(None)


@pytest.fixture(scope="session")
def small() -> Graph:
    return generate(SMALL)

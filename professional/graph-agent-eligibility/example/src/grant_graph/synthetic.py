"""Seeded synthetic graph generator. Every name, number and sentence is invented.

The generator exists so the example can be exercised at a realistic scale with
no real data. ``GeneratorConfig()`` is a small, quick graph; ``GeneratorConfig.production()``
is the full-size build (about 1.14 million nodes and 1.32 million edges, the order of
the graph the production system held). Same config, same graph: all randomness flows
from one ``random.Random(seed)``.
"""

from __future__ import annotations

import random
from itertools import accumulate
from dataclasses import dataclass

from grant_graph.graph import Graph, Kind, Node, Rel

REGIONS = (
    "north",
    "south",
    "east",
    "west",
    "coastal",
    "highland",
    "lakeside",
    "central",
)
THEMES = (
    "trees", "water", "soil", "energy", "housing", "transport", "waste", "wildlife",
    "farming", "heritage", "training", "health", "digital", "culture", "sport",
    "youth", "seniors", "access", "flood", "air", "food", "craft", "research", "safety",
)  # fmt: skip
FORMS = ("workshops", "surveys", "restoration", "equipment", "mentoring", "audits", "events")
ADJECTIVES = (
    "Amber", "Birch", "Cedar", "Delta", "Ember", "Fjord", "Garnet", "Harbour",
    "Indigo", "Juniper", "Kestrel", "Lumen", "Meadow", "Nimbus", "Onyx", "Prairie",
)  # fmt: skip
NOUNS = ("Trust", "Partnership", "Initiative", "Programme", "Alliance", "Collective", "Council", "Network")
HEADINGS = (
    "Overview", "Who can apply", "What is funded", "How to apply", "Reporting", "Definitions",
    "Eligible costs", "Exclusions", "Deadlines", "Assessment", "Monitoring", "Appendix",
)  # fmt: skip
KINDS = ("min", "max", "range", "region", "flag", "tag", "excluded")
NUMERIC = {  # attribute -> plausible (low, high) so thresholds sit near real applicant values
    "headcount": (1, 60),
    "turnover_k": (10, 500),
    "years_trading": (0, 15),
    "project_cost_k": (5, 300),
    "site_area_ha": (1, 100),
}
ATTRS_NUM = tuple(NUMERIC)
ATTRS_FLAG = ("registered_charity", "has_insurance", "prior_award")
PRODUCTION_LISTINGS = 19_200
PRODUCTION_SECTIONS = (30, 80)  # own sections per document


@dataclass(frozen=True)
class GeneratorConfig:
    """Sizes and per-listing fan-out. The defaults build a small graph in a second or so."""

    listings: int = 2_000
    practices: int = 160
    funding_programs: int = 120
    standard_rules: int = 40
    malformed_rate: float = 0.004
    seed: int = 2027
    sections_min: int = 3  # sections per document
    sections_max: int = 5
    rules_min: int = 2  # rules read from a listing's own passages (each is grounded in one section)
    rules_max: int = 3
    regions_max: int = 4  # a listing is available in 1..regions_max regions
    shared_sections: int = 0  # canonical boilerplate sections shared by many documents (cross-links)
    shared_per_doc_min: int = 0  # how many of those a document carries
    shared_per_doc_max: int = 0
    skew: float = 0.0  # Zipf exponent for hub popularity (practices, programmes, standard rules, regions); 0 = uniform

    @classmethod
    def production(cls) -> GeneratorConfig:
        """The full-size build: the node and edge totals of the production graph (see README).

        Production documents were long, so a document carries tens of sections; a section
        has a single edge, which is what pulls the edge/node ratio down to about 1.15.
        """
        return cls(
            listings=PRODUCTION_LISTINGS,
            standard_rules=400,
            sections_min=PRODUCTION_SECTIONS[0],
            sections_max=PRODUCTION_SECTIONS[1],
            regions_max=2,
            shared_sections=1_200,
            shared_per_doc_min=1,
            shared_per_doc_max=3,
            skew=0.9,
        )


def _rule_attrs(rng: random.Random, kind: str) -> tuple[str, str, object, str]:
    """(attribute, op, value, human text) for one rule of the given kind."""
    match kind:
        case "min":
            attr = rng.choice(ATTRS_NUM)
            lo, hi = NUMERIC[attr]
            v = lo + round(rng.random() * 0.6 * (hi - lo))
            return attr, "gte", v, f"{attr} at least {v}"
        case "max":
            attr = rng.choice(ATTRS_NUM)
            lo, hi = NUMERIC[attr]
            v = lo + round((0.4 + rng.random() * 0.6) * (hi - lo))
            return attr, "lte", v, f"{attr} at most {v}"
        case "range":
            attr = rng.choice(ATTRS_NUM)
            lo, hi = NUMERIC[attr]
            a = lo + round(rng.random() * 0.4 * (hi - lo))
            b = a + round((0.3 + rng.random() * 0.4) * (hi - lo))
            return attr, "between", [a, b], f"{attr} between {a} and {b}"
        case "region":
            opts = sorted(rng.sample(REGIONS, rng.randint(2, 5)))
            return "region", "in", opts, f"region is one of {', '.join(opts)}"
        case "flag":
            attr, v = rng.choice(ATTRS_FLAG), rng.random() < 0.8
            return attr, "eq", v, f"{attr} is {'yes' if v else 'no'}"
        case "tag":
            opts = sorted(rng.sample(THEMES, rng.randint(8, 14)))
            return "sector", "in", opts, f"sector is one of {', '.join(opts)}"
        case _:
            opts = sorted(rng.sample(REGIONS, rng.randint(1, 2)))
            return "region", "not_in", opts, f"region is not {' or '.join(opts)}"


def _body(heading: str, name: str, themes: list[str], regions: list[str], amount: int) -> str:
    match heading:
        case "Overview":
            return f"{name} supports {' and '.join(themes)} projects across the {', '.join(regions)} regions."
        case "Who can apply":
            return f"Applicants must be based in the {', '.join(regions)} regions and be able to show prior {themes[0]} work."
        case "What is funded":
            return f"Awards up to {amount} thousand cover {themes[0]} costs, equipment and staff time."
        case "How to apply":
            return f"Submit a short outline first. Shortlisted {themes[0]} applicants are invited to a full stage."
        case "Reporting":
            return f"Recipients report twice a year on {themes[0]} outcomes and spend."
        case "Definitions":
            return f"In this guidance, a {themes[0]} project is one whose main purpose is {themes[0]} work."
        case "Eligible costs":
            return f"Eligible {themes[0]} costs are invoiced after the award date and recorded in the project ledger."
        case "Exclusions":
            return f"The fund does not pay for routine running costs or work already finished in the {regions[0]} region."
        case "Deadlines":
            return f"Outlines are accepted twice a year, and {themes[0]} decisions follow within twelve weeks."
        case "Assessment":
            return f"Panels score each {themes[0]} outline for need, value for money and local support."
        case "Monitoring":
            return f"A visit may be arranged during the {themes[0]} project to confirm progress."
        case _:
            return f"Appendix: forms, templates and examples for {themes[0]} applicants."


QUOTE_TEMPLATE = "Under '{heading}': applicants are eligible only where {text}."


def quote_for(heading: str, text: str) -> str:
    """The invented source sentence a grounded rule is attributed to."""
    return QUOTE_TEMPLATE.format(heading=heading, text=text)


def _weights(n: int, skew: float) -> list[float]:
    """Cumulative Zipf weights: item k is drawn in proportion to 1 / (k + 1) ** skew, so a few items become hubs."""
    return list(accumulate(1 / (k + 1) ** skew for k in range(n)))


def _distinct(rng: random.Random, pool: list, cum: list[float], k: int) -> list:
    """k distinct items drawn by weight (k never exceeds the pool size)."""
    k = min(k, len(pool))
    out: dict = {}
    while len(out) < k:
        out[rng.choices(pool, cum_weights=cum)[0]] = None
    return list(out)


def generate(cfg: GeneratorConfig | None = None) -> Graph:
    cfg = cfg or GeneratorConfig()
    rng = random.Random(cfg.seed)
    g = Graph()
    n_rule = 0
    for name in REGIONS:
        g.add_node(Node(f"region:{name}", Kind.REGION, name.title(), {}))
    region_cum = _weights(len(REGIONS), cfg.skew * 0.6)

    def add_rule(holder: str, kind: str | None = None, section: tuple[str, str] | None = None) -> str:
        nonlocal n_rule
        kind = kind or rng.choice(KINDS)
        attr, op, value, text = _rule_attrs(rng, kind)
        if rng.random() < cfg.malformed_rate:
            match rng.random() < 0.5:
                case True:
                    op = "approx"
                case False:
                    op, value = "in", "not-a-list"
        rid = f"rule:{n_rule:06d}"
        n_rule += 1
        attrs = {"attribute": attr, "op": op, "value": value}
        if section is not None:  # a rule read from a passage keeps the (invented) sentence as evidence
            attrs["quote"] = quote_for(section[1], text)
        g.add_node(Node(rid, Kind.RULE, text, attrs))
        g.add_edge(holder, Rel.REQUIRES, rid)
        if section is not None:
            g.add_edge(rid, Rel.GROUNDED_IN, section[0])
        return rid

    # Shared standard rules: one node, many holders, so rule_reach has real fan-out.
    standard: list[str] = []
    for _ in range(cfg.standard_rules):
        attr, op, value, text = _rule_attrs(rng, rng.choice(("min", "max", "flag", "region")))
        rid = f"rule:{n_rule:06d}"
        n_rule += 1
        g.add_node(Node(rid, Kind.RULE, text, {"attribute": attr, "op": op, "value": value}))
        standard.append(rid)

    practices: list[str] = []
    for i in range(cfg.practices):
        theme, form = THEMES[i % len(THEMES)], FORMS[(i // len(THEMES)) % len(FORMS)]
        pid = f"practice:{i:04d}"
        g.add_node(Node(pid, Kind.PRACTICE, f"{theme.title()} {form}", {"theme": theme}))
        practices.append(pid)
        for _ in range(rng.randint(1, 2)):
            add_rule(pid)

    shared: list[str] = []
    for k in range(cfg.shared_sections):
        heading = HEADINGS[k % len(HEADINGS)]
        sid = f"section:shared:{k:04d}"
        body = _body(heading, "This fund", ["community"], ["all"], 50)
        g.add_node(Node(sid, Kind.SECTION, heading, {"heading": heading, "body": body, "shared": True}))
        shared.append(sid)

    programs: list[str] = []
    for i in range(cfg.funding_programs):
        fid = f"funding_program:{i:04d}"
        name = f"{ADJECTIVES[i % len(ADJECTIVES)]} {NOUNS[(i // len(ADJECTIVES)) % len(NOUNS)]} Fund"
        g.add_node(Node(fid, Kind.FUNDING_PROGRAM, name, {}))
        g.add_edge(fid, Rel.ISSUED_IN, f"region:{REGIONS[i % len(REGIONS)]}")
        programs.append(fid)
        for _ in range(rng.randint(1, 2)):
            add_rule(fid)

    practice_cum = _weights(len(practices), cfg.skew)
    program_cum = _weights(len(programs), cfg.skew)
    standard_cum = _weights(len(standard), cfg.skew)
    shared_cum = _weights(len(shared), cfg.skew)
    for i in range(cfg.listings):
        lid = f"listing:{i:05d}"
        themes = sorted(rng.sample(THEMES, rng.randint(1, 3)))
        regions = sorted(_distinct(rng, list(REGIONS), region_cum, rng.randint(1, cfg.regions_max)))
        amount = rng.randint(2, 200) * 5
        name = f"{themes[0].title()} {rng.choice(FORMS)} grant {i:05d}"
        g.add_node(
            Node(lid, Kind.LISTING, name, {"regions": regions, "tags": themes, "amount": amount, "year": 2020 + i % 7})
        )
        did = f"document:{i:05d}"
        g.add_node(Node(did, Kind.DOCUMENT, f"{name} guidance", {"listing": lid}))
        g.add_edge(lid, Rel.DOCUMENTED_IN, did)
        for r in regions:
            g.add_edge(lid, Rel.AVAILABLE_IN, f"region:{r}")
        sections: list[tuple[str, str]] = []
        for j in range(rng.randint(cfg.sections_min, cfg.sections_max)):
            heading = HEADINGS[j % len(HEADINGS)]
            sid = f"section:{i:05d}:{j}"
            g.add_node(
                Node(sid, Kind.SECTION, heading, {"heading": heading, "body": _body(heading, name, themes, regions, amount)})
            )
            g.add_edge(sid, Rel.IN_DOCUMENT, did)
            sections.append((sid, heading))
        if shared:  # canonical boilerplate sections: one node, many documents (appended after the own sections)
            for sid in _distinct(rng, shared, shared_cum, rng.randint(cfg.shared_per_doc_min, cfg.shared_per_doc_max)):
                g.add_edge(sid, Rel.IN_DOCUMENT, did)
        # practices are biased to the listing's themes so practice -> listing is meaningful
        themed = [p for p in _distinct(rng, practices, practice_cum, 6) if g.node(p).attrs["theme"] in themes]
        for p in dict.fromkeys(themed[:1] or [rng.choice(practices)] + themed[:1]):
            g.add_edge(lid, Rel.OFFERS, p)
            g.add_edge(p, Rel.APPEARS_IN, did)
        for f in _distinct(rng, programs, program_cum, rng.randint(1, 2)):
            g.add_edge(lid, Rel.FUNDED_BY, f)
        for _ in range(rng.randint(cfg.rules_min, cfg.rules_max)):
            # rules are read from sections after the overview, which states no conditions
            add_rule(lid, section=sections[rng.randrange(1, len(sections))])
        if rng.random() < 0.5:
            g.add_edge(lid, Rel.REQUIRES, rng.choices(standard, cum_weights=standard_cum)[0])
    return g

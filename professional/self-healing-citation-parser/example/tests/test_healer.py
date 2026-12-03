"""Coverage threshold, held-out split, rejection handling and reuse."""

import pytest
from conftest import DASH_PARSER, ScriptedLLM, Stack, block, fenced

from citeheal.contract import content_lines
from citeheal.healer import Healer, build_prompt
from citeheal.models import ResolveRequest, Tier

BETA = [block("beta_1"), block("beta_2"), block("beta_3")]


def unseen_lines():
    """Held-out lines that are not also in the visible block (a shared heading is not a leak)."""
    seen = set(content_lines(BETA[0]))
    return {ln for text in BETA[1:] for ln in content_lines(text)} - seen


def healer_for(tmp_path, *replies, **kwargs):
    stack = Stack(tmp_path, {}, {}, ScriptedLLM(*replies))
    healer = Healer(stack.llm, stack.store, stack.sandbox, **kwargs)
    return stack, healer


def test_accepts_a_parser_that_clears_visible_and_held_out(tmp_path):
    stack, healer = healer_for(tmp_path, DASH_PARSER)
    outcome = healer.heal("beta", BETA)
    assert outcome.accepted and outcome.attempts == 1
    assert outcome.visible_coverage == outcome.held_out_coverage == pytest.approx(0.8)
    assert stack.store.load("beta") is not None


def test_rejects_a_parser_that_only_fits_the_visible_block(tmp_path):
    overfit = (
        'NAME = "o"\nKNOWN = {}\n'
        "def parse(block):\n"
        "    return [{'line': l.strip(), 'key': '1', 'title': l.strip()[:3], 'url': ''}\n"
        "            for l in block.splitlines() if l.startswith('- Terrace')]\n"
    )
    stack, healer = healer_for(tmp_path, fenced(overfit), max_attempts=1)
    outcome = healer.heal("beta", BETA)
    assert not outcome.accepted
    assert outcome.held_out_coverage < 0.75
    assert stack.store.load("beta") is None  # nothing persisted on rejection


@pytest.mark.parametrize(
    ("share", "accepted"),
    [(4, True), (3, True), (2, False)],  # content lines per block: 5, so 4/5, 3/5, 2/5
)
def test_threshold_boundary(tmp_path, share, accepted):
    """A parser that recognises only the first ``share`` entries, against threshold 0.6."""
    code = (
        'import re\nNAME = "p"\nLINE = re.compile(r"^- (?P<t>.+?) \\(ref:(?P<k>[A-Z]-\\d+)\\)")\n'
        "def parse(block):\n    out = []\n"
        f"    for raw in block.splitlines()[1:{share + 1}]:\n"
        "        line = raw.strip()\n        m = LINE.match(line)\n"
        "        if m is not None:\n"
        "            out.append({'line': line, 'key': m.group('k'), 'title': m.group('t'), 'url': ''})\n"
        "    return out\n"
    )
    blocks = [block("beta_1"), block("beta_2")]
    _stack, healer = healer_for(tmp_path, fenced(code), threshold=0.6, max_attempts=1)
    assert healer.heal("beta", blocks).accepted is accepted


def test_threshold_is_inclusive():
    from citeheal.contract import Entry, coverage

    lines = "h\na\nb\nc\nd\n"
    entries = [Entry(x, "k", "t", "") for x in "abcd"]
    assert coverage(lines, entries) == pytest.approx(0.8)


def test_held_out_blocks_never_appear_in_any_prompt(tmp_path):
    bad = fenced('import os\nNAME = "b"\ndef parse(block):\n    return []\n')
    stack, healer = healer_for(tmp_path, bad, DASH_PARSER)
    assert healer.heal("beta", BETA).accepted
    assert len(stack.llm.calls) == 2  # includes a retry prompt carrying feedback
    held_out_lines = unseen_lines()
    for call in stack.llm.calls:
        assert not any(line in call.prompt for line in held_out_lines)
    assert any(line in stack.llm.calls[0].prompt for line in content_lines(BETA[0]))


def test_coverage_feedback_does_not_quote_held_out_lines(tmp_path):
    useless = fenced('NAME = "u"\ndef parse(block):\n    return []\n')
    stack, healer = healer_for(tmp_path, useless, useless)
    healer.heal("beta", BETA)
    retry = stack.llm.calls[1].prompt
    assert "unseen" in retry
    assert not any(line in retry for line in unseen_lines())


def test_needs_a_held_out_block_and_makes_no_model_call(tmp_path):
    stack, healer = healer_for(tmp_path)
    outcome = healer.heal("beta", BETA[:1])
    assert not outcome.accepted and stack.llm.calls == []


def test_prompt_builder_includes_only_what_it_is_given():
    prompt = build_prompt([BETA[0]], None)
    assert "Example block 1" in prompt and "Example block 2" not in prompt


@pytest.mark.parametrize(
    ("reply", "fragment"),
    [
        ("no code here at all", "static check: syntax"),  # bare text is not code: ast rejects it
        ("```python\nunterminated", "complete code block"),
        (
            fenced('import os\nNAME = "x"\ndef parse(block):\n    return []\n'),
            "static check: import",
        ),
        (
            fenced('NAME = "x"\ndef parse(block):\n    while True:\n        pass\n'),
            "sandbox: timeout",
        ),
        (fenced('NAME = "x"\ndef parse(block):\n    raise ValueError("no")\n'), "sandbox: crash"),
        (fenced('NAME = "x"\ndef parse(block):\n    return "text"\n'), "malformed output"),
        (
            fenced(
                'NAME = "x"\ndef parse(block):\n    return [{"line": "made up", "key": "1", "title": "t", "url": ""}]\n'
            ),
            "malformed output",
        ),
    ],
)
def test_each_rejection_path_is_reported(tmp_path, reply, fragment):
    stack, healer = healer_for(tmp_path, reply, max_attempts=1)
    stack.sandbox.timeout = 1.0
    outcome = healer.heal("beta", BETA)
    assert not outcome.accepted
    assert stack.store.load("beta") is None
    assert fragment in outcome.reason


def test_candidate_cannot_inflate_its_own_coverage(tmp_path):
    """Claiming every line with junk still has to survive substring validation."""
    code = (
        'NAME = "j"\ndef parse(block):\n'
        "    return [{'line': l.strip(), 'key': 'ZZZ', 'title': 'junk', 'url': ''}\n"
        "            for l in block.splitlines() if l.strip()]\n"
    )
    _stack, healer = healer_for(tmp_path, fenced(code), max_attempts=1)
    assert not healer.heal("beta", BETA).accepted


def test_known_limit_whole_line_as_title_is_accepted(tmp_path):
    """Coverage cannot tell a real parse from a lazy one. Labelled data would be needed."""
    code = (
        'NAME = "lazy"\ndef parse(block):\n'
        "    return [{'line': l.strip(), 'key': l.strip()[:1], 'title': l.strip(), 'url': ''}\n"
        "            for l in block.splitlines() if l.strip()]\n"
    )
    _stack, healer = healer_for(tmp_path, fenced(code), max_attempts=1)
    assert healer.heal("beta", BETA).accepted


def test_accepted_parser_is_persisted_and_reused_without_the_model(make_stack, tmp_path):
    beta = [block("beta_1"), block("beta_2"), block("beta_3")]
    pages = {"https://docs.example/terrace": 200, "https://docs.example/bee-forage": 200}
    first = make_stack(pages=pages, llm=ScriptedLLM(DASH_PARSER))
    req = ResolveRequest("beta", "K-12", beta[0], None, tuple(beta[1:]))
    result = first.resolver.resolve(req)
    assert result.tier is Tier.PARSE and len(first.llm.calls) == 1
    saved = first.store.path_for("beta")
    assert saved.is_file()

    second = make_stack(pages=pages, llm=ScriptedLLM())  # any model call would raise
    again = second.resolver.resolve(ResolveRequest("beta", "K-14", beta[0], None, tuple(beta[1:])))
    assert again.tier is Tier.PARSE and second.llm.calls == []
    assert second.store.path_for("beta") == saved


def test_heal_is_attempted_once_per_source_per_run(make_stack):
    beta = [block("beta_1"), block("beta_2"), block("beta_3")]
    stack = make_stack(llm=ScriptedLLM(DASH_PARSER))
    for key in ("K-12", "K-13", "K-14"):
        stack.resolver.resolve(ResolveRequest("beta", key, beta[0], None, tuple(beta[1:])))
    assert [c.purpose for c in stack.llm.calls] == ["write_parser"]

from domainagent.tools import Decision, ToolPolicy

UNIVERSE = ["a", "b", "c"]


def test_allowed_list_is_not_a_restriction():
    policy = ToolPolicy(allowed=("a",))
    assert policy.decide("b") is Decision.ALLOW


def test_disallowed_always_wins():
    policy = ToolPolicy(allowed=("a",), disallowed=("a",))
    assert policy.decide("a") is Decision.DENY


def test_wildcards_match():
    assert ToolPolicy(disallowed=("audit_*",)).decide("audit_dump") is Decision.DENY


def test_non_permissive_mode_denies_unlisted():
    assert ToolPolicy(allowed=("a",)).decide("b", permissive=False) is Decision.DENY


def test_real_restriction_denies_the_complement():
    strict = ToolPolicy(allowed=("a",)).restricted_to(UNIVERSE)
    assert strict.decide("b") is Decision.DENY
    assert strict.decide("a") is Decision.ALLOW


def test_only_hard_deny_hides_a_tool():
    policy = ToolPolicy(allowed=("a",), disallowed=("c",))
    assert policy.visible(UNIVERSE) == ["a", "b"]

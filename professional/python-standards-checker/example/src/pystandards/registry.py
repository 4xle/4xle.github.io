"""The rule registry: an explicit list, no import-time discovery magic."""

from functools import cache

from pystandards.config import Config
from pystandards.rules.assertions import AssertionDensity
from pystandards.rules.base import Rule
from pystandards.rules.fn_length import FunctionLength
from pystandards.rules.global_state import GlobalState
from pystandards.rules.if_chain import IfChain
from pystandards.rules.metaprogramming import Metaprogramming
from pystandards.rules.os_path import NoOsPath
from pystandards.rules.path_encoding import PathEncoding
from pystandards.rules.protocol import NoProtocol
from pystandards.rules.reexport_all import NoReexports
from pystandards.rules.relative_import import NoRelativeImports
from pystandards.rules.try_control_flow import TryControlFlow

_RULE_CLASSES: tuple[type[Rule], ...] = (
    FunctionLength,
    AssertionDensity,
    GlobalState,
    Metaprogramming,
    PathEncoding,
    NoOsPath,
    NoRelativeImports,
    NoReexports,
    TryControlFlow,
    NoProtocol,
    IfChain,
)


@cache
def all_rules() -> tuple[Rule, ...]:
    rules = tuple(cls() for cls in _RULE_CLASSES)
    codes = [r.code for r in rules]
    assert len(codes) == len(set(codes)), "duplicate rule code in registry"
    assert all(codes), "rule with an empty code"
    return rules


def known_codes() -> frozenset[str]:
    return frozenset(rule.code for rule in all_rules())


def active_rules(config: Config) -> list[Rule]:
    """Rules enabled by ``config``: ``select`` narrows, then ``ignore`` removes."""
    chosen = [r for r in all_rules() if config.select is None or r.code in config.select]
    return [r for r in chosen if r.code not in config.ignore]

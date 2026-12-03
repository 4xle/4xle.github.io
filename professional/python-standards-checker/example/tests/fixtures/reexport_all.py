"""Fixture for reexport-all: expects 4 violations (module level only)."""

from pkg.a import A

__all__ = ["A"]
__all__ += ["B"]
__all__.append("C")
__all__: list[str] = []


def f():
    __all__ = []
    return __all__


class K:
    __all__ = ()

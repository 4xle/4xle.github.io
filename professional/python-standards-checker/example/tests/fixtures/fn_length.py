"""Fixture for fn-length. Run with max_function_lines=6: expects 1 violation."""


def too_long(a):
    """The docstring does not count towards the limit.

    Neither do these extra lines.
    """
    total = 0
    total += a
    total += a
    total += a
    total += a
    total += a
    return total


def short(a):
    return a

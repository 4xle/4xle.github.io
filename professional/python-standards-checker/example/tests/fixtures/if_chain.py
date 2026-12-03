"""Fixture for if-chain: expects 1 violation (the first function)."""


def dispatch(cmd):
    if cmd == "start":
        return 1
    elif cmd == "stop":
        return 2
    elif cmd in ("a", "b"):
        return 3
    else:
        return 0


def two_branches(cmd):
    if cmd == "a":
        return 1
    elif cmd == "b":
        return 2
    return 0


def mixed_subjects(cmd, other):
    if cmd == "a":
        return 1
    elif other == "b":
        return 2
    elif cmd == "c":
        return 3
    return 0


def ranges(n):
    if n < 1:
        return "low"
    elif n < 5:
        return "mid"
    elif n < 10:
        return "high"
    return "huge"

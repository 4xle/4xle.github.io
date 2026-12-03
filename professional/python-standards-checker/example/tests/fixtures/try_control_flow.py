"""Fixture for try-control-flow: expects 3 violations."""


def by_key(d):
    try:
        return d["k"]
    except KeyError:
        return None


def by_index(xs):
    try:
        return xs[0]
    except (IndexError, ValueError):
        return None


def by_attr(o):
    try:
        return o.name
    except AttributeError:
        return ""


def adds_context(d):
    try:
        return d["k"]
    except KeyError as exc:
        raise ValueError("missing k") from exc


def other_error(d):
    try:
        return int(d)
    except ValueError:
        return 0

"""Fixture for metaprogramming: expects 5 violations (3 errors, 2 warnings)."""

import re


def risky(expr, obj, name):
    value = eval(expr)
    exec("x = 1")
    setattr(obj, name, value)
    return obj.__dict__


class Meta(type):
    pass


class WithMeta(metaclass=Meta):
    pass


class Plain(metaclass=type):
    pass


def fine(text):
    return re.compile(text)

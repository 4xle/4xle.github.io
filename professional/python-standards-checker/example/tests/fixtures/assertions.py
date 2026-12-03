"""Fixture for assertions. Default config: expects 1 violation (bare)."""


def bare(a, b):
    x = a + b
    y = x * 2
    z = y - a
    return z


def checked(a, b):
    assert a >= 0
    assert b >= 0
    x = a + b
    return x


def tiny(a):
    return a


class Box:
    def __init__(self, v):
        a = v
        b = a
        c = b
        self.v = c

    @property
    def value(self):
        a = self.v
        b = a
        c = b
        return c

"""Fixture for global-state: expects 2 violations."""

counter = 0


def bump():
    global counter
    counter += 1


def outer():
    n = 0

    def inner():
        nonlocal n
        n += 1

    return inner


def pure(a):
    return a + 1

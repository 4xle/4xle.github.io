"""Fixture for path-encoding: expects 2 violations."""

from pathlib import Path


def load(p: Path):
    a = p.read_text()
    p.write_text("x")
    b = p.read_text(encoding="utf-8")
    p.write_text("x", "utf-8")
    c = p.read_text("utf-8")
    return a, b, c

"""A documented, dependency-free token estimate.

Real tokenisers are model-specific, so this example does not pretend to be one.
The heuristic below approximates a byte-pair tokeniser on English-and-JSON text:

* each run of letters costs one token per four characters (rounded up),
* each run of up to three digits costs one token,
* every other non-space character (braces, quotes, colons, commas) costs one,
* whitespace is free.

It over-counts punctuation-heavy text slightly, which, if anything, flatters
JSON *less* than a real tokeniser would. Use it for ratios, not invoices.
"""

from __future__ import annotations

import math
import re

_PIECES = re.compile(r"[A-Za-z]+|\d{1,3}|[^\sA-Za-z\d]")


def estimate_tokens(text: str) -> int:
    total = 0
    for piece in _PIECES.findall(text):
        total += math.ceil(len(piece) / 4) if piece[0].isalpha() else 1
    return total

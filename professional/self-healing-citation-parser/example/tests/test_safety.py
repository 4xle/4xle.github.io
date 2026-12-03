"""The AST screen rejects each forbidden construct, and accepts a clean parser."""

import pytest

from citeheal.safety import check_source

HEADER = 'NAME = "t"\n'


def wrap(body: str) -> str:
    return HEADER + "def parse(block):\n" + "".join(f"    {ln}\n" for ln in body.splitlines())


CLEAN = wrap("import re\nreturn [m for m in re.findall(r'x', block)]")

REJECTED = {
    "import-os": ("import os\n" + wrap("return []"), "import"),
    "import-subprocess": ("import subprocess\n" + wrap("return []"), "import"),
    "import-aliased": ("import os as safe\n" + wrap("return []"), "import"),
    "from-import": ("from os import path\n" + wrap("return []"), "import"),
    "from-dotted": ("from os.path import join\n" + wrap("return []"), "import"),
    "relative-import": ("from . import sibling\n" + wrap("return []"), "import"),
    "import-inside-function": (wrap("import socket\nreturn []"), "import"),
    "eval": (wrap("return eval('1')"), "forbidden-name"),
    "exec": (wrap("exec('x = 1')\nreturn []"), "forbidden-name"),
    "compile": (wrap("compile('1', 'a', 'eval')\nreturn []"), "forbidden-name"),
    "open": (wrap("return open('f').read()"), "forbidden-name"),
    "getattr": (wrap("return getattr(block, 'upper')"), "forbidden-name"),
    "globals": (wrap("return globals()"), "forbidden-name"),
    "type": (wrap("return type(block)"), "forbidden-name"),
    "dunder-import": (wrap("return __import__('os')"), "dunder"),
    "class-escape": (wrap("return ().__class__.__bases__"), "dunder"),
    "subclasses": (wrap("return object.__subclasses__()"), "dunder"),
    "builtins-name": (wrap("return __builtins__"), "dunder"),
    "format-string-escape": (wrap("return '{0.__class__}'.format(block)"), "dunder-string"),
    "dunder-def": (
        HEADER + "def __init__(self):\n    pass\ndef parse(block):\n    return []\n",
        "dunder",
    ),
    "async": (HEADER + "async def parse(block):\n    return []\n", "async"),
    "syntax-error": ("def parse(block:\n", "syntax"),
    "no-name": ("def parse(block):\n    return []\n", "contract"),
    "no-parse": (HEADER + "def other(block):\n    return []\n", "contract"),
    "wrong-arity": (HEADER + "def parse(block, extra):\n    return []\n", "contract"),
}


def test_clean_parser_passes():
    assert check_source(CLEAN) == []


@pytest.mark.parametrize("label", sorted(REJECTED))
def test_rejects(label):
    code, rule = REJECTED[label]
    assert rule in {f.rule for f in check_source(code)}, label


def test_collects_every_finding_not_just_the_first():
    code = "import os\nimport sys\n" + wrap("return eval('1')")
    rules = [f.rule for f in check_source(code)]
    assert rules.count("import") == 2 and "forbidden-name" in rules


def test_findings_carry_line_numbers():
    findings = check_source("import os\n" + wrap("return []"))
    assert findings[0].line == 1


def test_known_gap_infinite_loop_passes_the_static_screen():
    """The screen cannot see non-termination. That is the sandbox's job."""
    code = HEADER + "def parse(block):\n    while True:\n        pass\n"
    assert check_source(code) == []

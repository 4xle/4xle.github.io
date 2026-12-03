"""path-encoding: ``read_text`` / ``write_text`` must say which encoding (original rule 11)."""

import ast

from pystandards.rules.base import Finder, Origin, Rule

# Index of the positional argument that carries the encoding.
_ENCODING_POSITION = {"read_text": 0, "write_text": 1}


def _has_encoding(call: ast.Call, position: int) -> bool:
    if any(kw.arg == "encoding" for kw in call.keywords):
        return True
    if any(kw.arg is None for kw in call.keywords):
        return True  # **options: cannot tell, so give the benefit of the doubt
    if any(isinstance(arg, ast.Starred) for arg in call.args):
        return True
    return len(call.args) > position


class EncodingFinder(Finder):
    def visit_Call(self, node: ast.Call) -> None:
        match node.func:
            case ast.Attribute(attr=("read_text" | "write_text") as method):
                if not _has_encoding(node, _ENCODING_POSITION[method]):
                    self.flag(
                        node, f"{method}() without encoding=; the default is platform-dependent"
                    )
        self.generic_visit(node)


class PathEncoding(Rule):
    code = "path-encoding"
    summary = "read_text / write_text without an explicit encoding"
    origin = Origin.ORIGINAL
    original_rule = 11
    finder = EncodingFinder

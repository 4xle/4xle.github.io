"""Edge cases per rule: the boundaries, the exemptions and the known false positives/negatives.

Tests named ``*_known_false_*`` pin down documented limits. If a rule is improved, the
test should be updated deliberately, not deleted.
"""

import pytest
from conftest import run_rule

from pystandards.models import Severity


# ---------------------------------------------------------------- fn-length
class TestFunctionLength:
    SRC = """
    def f():
        return 1
    """

    def test_at_limit_is_allowed(self):
        assert run_rule("fn-length", self.SRC, max_function_lines=2) == []

    def test_one_over_is_flagged(self):
        hits = run_rule("fn-length", self.SRC, max_function_lines=1)
        assert len(hits) == 1
        assert hits[0].severity is Severity.ERROR
        assert "'f'" in hits[0].message

    def test_async_is_checked(self):
        src = "async def f():\n    return 1\n"
        assert len(run_rule("fn-length", src, max_function_lines=1)) == 1

    def test_docstring_excluded(self):
        src = 'def f():\n    """a\n    b\n    c\n    """\n    return 1\n'
        assert run_rule("fn-length", src, max_function_lines=2) == []

    def test_non_string_first_expression_is_not_a_docstring(self):
        src = "def f():\n    42\n    return 1\n"
        assert len(run_rule("fn-length", src, max_function_lines=2)) == 1

    def test_nested_function_reported_separately(self):
        src = """
        def outer():
            def inner():
                a = 1
                b = 2
                return a + b
            return inner
        """
        hits = run_rule("fn-length", src, max_function_lines=4)
        assert [h.message.split("'")[1] for h in hits] == ["outer"]

    def test_methods_are_checked(self):
        src = "class C:\n    def m(self):\n        a = 1\n        return a\n"
        assert len(run_rule("fn-length", src, max_function_lines=2)) == 1

    def test_decorators_are_not_counted(self):
        src = "@decorator\n@other\ndef f():\n    return 1\n"
        assert run_rule("fn-length", src, max_function_lines=2) == []


# --------------------------------------------------------------- assertions
class TestAssertions:
    FOUR = "def f(a):\n    b = a\n    c = b\n    d = c\n    return d\n"

    def test_flagged_when_non_trivial_and_unasserted(self):
        assert len(run_rule("assertions", self.FOUR)) == 1

    def test_three_statements_below_floor(self):
        src = "def f(a):\n    b = a\n    c = b\n    return c\n"
        assert run_rule("assertions", src) == []

    def test_floor_is_configurable(self):
        src = "def f(a):\n    b = a\n    return b\n"
        assert len(run_rule("assertions", src, assertion_min_statements=2)) == 1

    def test_zero_minimum_disables_rule(self):
        assert run_rule("assertions", self.FOUR, min_assertions=0) == []

    def test_one_assert_is_not_enough_for_two(self):
        src = "def f(a):\n    assert a\n    b = a\n    c = b\n    return c\n"
        assert len(run_rule("assertions", src)) == 1

    def test_two_asserts_satisfy(self):
        src = "def f(a):\n    assert a\n    assert a > 0\n    b = a\n    return b\n"
        assert run_rule("assertions", src) == []

    def test_dunder_exempt(self):
        src = "class C:\n    def __init__(self):\n        a = 1\n        b = a\n        c = b\n        self.c = c\n"
        assert run_rule("assertions", src) == []

    @pytest.mark.parametrize(
        "decorator",
        [
            "property",
            "functools.cached_property",
            "abstractmethod",
            "abc.abstractmethod",
            "typing.overload",
        ],
    )
    def test_decorator_exempt(self, decorator):
        src = f"class C:\n    @{decorator}\n    def m(self):\n        a = 1\n        b = a\n        c = b\n        return c\n"
        assert run_rule("assertions", src) == []

    def test_called_decorator_resolved(self):
        src = "class C:\n    @property()\n    def m(self):\n        a = 1\n        b = a\n        c = b\n        return c\n"
        assert run_rule("assertions", src) == []

    def test_unrelated_decorator_not_exempt(self):
        src = "@cache\ndef f(a):\n    b = a\n    c = b\n    d = c\n    return d\n"
        assert len(run_rule("assertions", src)) == 1

    def test_nested_asserts_do_not_count_for_outer(self):
        src = """
        def outer(a):
            x = a
            y = x
            def inner(v):
                assert v
                assert v > 0
                return v
            return inner(y)
        """
        hits = run_rule("assertions", src)
        assert [h.message.split("'")[1] for h in hits] == ["outer"]

    def test_async_checked(self):
        src = "async def f(a):\n    b = a\n    c = b\n    d = c\n    return d\n"
        assert len(run_rule("assertions", src)) == 1

    def test_docstring_and_pass_do_not_count_as_statements(self):
        src = 'def f(a):\n    """doc"""\n    pass\n    pass\n    b = a\n    return b\n'
        assert run_rule("assertions", src) == []

    def test_known_false_positive_boilerplate_assert_satisfies_rule(self):
        # The proxy measures *count*, not usefulness: two vacuous asserts pass.
        src = "def f(a):\n    assert True\n    assert a is a\n    b = a\n    return b\n"
        assert run_rule("assertions", src) == []


# -------------------------------------------------------------- global-state
class TestGlobalState:
    def test_message_lists_names(self):
        hits = run_rule("global-state", "def f():\n    global a, b\n    a = b = 1\n")
        assert len(hits) == 1
        assert "a, b" in hits[0].message

    def test_nonlocal(self):
        src = "def f():\n    n = 0\n    def g():\n        nonlocal n\n        n = 1\n    return g\n"
        assert len(run_rule("global-state", src)) == 1

    def test_module_level_assignment_fine(self):
        assert run_rule("global-state", "x = 1\n") == []

    def test_global_at_module_level_flagged(self):
        # Legal but pointless Python; still a global statement.
        assert len(run_rule("global-state", "global x\nx = 1\n")) == 1

    def test_global_in_class_method(self):
        src = "class C:\n    def m(self):\n        global z\n        z = 1\n"
        assert len(run_rule("global-state", src)) == 1


# ----------------------------------------------------------- metaprogramming
class TestMetaprogramming:
    @pytest.mark.parametrize(
        "call",
        [
            "eval('1')",
            "exec('x=1')",
            "compile('1', 'f', 'eval')",
            "__import__('os')",
            "globals()",
            "locals()",
            "setattr(o, 'a', 1)",
            "delattr(o, 'a')",
        ],
    )
    def test_each_builtin_flagged(self, call):
        hits = run_rule("metaprogramming", f"{call}\n")
        assert len(hits) == 1
        assert hits[0].severity is Severity.ERROR

    @pytest.mark.parametrize(
        "call", ["re.compile('x')", "obj.eval()", "mod.setattr(1)", "getattr(o, 'a')"]
    )
    def test_attribute_calls_and_getattr_not_flagged(self, call):
        assert run_rule("metaprogramming", f"{call}\n") == []

    def test_dict_access_is_warning(self):
        hits = run_rule("metaprogramming", "x = obj.__dict__\n")
        assert [h.severity for h in hits] == [Severity.WARNING]

    def test_custom_metaclass_is_warning(self):
        hits = run_rule("metaprogramming", "class A(metaclass=M):\n    pass\n")
        assert [h.severity for h in hits] == [Severity.WARNING]

    def test_metaclass_type_ignored(self):
        assert run_rule("metaprogramming", "class A(metaclass=type):\n    pass\n") == []

    def test_other_class_keywords_ignored(self):
        assert run_rule("metaprogramming", "class A(Base, flag=True):\n    pass\n") == []

    def test_nested_call_found(self):
        hits = run_rule("metaprogramming", "def f(x):\n    return str(eval(x))\n")
        assert len(hits) == 1

    def test_known_false_positive_local_function_named_compile(self):
        src = "def compile(x):\n    return x\n\ncompile(1)\n"
        assert len(run_rule("metaprogramming", src)) == 1

    def test_known_false_negative_aliased_builtin(self):
        src = "run = eval\nrun('1')\n"
        assert run_rule("metaprogramming", src) == []


# ------------------------------------------------------------- path-encoding
class TestPathEncoding:
    def test_missing_encoding_both_methods(self):
        assert len(run_rule("path-encoding", "p.read_text()\np.write_text('x')\n")) == 2

    def test_keyword_encoding_ok(self):
        assert run_rule("path-encoding", "p.read_text(encoding='utf-8')\n") == []

    def test_positional_encoding_ok(self):
        assert run_rule("path-encoding", "p.read_text('utf-8')\np.write_text('x', 'utf-8')\n") == []

    def test_write_text_data_only_is_not_an_encoding(self):
        assert len(run_rule("path-encoding", "p.write_text('data')\n")) == 1

    def test_kwargs_and_starred_given_benefit_of_doubt(self):
        assert run_rule("path-encoding", "p.read_text(**kw)\np.write_text(*args)\n") == []

    def test_other_keywords_do_not_count(self):
        assert len(run_rule("path-encoding", "p.read_text(errors='ignore')\n")) == 1

    def test_chained_receiver(self):
        assert len(run_rule("path-encoding", "Path('a').joinpath('b').read_text()\n")) == 1

    def test_bare_function_named_read_text_ignored(self):
        assert run_rule("path-encoding", "read_text()\n") == []

    def test_known_false_positive_any_receiver(self):
        # No type information: a non-Path object with a read_text method is flagged too.
        assert len(run_rule("path-encoding", "reader.read_text()\n")) == 1

    def test_read_bytes_ignored(self):
        assert run_rule("path-encoding", "p.read_bytes()\n") == []


# ------------------------------------------------------------------- os-path
class TestOsPath:
    @pytest.mark.parametrize(
        "line",
        [
            "import os.path",
            "from os.path import join",
            "from os import path",
            "from os import getcwd, path",
        ],
    )
    def test_import_forms(self, line):
        assert len(run_rule("os-path", f"{line}\n")) == 1

    def test_plain_os_import_fine(self):
        assert run_rule("os-path", "import os\nos.getcwd()\n") == []

    def test_attribute_use_after_import(self):
        assert len(run_rule("os-path", "import os\nos.path.join('a')\n")) == 1

    def test_aliased_os(self):
        assert len(run_rule("os-path", "import os as o\no.path.join('a')\n")) == 1

    def test_other_module_with_path_attribute_fine(self):
        assert run_rule("os-path", "import sys\nsys.path.append('x')\n") == []

    def test_relative_import_named_os_ignored(self):
        assert run_rule("os-path", "from .os import path\n") == []

    def test_each_attribute_use_counts(self):
        src = "import os\nos.path.join('a')\nos.path.exists('b')\n"
        assert len(run_rule("os-path", src)) == 2

    def test_known_false_negative_name_without_import(self):
        assert run_rule("os-path", "os.path.join('a')\n") == []

    def test_known_false_negative_from_os_import_path_usage(self):
        # The import is flagged once; later `path.join` calls are not tracked.
        hits = run_rule("os-path", "from os import path\npath.join('a')\npath.exists('b')\n")
        assert len(hits) == 1


# ----------------------------------------------------------- relative-import
class TestRelativeImport:
    @pytest.mark.parametrize(
        "line", ["from . import a", "from .m import a", "from ..m import a", "from ... import a"]
    )
    def test_flagged(self, line):
        assert len(run_rule("relative-import", f"{line}\n")) == 1

    def test_message_includes_target_and_names(self):
        hits = run_rule("relative-import", "from ..pkg import a, b\n")
        assert "..pkg" in hits[0].message and "a, b" in hits[0].message

    def test_absolute_fine(self):
        assert run_rule("relative-import", "from pkg import a\nimport pkg.sub\n") == []

    def test_import_inside_function_flagged(self):
        assert len(run_rule("relative-import", "def f():\n    from . import a\n")) == 1


# ------------------------------------------------------------- reexport-all
class TestReexportAll:
    @pytest.mark.parametrize(
        "line",
        [
            '__all__ = ["a"]',
            '__all__ += ["a"]',
            "__all__: list[str] = []",
            '__all__.append("a")',
            '__all__.extend(["a"])',
            '__all__.insert(0, "a")',
        ],
    )
    def test_module_level_forms(self, line):
        assert len(run_rule("reexport-all", f"{line}\n")) == 1

    def test_function_and_class_scope_ignored(self):
        src = "def f():\n    __all__ = []\n\nclass C:\n    __all__ = []\n"
        assert run_rule("reexport-all", src) == []

    def test_conditional_module_level_still_flagged(self):
        src = "if True:\n    __all__ = ['a']\n"
        assert len(run_rule("reexport-all", src)) == 1

    def test_unrelated_name_fine(self):
        assert run_rule("reexport-all", "__version__ = '1'\nall_things = []\n") == []

    def test_non_mutator_method_fine(self):
        assert run_rule("reexport-all", "__all__.copy()\n") == []

    def test_tuple_target_known_false_negative(self):
        assert run_rule("reexport-all", "__all__, other = [], 1\n") == []


# ---------------------------------------------------------- try-control-flow
class TestTryControlFlow:
    def test_bare_except_not_flagged(self):
        src = "try:\n    x = d['a']\nexcept:\n    x = 0\n"
        assert run_rule("try-control-flow", src) == []

    def test_key_error_needs_a_subscript_in_body(self):
        src = "try:\n    x = fetch()\nexcept KeyError:\n    x = 0\n"
        assert run_rule("try-control-flow", src) == []

    def test_attribute_error_needs_an_attribute_in_body(self):
        src = "try:\n    x = 1 / y\nexcept AttributeError:\n    x = 0\n"
        assert run_rule("try-control-flow", src) == []

    def test_long_body_not_flagged(self):
        src = "try:\n    a = 1\n    b = 2\n    c = 3\n    x = d['k']\nexcept KeyError:\n    x = 0\n"
        assert run_rule("try-control-flow", src) == []

    def test_body_limit_configurable(self):
        src = "try:\n    a = 1\n    b = 2\n    c = 3\n    x = d['k']\nexcept KeyError:\n    x = 0\n"
        assert len(run_rule("try-control-flow", src, try_max_body_statements=4)) == 1

    def test_reraise_with_context_allowed(self):
        src = "try:\n    x = d['k']\nexcept KeyError:\n    raise\n"
        assert run_rule("try-control-flow", src) == []

    def test_raise_nested_in_handler_branch_allowed(self):
        src = "try:\n    x = d['k']\nexcept KeyError:\n    if strict:\n        raise\n    x = 0\n"
        assert run_rule("try-control-flow", src) == []

    def test_tuple_flags_once(self):
        src = "try:\n    x = d['k']\nexcept (KeyError, IndexError):\n    x = 0\n"
        assert len(run_rule("try-control-flow", src)) == 1

    def test_index_error_with_subscript(self):
        src = "try:\n    x = xs[0]\nexcept IndexError:\n    x = 0\n"
        assert len(run_rule("try-control-flow", src)) == 1

    def test_unrelated_exception_not_flagged(self):
        src = "try:\n    x = d['k']\nexcept ValueError:\n    x = 0\n"
        assert run_rule("try-control-flow", src) == []

    def test_second_handler_checked(self):
        src = "try:\n    x = d['k']\nexcept ValueError:\n    x = 1\nexcept KeyError:\n    x = 0\n"
        assert len(run_rule("try-control-flow", src)) == 1

    def test_nested_try_flagged_separately(self):
        src = (
            "def f(d):\n    try:\n        try:\n            x = d['a']\n        except KeyError:\n"
            "            x = 0\n    except OSError:\n        x = 1\n    return x\n"
        )
        assert len(run_rule("try-control-flow", src)) == 1

    def test_known_false_positive_method_call_attribute_in_body(self):
        # `obj.method()` is an Attribute node, so an AttributeError raised *inside*
        # method() is indistinguishable from a missing attribute here.
        src = "try:\n    x = obj.method()\nexcept AttributeError:\n    x = 0\n"
        assert len(run_rule("try-control-flow", src)) == 1

    def test_known_false_negative_qualified_exception_name(self):
        src = "try:\n    x = d['k']\nexcept builtins.KeyError:\n    x = 0\n"
        assert run_rule("try-control-flow", src) == []


# ------------------------------------------------------------------ protocol
class TestProtocol:
    def test_from_import(self):
        assert (
            len(run_rule("protocol", "from typing import Protocol\nclass A(Protocol):\n    pass\n"))
            == 1
        )

    def test_generic_protocol(self):
        src = "from typing import Protocol, TypeVar\nT = TypeVar('T')\nclass A(Protocol[T]):\n    pass\n"
        assert len(run_rule("protocol", src)) == 1

    def test_alias_import(self):
        src = "from typing import Protocol as P\nclass A(P):\n    pass\n"
        assert len(run_rule("protocol", src)) == 1

    def test_module_alias(self):
        assert (
            len(run_rule("protocol", "import typing as t\nclass A(t.Protocol):\n    pass\n")) == 1
        )

    def test_typing_extensions(self):
        src = "from typing_extensions import Protocol\nclass A(Protocol):\n    pass\n"
        assert len(run_rule("protocol", src)) == 1

    def test_runtime_checkable_still_flagged(self):
        src = "from typing import Protocol, runtime_checkable\n@runtime_checkable\nclass A(Protocol):\n    pass\n"
        assert len(run_rule("protocol", src)) == 1

    def test_importing_protocol_alone_is_not_flagged(self):
        assert run_rule("protocol", "from typing import Protocol\n") == []

    def test_abc_fine(self):
        assert run_rule("protocol", "from abc import ABC\nclass A(ABC):\n    pass\n") == []

    def test_locally_defined_protocol_name_fine(self):
        assert (
            run_rule("protocol", "class Protocol:\n    pass\nclass A(Protocol):\n    pass\n") == []
        )

    def test_other_module_protocol_fine(self):
        assert (
            run_rule("protocol", "from mylib import Protocol\nclass A(Protocol):\n    pass\n") == []
        )

    def test_implementing_a_protocol_subclass_is_not_flagged(self):
        src = "from typing import Protocol\nclass A(Protocol):\n    pass\nclass B(A):\n    pass\n"
        assert len(run_rule("protocol", src)) == 1

    def test_known_false_negative_alias_assignment(self):
        src = "from typing import Protocol\nP = Protocol\nclass A(P):\n    pass\n"
        assert run_rule("protocol", src) == []


# ------------------------------------------------------------------ if-chain
class TestIfChain:
    def chain(self, tests, subject="cmd"):
        lines = []
        for i, test in enumerate(tests):
            keyword = "if" if i == 0 else "elif"
            lines.append(f"{keyword} {test.format(s=subject)}:\n    x = {i}\n")
        return "".join(lines)

    def test_three_equality_branches_flagged(self):
        src = self.chain(["{s} == 'a'", "{s} == 'b'", "{s} == 'c'"])
        assert len(run_rule("if-chain", src)) == 1

    def test_two_branches_below_threshold(self):
        assert run_rule("if-chain", self.chain(["{s} == 'a'", "{s} == 'b'"])) == []

    def test_threshold_configurable(self):
        src = self.chain(["{s} == 'a'", "{s} == 'b'"])
        assert len(run_rule("if-chain", src, if_chain_min_branches=2)) == 1

    def test_reversed_operands(self):
        src = self.chain(["'a' == {s}", "{s} == 'b'", "'c' == {s}"])
        assert len(run_rule("if-chain", src)) == 1

    def test_in_tuple_counts(self):
        src = self.chain(["{s} in ('a', 'b')", "{s} == 'c'", "{s} in ['d']"])
        assert len(run_rule("if-chain", src)) == 1

    def test_or_of_equalities_is_one_branch(self):
        src = self.chain(["{s} == 'a' or {s} == 'b'", "{s} == 'c'", "{s} == 'd'"])
        assert len(run_rule("if-chain", src)) == 1

    def test_or_over_different_subjects_breaks_chain(self):
        src = self.chain(["{s} == 'a' or other == 'b'", "{s} == 'c'", "{s} == 'd'"])
        assert run_rule("if-chain", src) == []

    def test_mixed_subjects_not_flagged(self):
        src = "if a == 1:\n    x = 1\nelif b == 2:\n    x = 2\nelif a == 3:\n    x = 3\n"
        assert run_rule("if-chain", src) == []

    def test_range_comparisons_not_flagged(self):
        src = "if n < 1:\n    x = 1\nelif n < 5:\n    x = 2\nelif n < 9:\n    x = 3\n"
        assert run_rule("if-chain", src) == []

    def test_attribute_subject(self):
        src = self.chain(["{s} == 1", "{s} == 2", "{s} == 3"], subject="self.mode")
        assert len(run_rule("if-chain", src)) == 1

    def test_long_chain_reported_once(self):
        src = self.chain([f"{{s}} == {i}" for i in range(6)])
        assert len(run_rule("if-chain", src)) == 1

    def test_comparing_two_non_literals_not_flagged(self):
        src = self.chain(["{s} == other", "{s} == third", "{s} == fourth"])
        assert run_rule("if-chain", src) == []

    def test_not_in_not_flagged(self):
        src = self.chain(["{s} not in (1,)", "{s} not in (2,)", "{s} not in (3,)"])
        assert run_rule("if-chain", src) == []

    def test_chain_nested_in_a_branch_is_reported_separately(self):
        inner = "        if k == 1:\n            y = 1\n        elif k == 2:\n            y = 2\n        elif k == 3:\n            y = 3\n"
        src = (
            "if a == 1:\n    x = 1\nelif a == 2:\n    x = 2\nelif a == 3:\n    x = 3\nelse:\n    if True:\n"
            + inner
        )
        assert len(run_rule("if-chain", src)) == 1

    def test_is_example_only(self):
        from pystandards.registry import all_rules

        rule = next(r for r in all_rules() if r.code == "if-chain")
        assert rule.original_rule is None
        assert rule.origin.value == "example-only"

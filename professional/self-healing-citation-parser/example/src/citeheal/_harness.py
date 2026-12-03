"""Runs inside the sandbox subprocess. Reads JSON on stdin, writes one RESULT: line.

Only the standard library is imported, because this file is run as a script with
``python -I`` and must not depend on the package being importable.
"""

import builtins
import json
import sys

ALLOWED = ("re", "typing")
SAFE_NAMES = [
    "abs",
    "all",
    "any",
    "bool",
    "dict",
    "enumerate",
    "filter",
    "float",
    "int",
    "isinstance",
    "len",
    "list",
    "map",
    "max",
    "min",
    "range",
    "repr",
    "reversed",
    "set",
    "sorted",
    "str",
    "sum",
    "tuple",
    "zip",
    "Exception",
    "ValueError",
    "KeyError",
    "IndexError",
    "TypeError",
    "AttributeError",
    "StopIteration",
]


def guarded_import(name, globals=None, locals=None, fromlist=(), level=0):
    if level or name.split(".")[0] not in ALLOWED:
        raise ImportError(f"import of {name!r} is not allowed in the sandbox")
    return builtins.__import__(name, globals, locals, fromlist, level)


def apply_limits(cpu_seconds):
    if sys.platform == "win32":
        return
    import resource

    resource.setrlimit(resource.RLIMIT_CPU, (cpu_seconds, cpu_seconds))
    resource.setrlimit(resource.RLIMIT_FSIZE, (0, 0))


def main():
    request = json.loads(sys.stdin.read())
    apply_limits(request["cpu_seconds"])
    import re  # noqa: F401  (pre-import so the guarded import hits the cache)
    import typing  # noqa: F401

    safe = {name: getattr(builtins, name) for name in SAFE_NAMES}
    safe["__import__"] = guarded_import
    safe["__build_class__"] = builtins.__build_class__
    namespace = {"__builtins__": safe, "__name__": "candidate"}
    # The harness is the sandbox: running the candidate here is its whole job.
    exec(compile(request["code"], "<candidate>", "exec"), namespace)  # noqa: S102
    outputs = [namespace["parse"](block) for block in request["blocks"]]
    result = {"name": namespace.get("NAME"), "outputs": outputs}
    sys.stdout.write("RESULT:" + json.dumps(result) + "\n")


if __name__ == "__main__":
    main()

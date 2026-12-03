# pystandards (example)

A small, from-scratch checker that turns a prose Python style guide into mechanical checks, built on the standard-library `ast` module. It is a generic reimplementation written to explain the technique, not a copy of any production tool.

Requires Python 3.10 or later. No runtime dependencies.

## Run it

```bash
uv run pystandards path/to/code            # text output
uv run pystandards src --format json       # machine-readable
uv run pystandards --list-rules            # rules, severity and origin
uv run pytest                              # tests
```

## Rules

Rules marked "original" mirror a rule in the project this example explains. `if-chain` is an example-only addition.

| Code | Checks | Origin |
| --- | --- | --- |
| `fn-length` | function longer than a limit (docstring excluded) | original rule 4 |
| `assertions` | too few `assert` statements in a non-trivial function | original rule 5 |
| `global-state` | `global` / `nonlocal` | original rule 6 |
| `metaprogramming` | `eval`, `exec`, `compile`, `setattr` and similar builtins | original rule 8 |
| `path-encoding` | `read_text` / `write_text` without an encoding | original rule 11 |
| `os-path` | `os.path` imports and attribute use | original rule 12 |
| `relative-import` | `from . import x` | original rule 13 |
| `reexport-all` | module-level `__all__` | original rule 14 |
| `try-control-flow` | `except KeyError/IndexError/AttributeError` as a presence test | original rule 15 |
| `protocol` | `typing.Protocol` subclasses | original rule 16 |
| `if-chain` | if/elif chain on one subject (suggests `match`) | example-only |

## Configuration

`.pystandards.json` in the working directory, or `--config PATH`:

```json
{
  "select": ["fn-length", "os-path"],
  "ignore": ["assertions"],
  "exclude": ["**/migrations/**"],
  "fail_on": "error",
  "options": {"max_function_lines": 40}
}
```

Unknown keys, options and rule codes are errors. Test files are excluded by default, including when named explicitly on the command line.

Suppress one line with `# pystandards: ignore` or `# pystandards: ignore[rule-a,rule-b]`.

This project's own `.pystandards.json` ignores `assertions`, because that rule's "minimum N asserts" proxy flagged 35 of the package's 75 functions; every other rule runs clean over `src/`.

## Exit codes

| Code | Meaning |
| --- | --- |
| 0 | nothing at or above `fail_on` |
| 1 | at least one violation at or above `fail_on` |
| 2 | tool failure: bad config, missing path, unparseable file |

## Limits

These are heuristics over syntax. They cannot see types, so `x.read_text()` is flagged whatever `x` is, and they cannot judge intent, so rules such as "keep variables close to their use" are out of reach. See the project deep dive for the full list.

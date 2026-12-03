---
layout: deep-dive
title: "Turning coding standards into mechanical checks: deep dive"
parent: python-standards-checker
media: python-standards-checker
---

{% include video.html name="internals" %}

## Context and constraints

Throughout, **"the original"** means the checker I shipped in a private repository, and **"this reimplementation"** means the example code in this repo, written from scratch for the portfolio. I read the original's source and git history to write this page. I did not run it, so every claim about its behaviour below is labelled as read, not run.

The history, by commit and date:

- `3cc5f51343` (2026-01-02): the initial checker, with rules 4, 5, 6 and 8.
- `572aab70ab` (2026-01-22): rules 11 to 16.
- `54669897d8` (2026-01-26): test files excluded, and config auto-discovery from the working directory.

The constraints that shaped the design:

- **Cheap to run on every edit.** The checker is called from an editor hook once per changed file, so it has to start fast and depend on nothing heavy.
- **Rules must be defensible.** A rule that fires on correct code teaches people to ignore the tool. Each rule needs a reason a reviewer would accept.
- **A clear contract for automation.** Pre-commit, CI and an agent hook only read an exit code, so the codes have to mean something precise.
- **Honesty about scope.** Plenty of a style guide is not checkable. The tool should say so rather than pretend.

## Design decisions

### Which rules, and why prose is the wrong place for them

A standard written as prose has no failing test. Nobody notices when it drifts until a review finds a violation, and the reviewer pays for that discovery with attention. The rules worth automating are the ones where a machine can answer a yes or no question about syntax.

| Rule | Code | Source | Checkable form |
| --- | --- | --- | --- |
| 4 | `fn-length` | original | counted lines of a function body above a limit |
| 5 | `assertions` | original | fewer than N `assert` statements in a function |
| 6 | `global-state` | original | `global` and `nonlocal` statements |
| 8 | `metaprogramming` | original | calls to `eval`, `exec` and similar builtins |
| 11 | `path-encoding` | original | `read_text` or `write_text` without an encoding |
| 12 | `os-path` | original | use of `os.path` instead of `pathlib` |
| 13 | `relative-import` | original | `from . import x` |
| 14 | `reexport-all` | original | `__all__` used to re-export |
| 15 | `try-control-flow` | original | `try`/`except` used as control flow |
| 16 | `protocol` | original | `Protocol` classes |
| n/a | `if-chain` | **example-only** | long `if`/`elif` chains on one subject |

The numbers are the original's. In the original, rules 4, 5, 6, 8 and 11 to 16 were implemented. A second family of rules inspired by safety-critical coding guidelines (numbered 1, 2, 3, 7, 9 and 10 in the original's design) was planned and never implemented. The original's command-line `--rules` filter only knew rules 4, 5, 6 and 8 (read, not run).

### A base class, an explicit registry and a metadata check

Each rule is a `Rule` subclass that names its code, summary, origin and a `Finder`, which is an `ast.NodeVisitor`. A rule that forgets any of those is rejected when the class is defined, not when it first runs:

```python
class Rule(ABC):
    code: ClassVar[str]
    summary: ClassVar[str]
    origin: ClassVar[Origin]
    finder: ClassVar[type[Finder]]

    def __init_subclass__(cls, **kwargs: object) -> None:
        super().__init_subclass__(**kwargs)
        missing = [
            name for name in ("code", "summary", "origin", "finder") if not hasattr(cls, name)
        ]
        if missing:
            raise TypeError(f"{cls.__name__} must define: {', '.join(missing)}")
```

The registry lists the rules explicitly. It does not discover them by scanning a package, so importing the registry has no side effects and the full set of rules can be read in one place. Tests assert that there are eleven, that ten carry an original rule number, and that exactly one is example-only.

### One rule, end to end

Here is `path-encoding`. A visitor looks at every call. If the function is an attribute named `read_text` or `write_text`, it checks whether an encoding was supplied:

```python
class EncodingFinder(Finder):
    def visit_Call(self, node: ast.Call) -> None:
        match node.func:
            case ast.Attribute(attr=("read_text" | "write_text") as method):
                if not _has_encoding(node, _ENCODING_POSITION[method]):
                    self.flag(
                        node, f"{method}() without encoding=; the default is platform-dependent"
                    )
        self.generic_visit(node)
```

`match` on the node's shape replaces a chain of `isinstance` and attribute checks, and the call to `generic_visit` keeps the walk going so nested calls are still seen. Notice what the rule cannot do: it has no idea what the receiver is.

### Violation, config and output

A `Violation` is a frozen dataclass: path, line, column, rule code, message and severity. A `Report` groups them by file and renders either text or JSON. Output is sorted by position and then rule, so two runs over the same input are byte-identical, which matters when a CI job diffs output or a hook caches it.

Config is a strict JSON file. I chose JSON over TOML because the standard library's TOML reader needs Python 3.11 and I wanted 3.10 to work. The keys are `select`, `ignore`, `exclude`, `fail_on` and a small `options` object. Anything unknown is an error:

```json
{
  "select": ["fn-length", "os-path"],
  "ignore": ["assertions"],
  "exclude": ["**/migrations/**"],
  "fail_on": "error",
  "options": {"max_function_lines": 40}
}
```

A config typo such as `"ignroe"` is rejected with a message, because the alternative is a rule that quietly stops running.

### Exit codes are the contract

```python
def exit_code(report: Report, config: Config) -> int:
    if report.errors:
        return EXIT_USAGE
    threshold = config.fail_on.rank
    if any(v.severity.rank >= threshold for v in report.violations):
        return EXIT_VIOLATIONS
    return EXIT_OK
```

`0` means clean, `1` means a violation at or above `fail_on`, and `2` means the tool failed: a bad config, a missing path or a file that does not parse. A tool failure outranks violations, because a checker that could not read a file has not checked it. In the original, I read that a syntax error with no other violations exited `0` (read, not run). That is a pass for a file nobody examined.

### Excluding test files, including the ones named explicitly

<div class="callout callout-story"><strong>The exclusion that only worked for directories</strong><p>The original's first version applied its exclude patterns while walking a directory. The agent's post-edit hook, though, passes a single file path. A test file handed over by name skipped the filter, so the checker held test code to production rules. Commit <code>54669897d8</code> (2026-01-26) fixed <code>analyze_paths()</code> so it applies the exclude patterns to individual files, and in the same commit added auto-discovery of the config file from the working directory. The lesson is that a tool has to be tested the way it is actually called. The reimplementation has a regression test named for this case.</p></div>

In this reimplementation the filter runs over every collected file, whether it came from a directory or the command line:

```python
def collect_files(paths: Iterable[Path], config: Config) -> list[Path]:
    files: list[Path] = []
    for path in paths:
        if path.is_dir():
            for candidate in sorted(path.rglob("*.py")):
                if SKIP_DIRS.intersection(candidate.relative_to(path).parts):
                    continue
                files.append(candidate)
        else:
            files.append(path)
    unique = dict.fromkeys(files)
    return [f for f in unique if not is_excluded(f, config.exclude)]
```

Patterns such as `**/test_*.py` need a glob where `**` means any number of directories. `PurePath.match` treats `**` differently before Python 3.13, so I wrote a small glob-to-regex translator and tested it with a parametrised table.

### Suppression that only reads real comments

`# pystandards: ignore` silences every rule on a line, and `# pystandards: ignore[rule-a, rule-b]` silences named ones. I find the markers with `tokenize`, not a regex over the line, so the same text inside a string literal is not mistaken for a comment. There is a test for exactly that.

### Integration: pre-commit, CI and an agent hook

Any of these only needs the exit code. In the original, the pre-commit hook is present but commented out, with the note "TEMPORARILY DISABLED - Moved to Claude Code PostToolUse hook for faster feedback" (read, not run). The reasoning holds up: a pre-commit hook tells you about a violation minutes after you wrote it, and a post-edit hook tells the agent immediately, while the code is still in its context. CI is the backstop that does not depend on anyone's local setup.

## Testing strategy

The reimplementation has 263 tests, run serially with `uv run pytest` on Python 3.13 and on Python 3.10 (measured on the example). By file: 131 rule edge cases, 39 analyser, 26 config, 24 CLI, 24 fixtures, 16 for models and registry, and 3 dogfood tests.

- **Fixtures per rule.** Each rule has a file in `tests/fixtures/` with the code it must flag and the code it must leave alone. The fixture tests assert exact line numbers, so a rule that starts firing one line away fails.
- **Edge cases.** Decorators, nested functions, starred arguments, `**kwargs`, async functions and positional versus keyword encodings each have a test.
- **Known limits, written down.** Tests named `*_known_false_*` assert the wrong answer on purpose, so the limit is recorded, and fixing it later turns a test red and prompts someone to update the page.
- **The real entry point.** A test runs `python -m pystandards` as a subprocess and checks the exit code and output, since a mocked call tells you nothing about the packaging.
- **Dogfooding.** The checker runs over its own source.

<div class="callout callout-story"><strong>The checker's first verdict on itself (this reimplementation)</strong><p>The first run of the default rule set over the package's own source gave 35 violations in 22 files, every one from <code>assertions</code>. The package has 75 functions, so the rule flagged just under half of them. I did not add vacuous <code>assert isinstance(...)</code> lines to make it pass. Reading the original, that is what rule 5 pushed people towards: boilerplate assertions that satisfy a counter and protect nothing. Instead the project's own <code>.pystandards.json</code> ignores <code>assertions</code>, a dogfood test asserts that it is the only rule that fires on defaults, and every other rule is clean. The reimplementation's version of the rule is less blunt than the original's, with a statement-count floor and decorator exemptions, and it is still too crude to apply to every function. These counts are from the example, not the original.</p></div>

## Performance

I did not benchmark the checker, so I have no timings to quote. The design keeps the cost low: one parse per file, one walk per active rule, no network and no third-party imports. A rule that needs a second pass over the tree would be the first thing to measure if it ever felt slow.

## Limitations

These are heuristics over syntax. They are wrong in both directions, and the lists below are the ones I found.

**False positives**

- `reader.read_text()` is flagged whatever `reader` is, because there is no type information. A feed reader class with a `read_text` method triggers `path-encoding`. The escape hatch is a suppression comment on that line.
- In the original, rule 11 only looks for the keyword `encoding`, so `path.read_text("utf-8")` passes the encoding positionally and is still flagged (read, not run). This reimplementation accepts a positional encoding.
- In the original, rule 15 is blunter than the written standard it came from. The standard allows exceptions at error boundaries and when adding context before re-raising, and the rule does not (read, not run). This reimplementation lets a handler that raises through.
- In the original, rule 16 flags every `Protocol`. The standard says to prefer an abstract base class but allows `Protocol` where structural typing avoids a circular import (read, not run). This reimplementation flags the class, not the import, and the suppression comment covers the allowed case.
- In the original, rule 8 matches called names including attribute names, so `re.compile` could match (read, not run). This reimplementation matches only the bare builtin name. That trades one false positive for one false negative: a local function called `compile` is flagged, and a method that wraps `eval` is not.
- The `assertions` proxy, as the dogfood story shows.

**False negatives**

- In the original, rule 12 flags imports only, so `import os` followed by `os.path.join(...)` passes (read, not run). This reimplementation also flags attribute use.
- Any rule keyed on a name can be defeated by an alias. `from os import path as p` followed by `p.join` needs data-flow analysis, not a visitor.

**Not mechanically checkable.** The original's written standard also contained rules that no syntax check can answer. I left them out of both versions rather than fake a check:

- keep variables close to where they are used
- no single-use destructuring
- defaults only if at least 95% of callers want them
- properties must be O(1)
- no side effects at import time

Some of these could be approximated, for example a distance in lines between assignment and first use. An approximation would be wrong often enough to cost more attention than it saves, so these stay with the reviewer. The aim is to free the reviewer for these, not to replace them.

## What I'd do next

- Add type-aware checks using a type checker's output, which would remove the `read_text` false positive.
- Report fixes, not only findings: for `path-encoding`, a suggested edit that adds `encoding="utf-8"`.
- Support a baseline file, so a team adopting the checker can fail only on new violations in an existing codebase.
- Track each rule's suppression rate. A rule people suppress often is a rule whose proxy is wrong, which is the signal that would have caught the `assertions` problem before I met it by hand.

---
layout: project
title: "Turning coding standards into mechanical checks"
track: "Platform & tooling"
summary: "An AST-based checker that turns the reviewable parts of a Python style guide into rules, so reviewers and agents spend their attention on judgement."
tags: [python, static-analysis, ast, code-review, ci, testing]
role: "Designed and built"
order: 9
media: python-standards-checker
---

{% include video.html name="overview" %}

## The problem

A coding standard written as prose drifts. People read it once, remember half of it and apply it unevenly. Reviewers then spend their attention on the checkable parts, such as a missing `encoding=` argument or a relative import, and have less left for the design questions that need a human. The same cost applies to an AI coding agent: every standard it has to re-read and re-verify by eye is context spent on mechanical work.

The aim of the original tool was to reduce that manual review burden, and the tokens spent on it, by codifying the patterns that can be checked without understanding intent.

## What I built

A Python command-line checker that parses source with the standard library's `ast` module and runs a set of rules over the tree. In the shipped tool:

1. **Rules from a written standard.** Ten rules were implemented: function length, a minimum number of assertions, global state, dynamic code execution, explicit text encodings, `os.path` imports, relative imports, `__all__` re-exports, try/except used as control flow, and `Protocol` classes.
2. **A planned second family.** A further set of rules inspired by safety-critical coding guidelines was designed but not implemented. I say so here because a design document is not a shipped check.
3. **Configuration and output.** A YAML config, a rule filter on the command line, and a clear pass or fail result.
4. **Integration.** A pre-commit hook was written, then switched off in favour of an agent post-edit hook that runs the checker on each file the agent changes, for faster feedback.
5. **A fix for a real gap.** Test files named explicitly on the command line were not being excluded, which is exactly how an editor hook calls the tool. That was fixed in January 2026.

## The reimplementation in this repo

The shipped code lives in a private repository, so the example here is a from-scratch reimplementation I wrote for this portfolio. It keeps the idea, not the code, and the deep dive labels each difference. In this reimplementation:

- Eleven rules sit behind one small base class and an explicit registry. Ten correspond to the original rules. One, `if-chain`, is example-only, and exists to show how the stated preference for `match`/`case` becomes checkable.
- Every rule is a visitor over the syntax tree and has fixtures: a file that should trigger it and a file that should not.
- A `Violation` is an immutable record, and a `Report` renders to text or JSON in a stable order.
- Config is strict JSON, and unknown keys, options and rule codes are errors, so a typo cannot silently disable a check.
- Exit codes are `0` clean, `1` violations at or above `fail_on`, and `2` for tool failure. A file that does not parse is a tool failure, and it outranks violations.
- Test files are excluded even when named explicitly, and `# pystandards: ignore[rule]` suppresses a single line.

## Outcome

The shipped checker covered the reviewable subset of the standard and was wired into the agent's edit loop. I have no measurement of how much review time or token use it saved, so I am not claiming one.

The reimplementation has no dependencies and passes 263 tests on Python 3.10 and 3.13. Run over its own source with every rule enabled, it flagged 35 of the package's 75 functions, all from the `assertions` rule. I ignored that rule in the project's config rather than pad functions with meaningless asserts. With that one rule off, the package is clean. These figures were measured on the example in this repo.

The main lesson is about what a mechanical check is for. It is a proxy for a standard, and a proxy can be wrong in both directions. The deep dive lists the false positives and false negatives I found, and the rules that cannot be checked at all.

## Skills demonstrated

- Static analysis with `ast.NodeVisitor` and structural pattern matching
- Turning a style guide into rules with an honest account of what each one cannot see
- Designing a strict, typo-resistant configuration and a stable exit-code contract
- Pre-commit, CI and agent-hook integration
- Fixture-driven tests, including tests that record known limits

## Links

- [Deep dive: rules, machinery and honest limits](deep-dive/)
- [Example code on GitHub](https://github.com/4xle/4xle.github.io/tree/main/professional/python-standards-checker/example)

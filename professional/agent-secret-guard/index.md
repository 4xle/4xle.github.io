---
layout: project
title: "Agent secret guard"
track: "Platform & tooling"
summary: "Three hook layers that keep API keys and passwords out of an AI coding agent's transcript: block, detect, then scrub at rest."
tags: [python, security, ai-agents, hooks, regex, testing]
role: "Designed and built"
order: 8
media: agent-secret-guard
---

{% include video.html name="overview" %}

## The problem

An AI coding agent works by running shell commands and reading files, and everything it sees goes into its context and is saved to a transcript on disk. Developer machines are full of secrets: `.env` files, tokens in environment variables, credentials in config. A single `cat .env` or `echo $API_TOKEN` copies a live credential into the model's context, the saved session log and anything that later reads that log. The agent rarely does this out of malice. It is usually being helpful while debugging.

Teams adopting coding agents needed a cheap, always-on safety net for these everyday accidents, one that would not get in the way of normal work.

## What I built

A layered defence wired into the agent runtime's hook points, in the shipped internal tooling:

1. **Guard (before a tool runs).** A `PreToolUse` hook that blocks Bash commands likely to print a secret, such as echoing a secret variable, dumping the environment or reading a dotenv file. It blocks by printing a JSON `{"decision":"block","reason":...}` object on stdout, and a permitted command prints nothing.
2. **Detector (after a tool runs).** A `PostToolUse` hook that scans tool output against format rules for common credential types, and tells the agent not to repeat what it matched.
3. **Scrubbers (at rest).** Two hooks rewrite the saved session log. A session-end hook scrubs the whole file. A stop hook, which fires after every assistant turn, scrubs incrementally: it processes only the lines added since a saved watermark. Each match is replaced by the first fifth of the value (at most four characters) followed by `[SCRUBBED:<name>]`.
4. **Rotation tooling.** Alongside the hooks, the same pull request also included secret-rotation tooling.

The pages also say plainly what this is not. It is heuristic defence in depth, not a security boundary.

## The reimplementation in this repo

The shipped code lives in a private repository, so the example here is a from-scratch reimplementation I wrote for this portfolio. It keeps the three-layer shape but makes different design choices, and the deep dive labels each difference. In this reimplementation:

- Each layer is a small CLI subcommand. The runtime pipes one JSON event to stdin and reads the exit code. Exit code 2 blocks a call and shows the reason to the model.
- The guard splits commands on shell operators and matches words with `shlex`, and also covers the file-read tool.
- The detector has 15 format rules, plus exact matches for the values of secret-named environment variables in raw, URL-quoted and base64 forms. Exact matches take priority, and UUIDs and git SHAs are allowlisted.
- Findings record a rule name and a position, never a copy of the secret, and redaction is the bare rule name.
- The transcript scrub decodes each JSONL line and redacts inside every string, so JSON-escaped values are caught and a line cannot be corrupted.
- Malformed input fails open (exit 1), so a bug in the guard cannot lock up a session.

## Outcome

The shipped hooks ran in my day-to-day agent setup, with the intent of closing off the accidental-leak path for everyday cases. I have no measurement of how many leaks they prevented. The reimplementation has no dependencies and passes 78 tests. A further 17 are recorded as expected failures (`xfail`), and each one documents a known limit: a bypass the heuristics do not catch. These figures were measured on the example in this repo. One hook call takes about 60 ms when run from a virtualenv.

The main lesson from the original was operational. A hook that silently fails is worse than no hook, because it gives false confidence. A hook file committed without its execute bit never ran. The reimplementation applies that lesson by testing the real entry point as a subprocess.

## Skills demonstrated

- Threat modelling and honest scoping of a security control
- Integrating with an agent runtime's lifecycle hooks
- Regex rule design, overlap resolution and false-positive control
- Safe file rewriting (atomic replace, mode preservation, byte-stable lines)
- Test design that tracks known limitations (strict expected-failure catalogue, in the reimplementation)

## Links

- [Deep dive: design, mechanism and threat model](deep-dive/)
- [Example code on GitHub](https://github.com/4xle/4xle.github.io/tree/main/professional/agent-secret-guard/example)

---
layout: deep-dive
title: "Agent secret guard: deep dive"
parent: agent-secret-guard
media: agent-secret-guard
---

{% include video.html name="internals" %}

## Context and constraints

Coding agents such as Claude Code let you attach external programs to fixed points in their lifecycle. Before a tool call, the runtime runs your hook. It writes one JSON event to the hook's stdin, describing the tool name, its input and, after the call, its response. Then it reads the hook's exit code and output. In the runtime I targeted, the contract was:

- **exit 0**: carry on. Stdout may hold a JSON object, for example extra context for the model.
- **exit 2**: a blocking error. For a pre-tool hook the call is refused, and stderr is shown to the model so it can choose another approach.
- **any other code**: a non-blocking error. It is logged, and the session continues.

The runtime also offers a structured JSON decision on stdout. The original guard used that: it printed `{"decision":"block","reason":...}` to block, and nothing to allow (see the second story below). The reimplementation in this repo uses the exit-code contract instead, because it is simpler to test from a subprocess.

Throughout, **"the original"** means the hooks I shipped in the private repository, and **"this reimplementation"** means the example code in this repo, which I wrote from scratch for the portfolio.

The constraints shaped everything else:

- **Latency.** The hook runs on every tool call, so it has to start fast and depend on nothing.
- **No new infrastructure.** No daemon, no proxy and no secrets broker. The hook installs by adding three lines to a settings file.
- **Low friction.** If the guard blocks legitimate work, people will turn it off. A guard that is switched off protects nothing.
- **Never make the leak worse.** Diagnostics, findings and warnings must never contain the secret they are describing.

## Design decisions

What shipped in the original was a Bash-only guard (four regexes), a post-tool scanner, a regex scrub over raw JSONL lines at session end, and a stop-hook scrub that runs after every turn and handles only the lines added since a saved watermark. The sections below mostly describe the reimplementation, and say where it differs.

### Three layers, because no single hook point is enough

Each hook point can only do part of the job:

- **Pre-tool** can prevent a leak, but it only sees the command, and shell is too expressive to judge reliably from text.
- **Post-tool** sees the real output. But in this runtime a post-tool hook cannot rewrite built-in tool output that is already in context. It can only add a message. You cannot un-ring the bell, so this layer *detects and warns*.
- **Session end** can rewrite the transcript on disk. That protects everything that reads the log later, such as sync tools, backups and log search, but not the session that just happened.

Together they give a cheap layered net. None of them is a boundary.

### Two detection strategies, exact match first (this reimplementation)

The original read exact values from one dotenv file only. In this reimplementation, format rules find secrets with a recognisable shape: cloud access-key prefixes, source-host tokens, payment-provider keys, JWTs, PEM headers, credentials in URLs and `Bearer` headers. There are 15 rules, ordered most specific first. When rules overlap, the first one to claim a span keeps it. So a more specific rule claims a span before a broader one can. (The `sk-` rule here also carries a lookahead that excludes Anthropic-style keys, so precedence is not the only thing preventing a mislabel.)

A database password has no shape, so the second strategy is exact matching. At start-up, this reimplementation collects the values of environment variables whose names contain a secret word (`TOKEN`, `PASSWORD`, `KEY`, and so on). It compares whole underscore-separated parts, so `MONKEY_COUNT` is not treated as a secret and `SSH_AUTH_SOCK` is explicitly exempt. Each value is added three times: raw, URL-quoted and base64. All the variants go into one longest-first alternation:

```python
for value in raw_values:
    match len(value):
        case length if length < MIN_VALUE_LENGTH:
            continue
        case _:
            variants.add(value)
            variants.add(quote(value, safe=""))
            variants.add(base64.b64encode(value.encode()).decode().rstrip("="))
return cls(values=tuple(sorted(variants, key=len, reverse=True)))
```

Exact matches are claimed before any format rule runs, because they are certain and the format rules are guesses. Values shorter than eight characters are ignored, because `true` and `8080` would make the output unreadable. The scanner's result type has no field for the value:

```python
@dataclass(frozen=True, slots=True)
class Finding:
    """Where a secret sits in a string. Deliberately carries no copy of the value."""
    rule: str
    start: int
    end: int
```

**Redaction style differs from the original.** The original keeps the first fifth of the value (at most four characters) and appends `[SCRUBBED:<name>]`, which helps a human see which credential it was. Its match record also carried the matched value. In this reimplementation I chose the bare rule name, `[REDACTED:<rule>]`, and a result type with no value field. That trades debuggability for leaking no entropy at all, and gives the model nothing to reconstruct. It is a design choice, not something I measured.

### The guard matches words, not strings (this reimplementation)

The original guard was four regexes over the Bash command. This reimplementation goes further and also covers the file-read tool. A naive guard greps the command for `.env`. That blocks `cat .env.example` and `source .env`, and it misses `cat ./config/.env`. Instead, the guard splits the command on `&&`, `||`, `|`, `;` and newlines, tokenises each segment with `shlex`, and applies three rules: printing a secret-named variable, dumping the whole environment, and reading a secret file. `env | cut -d= -f1` lists names only and is allowed.

### The scrub is JSON-aware (this reimplementation)

The transcript is JSONL. The original ran a regex over each raw line, and this reimplementation exists partly to fix the two ways that fails. A secret containing `"` or `\` is stored escaped, so its literal value never appears in the line. And a regex can swallow part of an escape sequence and leave invalid JSON. So the scrub decodes each line, redacts inside every string, and re-encodes:

```python
before = sum(report.by_rule.values())
cleaned = _redact_json(parsed, scanner, report)
match sum(report.by_rule.values()) - before:
    case 0:
        return line  # untouched lines keep their exact original bytes
    case _:
        return json.dumps(cleaned, ensure_ascii=False, separators=(",", ":")) + newline
```

Lines that are not JSON fall back to plain-text redaction. The new file is written to a temporary file in the same directory, given the original file mode, and swapped in with `os.replace`, so a crash leaves either the old file or the new one, never half of each.

### Fail open (this reimplementation)

Here, a malformed event or a bug in the hook exits with 1, never 2. **Rejected: fail closed.** A security reviewer's instinct is to block when unsure. But a guard that blocks every call the first time it meets an unexpected event tends to get disabled, and then it protects nothing. The trade-off is that failures are quiet, which leads straight to the first story.

<div class="callout callout-story"><strong>The hook that was never running</strong><p>After the first rollout, one of the hooks never ran. Its file had been committed without the execute bit, so the runtime got "permission denied", logged a non-blocking error and carried on. The unit tests could not notice, because they imported the hook modules directly. The fix (PR #1550) was a <code>chmod</code> plus a wiki page recording what happened. It did not add tests. The lesson I took from it is that a fail-open hook needs a test that runs the real entry point as a subprocess, with a real JSON event on stdin. The reimplementation in this repo has those tests; the original did not gain them.</p></div>

<div class="callout callout-story"><strong>"Allow" is not a word you say</strong><p>The original guard's docstring warns against printing an explicit allow decision on stdout: the runtime's validation has no such value, so it raises a JSON validation error. A permitted call must print nothing. The reimplementation's tests assert that allowed calls print nothing and exit 0.</p></div>

## Testing strategy

The example has no runtime dependencies and its tests run offline (`uv run pytest`). On Python 3.11 and 3.13: **78 passed, 17 expected failures** (measured on the example in this repo). The suite covers:

- **The rule pack.** Every format rule detects and fully redacts a fixture. Overlap precedence is tested, contextual rules redact only the secret part, UUIDs and SHAs are left alone, and ordinary output passes through unchanged.
- **The guard.** Block and allow lists, including the cases that matter for friction: `set -a && source .env && ./run`, `env FOO=1 cmd`, `curl -H "Authorization: Bearer $API_TOKEN"`, `.env.example`, and unbalanced quotes.
- **The scrub.** Every output line stays valid JSON. Escaped values are found, untouched lines are byte-identical, a clean file is not rewritten, file mode is preserved, and no temp file is left behind.
- **The wiring.** Subprocess tests run the real CLI end to end. They go through `python -m secret_guard`, so they would not catch a missing execute bit on a script file.

Test fixtures never contain a real-looking token as a literal. Each fake is assembled from fragments at run time, so the repository does not trip other people's secret scanners, or this one.

The most useful part is the **bypass catalogue**. Each known bypass is a test that asserts what a real boundary would do, marked `xfail(strict=True)`. Today they all fail, which is honest: the 17 expected failures are not bugs waiting to be fixed, they document the known limits listed below. If a change starts catching one, the test unexpectedly passes, strict mode turns that into a failure, and the author has to move the case out of the catalogue on purpose. The catalogue cannot quietly go stale.

<div class="callout callout-story"><strong>The catalogue caught me first (while building this reimplementation)</strong><p>This happened while writing the example for this portfolio, not in the shipped project. I first listed <code>declare -p API_TOKEN</code> as a bypass. The suite went red with an unexpected pass, because the dump-environment rule already caught it. The case moved to the block list. A catalogue that corrects its author is doing its job.</p></div>

<div class="callout callout-story"><strong>The detector flags its own source (found while writing this reimplementation)</strong><p>While writing the example, I noticed that reading the rule file into an agent session triggers the detector, because a pattern describing "password in a URL" contains text shaped like one. It is harmless, but it is a reminder that format rules match shapes, not intent. A warning that fires on obvious non-secrets trains people to ignore it, so the allowlist and the minimum lengths matter as much as the rules do.</p></div>

## Performance

Measured on the example in this repo, on a laptop:

- One guard call takes about **58 ms** when the hook runs from a virtualenv, and about **119 ms** through `uv run`. Almost all of that is interpreter start-up.
- The scrub processed a synthetic 5.6 MB, 10,000-line transcript with 30 known values in **1.03 s**.

The guard is not something a user notices. The scrub runs once, at the end of a session.

## Limitations and threat model

The bypasses below apply to the reimplementation, and the original's Bash-only regex guard is narrower still. This is **heuristic defence in depth, not a security boundary**. It reduces accidental exposure by a well-meaning agent. It does not stop an agent that has been told, through prompt injection in a file or a web page, to exfiltrate a secret. The catalogue records these bypasses, among others:

- **Interpreters and indirection.** `python3 -c`, `node -e`, `sh -c`, `eval`, `${!var}` and `xargs cat`. The guard reads words, not programs.
- **Copy then read.** `cp .env notes.txt && cat notes.txt`, a recursive `grep`, or any tool that prints its own config.
- **Encodings.** Reversed, hex, rot13 or spaced-out values, line-folded values, base64 of a value with a prefix, and a partial prefix. Only raw, URL-quoted and standalone base64 forms are matched.
- **Unknown shapeless secrets.** A password that is not in the environment and has no format has nothing to anchor on.
- **Timing.** Post-tool output is already in context before the detector sees it. The session-end scrub runs after the provider has received the text, and it can race a runtime that is still appending to the file.
- **Coverage.** The guard covers the shell and file-read tools. Other tools are only seen by the detector.
- **False positives.** High-entropy strings in fixtures and docs, and the rule file itself.

The real boundary is to keep secrets out of the agent's reach: a sandbox with no production credentials, short-lived scoped tokens, and a broker that injects credentials into outbound requests without the agent seeing them. I did not build that, because the scope was accidental leaks. It needs infrastructure on every machine, and the problem in front of me was accidental leaks, which the cheap layers address.

## What I'd do next

- **Port the incremental scrub.** The original already runs a stop-hook scrub with a watermark after every turn, which shrinks the window between leak and redaction from a session to a turn. The reimplementation only scrubs at session end.
- **Entropy scoring for contextual matches,** to catch unknown shapeless secrets after `password=`-style keys without flooding.
- **A real shell parser** for the guard, so quoting, substitution and simple indirection are understood instead of approximated.
- **Credential brokering** for the few high-value tokens, so they never enter the agent's environment at all.

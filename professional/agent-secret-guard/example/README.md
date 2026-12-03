# agent-secret-guard

A small, dependency-free, three-layer defence that keeps secret values out of an
AI coding agent's transcript. It plugs into the agent runtime's hook interface
(JSON event on stdin; exit code and stdout/stderr back).

| Layer | Hook | What it does |
|-------|------|--------------|
| 1. Guard | `PreToolUse` | Refuses tool calls likely to *print* a secret: `echo $API_TOKEN`, bare `env`/`printenv`, `cat .env`, `Read` of a key file. Exit 2 with the reason on stderr. |
| 2. Detector | `PostToolUse` | Scans tool input and output with 15 format rules plus exact matching of known secret values (raw, URL-quoted, standalone base64). Injects a value-free warning so the model does not repeat what it saw. |
| 3. Scrubber | `SessionEnd` | Rewrites the session's JSONL transcript with every finding replaced by `[REDACTED:<rule>]`, atomically, keeping each line valid JSON. |

**This is heuristic defence-in-depth, not a security boundary.** It catches the
accidents an agent actually makes when it "just checks the key is set". It does
not stop an agent, or a prompt injection, that is trying to exfiltrate a secret.
`tests/test_bypass_catalogue.py` lists known bypasses as strict expected
failures so the limits stay written down and tested.

## Layout

```
src/secret_guard/
  patterns.py      15 format rules + UUID/SHA allowlist
  names.py         is this env var *name* a secret? (word-part match)
  known_values.py  exact-value matcher: environ + dotenv, with encodings
  scanner.py       merge both strategies into non-overlapping findings; redact
  guard.py         layer 1: shell-aware-enough command/file checks
  transcript.py    layer 3: JSON-aware, atomic JSONL scrub
  hooks.py         the three handlers as pure functions -> HookResult
  cli.py           stdin/stdout/exit-code wiring; fails open on its own errors
tests/
  fakes.py                 fake tokens assembled from fragments at test time
  test_bypass_catalogue.py known bypasses, xfail(strict=True)
```

## Run the tests

```bash
uv run pytest
```

Offline, no network, standard library only at runtime.

## Wire it up

Copy this directory into your project (for example `tools/agent-secret-guard/`)
and merge `settings.example.json` into the agent's settings file. To add dotenv
files to the exact-value matcher, set `SECRET_GUARD_DOTENV` to an
`os.pathsep`-separated list of paths in the environment the agent is started from.

Try a hook by hand:

```bash
echo '{"tool_name":"Bash","tool_input":{"command":"cat .env"}}' \
  | uv run secret-guard pre-tool-use; echo "exit=$?"
```

## Test data

No string in this repository looks like a live credential. Fake tokens are
built at test time from split prefixes and a readable filler
(`FakeTestValue0…`), so scanners and push protection stay quiet while the real
format rules are still exercised.

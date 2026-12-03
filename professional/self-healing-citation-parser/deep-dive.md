---
layout: deep-dive
title: "Treating LLM-written parsers as untrusted input: deep dive"
parent: self-healing-citation-parser
media: self-healing-citation-parser
---

{% include video.html name="internals" %}

## Context and constraints

Throughout, **"the original"** means the resolver I shipped in a private repository, and **"this reimplementation"** means the example code in this repo, written from scratch for the portfolio. I read the original's source to write this page. I did not run it, so every claim about its behaviour is labelled as read, not run. Every number about the reimplementation is labelled as an example run, synthetic: it comes from invented formats and hand-written model replies, not from real sources.

The constraints that shaped the design:

- **The generated code is untrusted.** A model wrote it, nobody reviewed it, and it will run inside a pipeline that holds credentials and network access. For the same stance applied to an agent's secrets, see [agent-secret-guard]({{ '/professional/agent-secret-guard/' | relative_url }}). I do not repeat that argument here.
- **Evidence must be independent of the candidate.** Anything the generated code says about itself, such as its own coverage figure, is a claim to check and not a result.
- **The example must run offline and deterministically.** That rules out a live model in the tests, so the model sits behind an interface and a replay client stands in for it.
- **Honesty about the guarantee.** A sandbox that is not a security boundary should not be described as one.

## Design decisions

### Tiers, and why the order matters

Each reference passes through four tiers and stops at the first that yields a URL the fetcher can retrieve:

| Tier | What it does | Cost |
| --- | --- | --- |
| direct fetch | request the URL as written | one request |
| parse reference block | read the surrounding block with a registered parser, falling back to a model extraction | none or one model call |
| web search | search for the title the block gave | one search |
| re-route 404 | try an https upgrade, then an archived copy | one or two requests |

The order is cheapest and most certain first. Re-routing is last because a re-routed page is a different document from the one cited, and I want that to be a conscious fallback and not a shortcut. A single `match` on the status decides what a response means: 200 is success, 404 and 410 mean "dead, try another route", and anything else, such as a 500, is an error and is not re-routed, because a server fault says nothing about whether the page exists. Each of those is a test in `test_resolver_tiers.py`, along with the fall-through order and the rule that search skips URLs already known dead.

### Parser contract: entries the host can check

A generated parser is a module with a `NAME` string and one function, `parse(block)`, that returns a list of entries. Each entry carries the source `line`, a `key`, a `title` and a `url`. The host validates the shape and then checks each entry against the block: the line must actually appear in the block, and the key, title and URL must be substrings of that line. An entry that cannot be traced back to the input is dropped.

Coverage is computed by the host as the share of non-empty content lines that produced a valid entry. The candidate has no say in it. A test, `test_candidate_cannot_inflate_its_own_coverage`, feeds the healer a parser that returns junk entries and confirms they score nothing.

### The healing loop

When no parser matches a source, the healer splits the available blocks into a visible one and held-out ones, asks the model to write a parser for the visible block, and runs the reply through a pipeline. A reply is accepted only if it clears every stage:

1. **Fence extraction.** The reply must contain a code block.
2. **AST screen.** The code is parsed, never executed, and rejected with every finding listed.
3. **Sandbox run.** The code runs in a fresh subprocess against all blocks.
4. **Host-side validation.** Outputs are validated against the contract and the blocks.
5. **Coverage gate.** The minimum of visible and held-out coverage must reach the threshold, which is 0.75 and inclusive.

On rejection, the model gets one more attempt with aggregate feedback only. Persistence and reuse are covered under the registry below.

### The AST screen

The screen is an `ast.NodeVisitor` that collects every finding and does not stop at the first, so a rejection message is complete. It rejects:

- imports other than `re` and `typing`, including `from` imports, dotted names, relative imports and imports inside a function;
- calls to or references of `eval`, `exec`, `compile`, `open`, `getattr`, `globals`, `type` and a short list of others;
- any name or attribute beginning with a double underscore, and any definition of such a name, which closes the usual routes to an interpreter's internals;
- any string constant containing a double underscore, which closes the format-string route (`"{0.__class__}".format(x)`);
- async functions, and any module without a `NAME` and exactly one one-argument `parse`.

`test_safety.py` has one parametrised case for each of these constructs. The deny-list is only half of the story, because an allow-list of imports does the real work. A deny-list of names is easy to extend and easy to get wrong.

### The sandbox

The screen runs on text, so the code is then run, and in a place where a mistake costs little. The harness is a separate script launched as `python -I`, with an empty environment and a throwaway working directory. Inside it:

- a CPU-time limit and a zero file-size limit are set with `resource` on POSIX;
- the candidate runs with a fixed set of builtins, and `__import__` is replaced by a guard that allows only `re` and `typing`;
- the host enforces a wall-clock timeout and kills the process on expiry;
- the child writes one tagged JSON line, and the host decodes and validates it, never trusting it.

The outcomes are four distinct statuses, OK, timeout, crash and bad output, so the healer can say which one happened. Tests cover a timeout, an exception, a syntax error, a missing `parse`, unserialisable output, the runtime import guard working without the static screen, `open` being unavailable, the environment not being inherited, and runs being independent of each other.

### Held-out blocks and what the prompt may contain

A parser that fits one block proves little. It might hard-code that block. So the gate needs blocks the model never saw, and the design has to stop them reaching it.

The prompt is built from the visible blocks and an optional feedback string, nothing else. The feedback is aggregate: it says coverage was too low, and not which lines failed, because naming a failing held-out line would put it into the next prompt. Two tests enforce this. One checks that no held-out line appears in any prompt the model receives. The other checks that feedback after a rejection does not quote held-out lines. The test fixtures initially failed the first check because blocks shared a heading line, which is a reminder that "unseen" has to mean the unseen lines and not merely the unseen blocks.

Even aggregate feedback leaks a little. Repeated attempts with a score each time let a determined optimiser learn about the held-out set, so the number of attempts is capped (two in the example) and a held-out set should be treated as spent once it has been used to tune against.

### Persistence and the registry

An accepted parser is stored under its source id as UTF-8 text, and the source id is validated so it cannot name a path outside the store. The registry resolves in a fixed order: a built-in parser first, then a stored one, then nothing, which starts healing. A stored parser is not trusted because it was accepted once. Every load screens it again and runs it against the current block. `test_tampered_store_file_is_screened_and_not_run` edits a stored file to import `os` and confirms it never runs, and another test confirms that a stored parser which stops fitting is not used. Healing is attempted once per source per run, so a bad source cannot loop the model.

## Trust boundary: what the gate does and does not guarantee

This is the section the rest depends on, so I will be blunt.

**What the gate does:**

- It rejects code that names a forbidden import, builtin or dunder, before it ever runs.
- It runs the code away from the host's process, environment and working directory, with a time limit and no file writes.
- It refuses to accept a parser whose output it cannot verify against the input, or that works only on the block it was shown.
- It re-applies all of that every time a stored parser is loaded.

**What the gate does not do:**

- **It is not a security boundary.** The child runs as the same user on the same machine, with the same network access as the interpreter. Restricted builtins are well known to be escapable in CPython, and I have not attempted to prove otherwise. For code from a source you do not trust at all, use a container or a virtual machine.
- **The screen cannot see non-termination.** `while True: pass` passes it. Only the sandbox's timeout catches that, and `test_known_gap_infinite_loop_passes_the_static_screen` records it.
- **There is no memory limit.** Address-space limits are unreliable on macOS, so I did not pretend to set one.
- **Passing means well-formed, not correct.** Coverage cannot tell a real parse from a lazy one. A parser that returns each whole line as its own title passes, and `test_known_limit_whole_line_as_title_is_accepted` says so. Detecting that needs labelled data.
- **The model's replies in the example are hand-written.** They exercise the pipeline. They say nothing about how often a real model writes parsers that pass, or about how it behaves when pushed to evade the screen.

<div class="callout callout-warning"><strong>A passing sandbox run is not a clean bill of health</strong><p>The temptation is to read "ran in a sandbox" as "safe". It means the code ran in a subprocess with a few limits. Anyone who needs a hard guarantee should treat the whole mechanism as a way of reducing accidents and catching sloppy output, and put a real isolation layer under it.</p></div>

<div class="callout callout-story"><strong>The parser that never terminated</strong><p>One of the example's recorded replies loops forever: it reads lines from a list and only removes a line when it matches, so the first non-matching line spins the loop for ever. The AST screen passes it, because nothing in it is forbidden. The sandbox kills it on the wall-clock timeout, the healer reports it as a timeout and asks again. I kept it as a fixture on purpose. It is the clearest case of why the screen and the sandbox are two separate checks and neither makes the other redundant.</p></div>

## What the original did differently (read, not run)

Reading the original, I found places where it trusted more than the reimplementation does. These are findings from reading, not from running it:

- **Coverage was applied to the triggering block only.** There was no held-out set, so a parser fitted to the one block that triggered healing could pass.
- **The candidate's own reported coverage was used.** The acceptance decision relied on a figure the generated code returned about itself.
- **The class check was a substring test.** Acceptance required the text `class Parser` to appear in the code, which a comment satisfies.
- **No resource limits.** The subprocess had no CPU, file-size or memory limits that I could find. Its environment was reduced to `PATH` and `HOME`.

The reimplementation closes each of these: held-out blocks, host-computed coverage, an AST contract check, and the limits listed above. I would not claim that the original was exploited, only that these are the places where a faulty or hostile parser had the most room.

## Testing strategy

The suite has 91 tests, run serially, which include parametrised cases. It runs on Python 3.10 and 3.13 and has no runtime dependencies beyond the standard library.

- **Resolver tiers**: the fall-through order, 404 and 410 re-routing, the https-before-archive order, the no-reroute rule for server errors, and the unresolved case.
- **AST screen**: one case for each forbidden construct, every-finding collection, line numbers, and the recorded known gap.
- **Sandbox**: each of the four statuses, the runtime guards on their own, environment isolation, and independence between runs.
- **Healer**: acceptance, the overfit rejection, the inclusive threshold boundary, the held-out leak checks, and the host-computed coverage.
- **Store and registry**: path-safe ids, UTF-8 round trip, built-in precedence, reuse without the model, and tampered or stale stored parsers.
- **End to end**: the CLI demo run over the full synthetic world.

Two tests deliberately record limits instead of hiding them. A test that records a gap is more useful than a green suite that implies it was never there.

## Results from the example run

One run of `citeheal demo` over twelve references in five invented formats (example run, synthetic):

| | First pass, empty store | Second pass, same store |
| --- | --- | --- |
| references resolved | 11 of 12 | 11 of 12 |
| parser-writing calls | 7 | 2 |
| extraction calls | 1 | 1 |
| parsers accepted | 3 of 4 formats | 3 reused, 1 still rejected |

The seven first-pass calls split as follows: one accepted at the first attempt, one accepted at the second after a rejected attempt that imported `os`, one source rejected twice for overfitting, and one accepted at the second attempt after the infinite-loop reply. The second pass shows persistence working: only the rejected format asks the model again. These numbers show that the pipeline behaves as designed. They do not measure how often a real model would succeed.

## Limitations

- The sandbox is a speed bump for a hostile author and a net for an honest mistake. See above.
- The allow-list is two modules. Real formats might need more, and every addition widens what the code can do.
- Coverage is a proxy. The held-out gate catches overfitting and does not catch laziness.
- The reimplementation covers parsing and gating. It does not model rate limits, caching of fetches or the cost of the model calls.
- I measured nothing about the original's real-world success rate and make no claim about it.

## What I'd do next

- Put the child in a container or a restricted user namespace, so that the guarantee no longer rests on restricted builtins.
- Add a small labelled set of blocks per format, so that coverage can be replaced by field-level accuracy and the lazy-parser gap closed.
- Test the screen with an adversarial model deliberately asked to evade it, and record what gets through.
- Track held-out usage per source and refresh the set once it has been tuned against.

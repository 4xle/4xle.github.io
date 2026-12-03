---
layout: deep-dive
title: "Deep dive: a process pool that heals itself"
parent: self-healing-process-pool
media: self-healing-process-pool
---

{% include video.html name="internals" caption="Six inputs through the supervisor: a memory kill, exit-code classification, free requeues, a rebuild, and the health state machine through quarantine and back." alt="Animated walkthrough of the supervisor's queue, worker pool, failure classification panel, health state machine and event log" %}

This page covers how the supervisor works, the decisions behind it, the two incidents that shaped it, and what it deliberately does not do. The code excerpts come from the public example, a from-scratch re-implementation that uses only the standard library and fake inputs. Where a feature exists only in that example and not in the production supervisor, the text says "in this reimplementation". It has 33 offline tests that start and kill real processes.

## Context and constraints

The services in question cut raster and vector data for land parcels: clip imagery to a boundary, compute statistics, reproject geometry. The heavy lifting happens in native libraries of the GDAL family, called from Python. Three properties of those libraries shape everything below.

1. **They crash, not raise.** A malformed geometry or a corrupt tile can end in a segfault or an `abort()` inside C++. Python never sees an exception; the process just disappears.
2. **They hold global state.** Configuration such as HTTP headers, credentials and cache sizes is set per process, not per call. Whoever set it last wins for every later call in that process.
3. **Their memory use depends on the input.** Jobs of this kind routinely use gigabytes of RAM each, and an unusually large input can need far more, at which point the kernel's answer is SIGKILL.

The constraints were practical. The work is CPU-bound, so threads were out. Inputs arrive in batches, and a batch must return one result per input: a value, or a failure with a reason. Losing the whole batch because one input misbehaved is the outcome to avoid.

## Design decisions

### One task per process

`ProcessPoolExecutor(max_tasks_per_child=1)` retires each worker after a single task, and the `spawn` start method means a new worker starts from a fresh interpreter rather than a fork of the parent. Together they make global library state die with the task that set it. An initialiser also removes named environment variables in each worker, because some libraries read credentials from the environment.

The cost is a process start per task. I measured it on the example rather than guessing. In `bench.py` (an Apple M4 Pro laptop, `spawn`, median of three runs, repeated four times), 40 trivial tasks on 4 workers took 0.42 to 0.61 s with fresh processes and about 0.01 s with reused workers, which works out at roughly 40 to 60 ms extra per task per worker slot. That is an example benchmark on one machine class, and it varied between runs. The production notes put the start-up cost at around 100 to 200 ms against jobs of 15 to 60 seconds. Either way, for parcels that take seconds to process, it is noise.

*Rejected:* resetting library config by hand at the start of every task. That works until someone adds a setting and forgets the reset, and it cannot undo state the library keeps internally. A fresh process makes the guarantee structural instead of a convention.

*Rejected:* `fork`. It is faster to start, but a forked child inherits whatever the parent had configured, including library state, which is exactly the leak this design exists to stop. One test sets a header in the parent and checks that a spawned worker does not send it.

### Rebuild rather than restart individual workers

When any worker dies abruptly, `concurrent.futures` marks the whole executor broken, and every pending future fails with `BrokenProcessPool`. The pool cannot be repaired in place. The supervisor accepts that: wait for every in-flight future to settle, work out what happened, shut the old executor down and build a new one.

```python
done, _ = wait(in_flight, return_when=FIRST_COMPLETED)
match any(_broke_pool(future) for future in done):
    case True:
        wait(in_flight)  # once the pool breaks, every in-flight future fails
        self._recover(in_flight, queue, results)
        in_flight.clear()
        continue
    case _:
        for future in done:
            self._settle(future, in_flight.pop(future), queue, results)
```

*Rejected:* a hand-written pool built on `multiprocessing.Process` with per-worker restarts. It would recover more precisely, but it means owning task queues, result pipes and shutdown semantics, which the standard library already gets right. The supervisor module is under 250 lines because it only adds what the executor lacks.

### Classify from exit codes (in this reimplementation)

A broken pool tells you nothing about *why*. The useful signal is the dead worker's exit code, which `multiprocessing` reports as a negative signal number when a signal killed the process.

```python
culprits = [code for code in exit_codes if code not in (None, 0, -signal.SIGTERM)]
match -signal.SIGKILL in culprits:
    case True:
        return FailureKind.OUT_OF_MEMORY
    case _:
        return FailureKind.CRASHED
```

Workers that exit with `-SIGTERM` are the executor tearing down the survivors after the break, so they are bystanders, not causes. SIGKILL is what the Linux OOM killer sends, so it is treated as memory exhaustion. Anything else counts as a crash. That covers a segfault (which `multiprocessing` reports as `-11`, a signal) and a non-zero `os._exit` such as the `139` the tests use, which is a plain positive exit code, not a signal. A Python `MemoryError` raised inside the task is classified as out-of-memory too, from the exception rather than the exit code.

### Charge only what you can blame (in this reimplementation)

Retrying needs a budget, and a budget needs attribution. If three tasks were running when the pool broke, charging all three an attempt would punish two innocent inputs. Charging none would let a poisonous input crash the pool forever. The rule:

```python
attributable = (
    len(victims) == 1 or self._health.state is not HealthState.HEALTHY
)
```

If only one task was running, it is to blame. If the pool was already degraded, it was running one task at a time, so the same applies. Otherwise every victim goes back to the front of the queue at no cost. A crash-prone input therefore always gets isolated before it is charged, and it stops after `max_attempts`.

### A health state machine instead of a retry counter (in this reimplementation)

| State | Concurrency | Leaves when |
| --- | --- | --- |
| HEALTHY | all workers | any crash or memory failure moves it to DEGRADED |
| DEGRADED | 1 | `recover_after` clean tasks in a row move it to HEALTHY |
| QUARANTINED | 0 | the backoff expires; it returns to DEGRADED to probe |

Quarantine starts when `quarantine_after` failures land inside `window_s`. Each repeat quarantine doubles the backoff up to `max_backoff_s`, and a return to HEALTHY resets the doubling. Task errors (an ordinary Python exception from a bad input) are never counted: the input was bad, but the pool is fine.

The degraded state is what turns the memory incident from an outage into a slow batch. Running one task at a time gives the large input the whole machine.

*Rejected:* a fixed retry count with a sleep. It cannot tell "this input is huge" from "the machine is struggling", and it retries at full concurrency, which reproduces the contention that caused the failure.

## The two incidents

<div class="callout callout-story"><strong>A login that followed every request</strong><p>In one pipeline, an early phase loaded credentials and set an authorisation header in the native library's process-global config. The raster-clipping phase that followed read from a public store that does not accept that authentication scheme, and it answered <code>501 Not Implemented</code>, not the 401 or 403 you would expect. A thread pool shared the poisoned global config, a forked pool copied it, and even cleaning the environment variables in the parent was not enough, because the library could re-instate the value into its global config. The production remedy was a <code>spawn</code>-context process pool, with persistent workers and an initialiser that scrubs the credential environment variables. The example takes the stricter route of one task per process, and reproduces the leak with a fake library: with reused workers, a batch of three reads returns <code>[200, 501, 501]</code>; with one task per process, <code>[200, 200, 200]</code>, and only the first task sends the header.</p></div>

<div class="callout callout-story"><strong>One parcel took the pool down</strong><p>A single very large property exhausted memory in a worker subprocess. That put the pool into a broken-executor state, and every subsequent job failed immediately; the worker was effectively dead until someone restarted it by hand. The production fix delegated to a supervisor that recreates the pool under a lock, kills the old one and sweeps orphaned processes, reports the failure, and lets later jobs succeed (the current job is still lost and retried). It also added an acreage cap that rejects oversized inputs up front, and a memory pre-flight check. That check is configurable and defaults to off, so it protects nothing until a threshold is set. The example's scenario is a different one: a large input that fits alone but not beside two neighbours. It classifies the SIGKILL as out-of-memory, requeues all three victims free, and drops to one task at a time, and the large input succeeds on its second run. Memory is simulated with a shared ledger directory so the test is deterministic and never stresses the real machine.</p></div>

<div class="callout callout-story"><strong>The exit code that was not there yet</strong><p>In this reimplementation, an early version of the classifier was flaky: now and then it classified a memory kill as a crash. The cause was ordering inside the standard library. The executor fails the pending futures <em>before</em> its management thread reaps the dead worker, so for a moment the worker's <code>exitcode</code> still reads <code>None</code>, and a <code>None</code> looks like a bystander. The fix polls until every worker has an exit code or two seconds pass. With that change the classification is deterministic.</p></div>

## The mechanism, end to end

The internals animation follows a batch of six inputs through `Supervisor.run`, with the default policy:

1. Six inputs become `_Job` records on a deque. Health says HEALTHY, so up to three are submitted.
2. Input 1 is SIGKILLed. All three futures raise `BrokenProcessPool`.
3. `_worker_exit_codes()` reads the executor's private `_processes` mapping and polls for reaping. The result is `[-15, -9, -15]`, which classifies as OUT_OF_MEMORY.
4. Three victims in a HEALTHY pool: nobody is charged. The pool is rebuilt and health moves to DEGRADED.
5. One at a time, inputs 0–2 succeed. Three clean tasks return the pool to HEALTHY.
6. Input 3 crashes natively. First as one of three victims (free), then alone in DEGRADED (charged). That is the third failure inside the window, so the pool is QUARANTINED for 2 s.
7. After the backoff, DEGRADED probes input 3 again. It crashes, is charged its second attempt, and is reported as `crashed` with a reason. Inputs 4 and 5 were only ever bystanders, and they succeed.

`run` always returns one `TaskResult` per input, in input order, with the number of runs and the failure kind where there is one.

## Testing strategy

The tests use real processes and real crashes, because the interesting behaviour lives in the interaction with `concurrent.futures`, and a mock would test my assumptions about it, not the thing itself. Failure injection lives in `tasks.py`: a task that calls `os._exit(139)` to stand in for a segfault, one that sends itself SIGKILL, one that raises `MemoryError`, and one that enforces a memory budget through the ledger.

The health state machine is tested separately with a `FakeClock`, so windows and backoffs are checked to the millisecond without sleeping. Integration tests inject the same fake clock, so a quarantine costs no wall time either.

The two incident tests are written as a control and a fix. The control proves the fake library really does leak with reused workers, so the passing fix is meaningful rather than vacuous.

The suite runs in about 10 seconds. `bench.py` measures the two costs quoted on these pages: process start overhead, and the recovery cost of a crash. Across four runs on an Apple M4 Pro laptop, eight 200 ms tasks took 0.50 to 0.52 s clean and 1.28 to 1.32 s with one native crash included. These are example benchmarks, not production figures.

## Limitations and caveats

- **Private API.** Exit codes come from `ProcessPoolExecutor._processes`. If a future CPython removes it, classification falls back to CRASHED, which is safe but less informative. The read is in one function, and the README says so.
- **SIGKILL is not proof of OOM.** On Linux it almost always is; elsewhere, or under an orchestrator that kills containers, it may be something else. Confirming would mean reading the kernel log or cgroup events, which the example does not do.
- **Rebuilds discard work.** Tasks that were running beside the culprit start again from scratch. For long tasks, checkpointing would matter more than anything here.
- **Degraded means slow.** One task at a time is the right response to memory pressure and the wrong one to a burst of unrelated crashes. The state machine cannot tell them apart beyond the failure kind it records.
- **Not a sandbox.** Process isolation stops state leaking between tasks. It does not protect the host from a malicious input; that needs a container or seccomp boundary.

## What I'd do next

- Use the failure kind to pick the response: drop concurrency for OUT_OF_MEMORY, keep it for an isolated CRASHED.
- Make the memory pre-flight smarter than a fixed threshold: estimate the input's footprint and route large inputs to a single-slot lane before they ever run beside others. Production has a configurable pre-flight check, but it is off by default.
- Export the state transitions and rebuild counts as metrics, so a quarantine pages someone instead of only slowing a batch down.
- Read cgroup memory events on Linux to confirm OOM kills rather than infer them.

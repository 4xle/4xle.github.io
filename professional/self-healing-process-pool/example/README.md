# healing-pool

A small supervisor around `concurrent.futures.ProcessPoolExecutor` for work that
calls into crash-prone native code (raster and geometry libraries are the usual
suspects). No dependencies beyond the standard library; Python 3.11+.

```bash
uv run pytest                       # 33 tests, real processes, real crashes, ~10 s
uv run python -m healing_pool.demo  # one mixed batch, printed step by step
uv run python bench.py              # what the isolation costs on your machine
```

## What it guarantees

1. **No state leaks between tasks.** Workers are `spawn`ed and retired after one
   task (`max_tasks_per_child=1`), so anything a library configures globally dies
   with the task that set it. An optional initialiser scrubs named environment
   variables in each worker.
2. **A dead worker does not kill the batch.** When the pool breaks, the
   supervisor reads the dead worker's exit code, classifies the failure
   (`out_of_memory` for SIGKILL or `MemoryError`, `crashed` for anything else),
   rebuilds the pool and requeues the in-flight inputs.
3. **Repeated failures change behaviour.** A health monitor moves between
   `healthy`, `degraded` (one task at a time) and `quarantined` (paused with
   exponential backoff), and back again after a run of clean tasks.

Inputs are charged an attempt only when a failure can be pinned on them; the
innocent bystanders of a crash are requeued for free.

## Module map

| Module | Role |
| --- | --- |
| `supervisor.py` | Submit loop, broken-pool recovery, attribution, rebuild |
| `health.py` | `HealthMonitor` state machine and `HealthPolicy` |
| `failures.py` | Exception and exit-code classification |
| `clock.py` | `MonotonicClock` and the `FakeClock` the tests use |
| `fakelib.py` | A stand-in native library with process-global config |
| `tasks.py` | Failure-injection tasks: native crash, OOM kill, memory budget, leaky auth |

## The two failure stories, as tests

- **Global config leak** (`test_control_a_reused_worker_leaks_the_auth_header`,
  `test_one_task_per_process_stops_the_leak`): one task sets an auth header in
  the library's global config; with reused workers, later reads against a
  different provider carry it and get `501`. One task per process gives
  `[200, 200, 200]`.
- **OOM under contention** (`test_oom_under_contention_succeeds_alone`): a large
  input fits in memory on its own but not next to its neighbours. It is
  SIGKILLed, the pool is rebuilt, the pool degrades to one task at a time, and
  the input succeeds on its second run.

Memory pressure is simulated with a shared ledger directory, so the tests are
deterministic and never exhaust the real machine.

## Caveats

The dead worker's exit code is read from the executor's private `_processes`
mapping; without it, every break classifies as `crashed`. Exit code `-9` is
treated as the OOM killer, which is right on Linux and a guess elsewhere.

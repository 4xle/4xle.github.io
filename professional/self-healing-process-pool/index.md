---
layout: project
title: A process pool that heals itself
track: "Geospatial & data"
summary: "A supervisor for worker pools running crash-prone native map libraries: one task per process, automatic rebuilds, and a health state machine that backs off."
tags: [python, multiprocessing, reliability, gdal, geospatial]
role: "Designed and built"
order: 4
media: self-healing-process-pool
---

{% include video.html name="overview" caption="A big job runs out of memory; the pool rebuilds, slows down, and finishes the batch." alt="Animated overview of a pool of workers losing every job to one out-of-memory crash, rebuilding itself, and retrying one job at a time" %}

## The problem

Map-processing services spend most of their time inside native libraries written in C and C++: the code that reads satellite imagery, cuts parcels out of rasters and reprojects shapes. Those libraries are fast, but they fail badly. A bad input does not raise a polite error; it can crash the whole process. They also keep settings in global state, so whatever one job configured is still there for the next job that runs in the same process.

Running many jobs in parallel makes both problems worse. One crash takes every job running alongside it down too, and one leaked setting quietly breaks jobs that have nothing to do with it. Two incidents made this concrete. In the first, an earlier phase of a pipeline set an authentication header in the library's process-global config, and the raster-clipping workers that came later inherited it; the public data source they read answered with a 501 error. In the second, one oversized input was killed for running out of memory, which left the worker pool in a broken state, and every later job failed until someone restarted the worker by hand.

## What I built

Two things: the production changes, and a from-scratch example that goes further.

**In production**, worker pools for the native-library work moved to `spawn`-started processes, so a worker no longer inherits the parent's library state, with an initialiser that scrubs the credential environment variables. One pipeline recycles each worker after a single task. A broken pool is recreated and orphaned processes are swept, so one crash costs the current job instead of leaving the worker dead. Oversized inputs are rejected by an acreage cap, and a configurable memory pre-flight check exists (it is off unless a threshold is set).

**In this reimplementation** (a standard-library example on fake inputs), a supervisor treats a worker crash as an expected event. Every job gets a fresh process. When the pool breaks, the supervisor works out what killed it from the exit codes, rebuilds the pool, requeues the unfinished jobs and charges an attempt only to an input it can blame. When failures cluster, it slows to one job at a time, and if they keep coming it pauses with a growing backoff.

## How it works

- Workers start with `spawn` and retire after one task (`max_tasks_per_child=1`).
- A dead worker fails every in-flight future with `BrokenProcessPool`; the supervisor catches it.
- In this reimplementation, it reads the dead workers' exit codes: SIGKILL means out of memory, anything else is a crash.
- In this reimplementation, an input is charged an attempt only when the failure can be pinned on it; bystanders are requeued free.
- The pool is shut down and rebuilt, and the requeued jobs run first.
- In this reimplementation, a health monitor moves between healthy, degraded (one at a time) and quarantined (exponential backoff).

## Outcome / why it matters

In production, process isolation and pool recreation, together with an input-size gate and an optional memory pre-flight check, meant a native crash or memory kill no longer left the worker dead until a manual restart. The public example re-implements the supervisor from scratch and goes further: exit-code classification, free requeueing of bystanders, the reduced-concurrency retry and the quarantine backoff exist only in the example, not in the production supervisor. It reproduces both incidents as tests: with reused workers the leak produces `[200, 501, 501]`, with one task per process `[200, 200, 200]`.

Isolation has a price. In the example's own benchmark (`bench.py`, run four times on an Apple M4 Pro laptop under `spawn`), a fresh process per task cost roughly 40 to 60 ms extra per task per worker slot, and a batch of eight 200 ms tasks took 1.28 to 1.32 s with one native crash against 0.50 to 0.52 s without. These are example figures, not production measurements. The production notes put process start-up at around 100 to 200 ms against jobs that run for tens of seconds, which is the same trade.

## Skills

Python multiprocessing internals, failure classification, state-machine design, deterministic testing with real crashing processes and a fake clock, geospatial pipeline reliability.

## Links

- [Deep dive]({{ '/professional/self-healing-process-pool/deep-dive/' | relative_url }}): design decisions, the reaping race, both incidents, limits
- Example code: a dependency-free Python package with 33 offline tests, in `professional/self-healing-process-pool/example`

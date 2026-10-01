# Phase 12-C: a scorecard that runs itself (design)

**Date:** 2026-10-01
**Status:** approved design, built.
**Branch:** `phase12c-autobench`

## Why
The scorecard only measured anything when someone launched a run. The live mind now benchmarks itself.

## Design
- `ProvingGround/autobench.py`: `AutoBench` keeps the last run time of each check (`state/autobench.json`). `tick(now, quiet, mains, cortex)` starts **one** due check at a time as a separate process (`python -m ProvingGround run ... --notes "auto: <check>"`), so the live mind carries on as usual.
- Checks, each at most every `ALPHA_AUTOBENCH_EVERY_H` (24 h): `pc` (the predictor's curricula), `cog-organs` (the cognitive battery, organs only), `climb-C` (the learning organ climbs the gridworld ladder), and `smoke`, which needs the cortex: it runs only on mains power and when the cortex answers its health check, on a fresh fork of the live mind that is deleted afterwards.
- Power from the OS (`GetSystemPowerStatus` on Windows, `/sys/class/power_supply` elsewhere; unknown counts as mains); cortex from `/health` (remote) or the model file (local).
- The live Brain's `_autobench_loop` checks every `ALPHA_AUTOBENCH_CHECK_S` (600 s) and starts a check only when nobody has spoken for `ALPHA_AUTOBENCH_QUIET_S` (900 s); `ALPHA_AUTOBENCH` switches it off. Each start is a `bench` telemetry event (a band on the Brain tab's activity timeline).
- The scorecard tab gains a **Self-benchmarks** card: per check, the last automatic run, its pass rate and the change from the one before, and a trend line per check.

## Testing
One check at a time and only when quiet; smoke waits for mains and the cortex and runs on a fork that is deleted afterwards; intervals are remembered across restarts; the power and cortex probes never raise. Live: an automatic-style `cog-organs` run (organs 0.67) shows on the card.

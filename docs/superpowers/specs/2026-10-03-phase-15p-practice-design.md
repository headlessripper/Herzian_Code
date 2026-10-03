# Phase 15-P: practice with a partner, and a health check (design)

**Date:** 2026-10-03
**Status:** approved design.
**Branch:** `phase15p-practice`
**Builds on:** 15-B (the moved clock and the long-run runner), 15-C (people), forks.

## 1. Why

What caps Alpha is experience and feedback, not organs: 33 real conversation turns ever, the predictor trained on 4 of them, half the organ signals saturated or silent with nothing noticing. A second, small model (the user's `Alpha.gguf`, 1.3 GB, on the Dell) can play people who talk with the full mind, in a fork of Alpha, for weeks of simulated time, so the learning organs learn; a health check shows which signals are alive; the fork is promoted only when it is better.

## 2. The partner (`ProvingGround/practice/partner.py`)

A small chat model writing the next message of a simulated person: their persona card, what is happening in their life today, and the conversation so far (Alpha's replies included). Runs through llama-cpp-python on the machine that runs the practice (`ALPHA_PARTNER_MODEL`, a path relative to `models/` or absolute; `ALPHA_PARTNER_GPU_LAYERS`), or a llama-server (`ALPHA_PARTNER_URL`). `ALPHA_PARTNER_MAX_TOKENS` (80), `ALPHA_PARTNER_TEMPERATURE` (0.9), `ALPHA_PARTNER_CONTEXT` (2048). Its output is cleaned (first line or two, no role labels, no quotes) and is only ever what the person said; it never instructs anything.

## 3. Personas (`ProvingGround/practice/personas/*.yaml`)

Five people: name, age, home, job, family, hobbies, writing style (plain/casual), an arc of dated events (a move, a new job, a pet, an exam, a fight made up), and facts with a question and answer. The partner's prompt holds the card and the events up to today.

## 4. A practice run

`python -m ProvingGround practice --fork NAME [--days 30] [--people 3] [--turns 6] [--partner PATH]`: lives on the moved clock in the fork's own state directory (ALPHA_STATE_DIR = the fork); each simulated day 1-2 conversations with someone from the cast (the main persona most often), each opening with a greeting that names them the first time, `--turns` exchanges written by the partner, nightly sleep, a restart every 5 days. One message in four (from day 2) the persona asks back a fact they told earlier; those are scored (recalled, answered). Progress per day; the cortex check stops a run (resume = run again, the fork keeps its state). A `practice.json` in the fork records days lived and scores.

## 5. Health check (`ProvingGround/health.py`, `python -m ProvingGround health [--fork NAME | --live]`)

Read-only over telemetry `turn` events: for each signal (surprise, unexpected, valence, arousal, mood, volatility, relevance, drives, person_p, contradicts, pc skill_copy) n, mean, spread, share at a bound; flags **saturated** (at least 80% within 0.02 of 0 or 1 where the signal is bounded), **constant** (spread below 0.02 over at least 20 values), **dead** (never above 0.05 when it should vary). Prints a table and the flags.

## 6. Plasticity fixes

Weights and the retriever save atomically (tmp + replace); bad input gives surprise `None`; pretraining counts only kept steps; anticipation needs `ALPHA_ANTICIPATE_MIN_HELDOUT` (20) held-out samples.

## 7. Testing

A fake partner drives a 3-day practice on a fork (scores, practice.json, the clock given back); persona cards load and validate; the partner cleans its output; health flags a saturated, a constant and a dead series and passes a lively one; atomic save survives a failed write; bad input gives None; anticipation waits for the held-out count.

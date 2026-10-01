# Phase 12-B: the Brain tab (design)

**Date:** 2026-10-01
**Status:** approved design.
**Branch:** `phase12b-brain-tab`
**Builds on:** the console (7.5), telemetry, Phase 11's organs, 12-A's predictor lessons.

## 1. Why

The console showed five charts; most organs left no trace over time, and the web-search panel listed questions but never what was found (the facts a lookup kept were stored nowhere the console could read). The user wants to see what each organ and part of the brain is doing, and what Alpha learned from its searches.

## 2. Recording (telemetry)

- **`turn`** (each turn) gains: `mood`, `emotion`, `volatility`, `interest`, `interest_subject`, `fear` (strongest fear touched this turn), `intent`, `sentiment`, `contradicts`.
- **`read`** (each passage understood, from the reading organ's `on_passage`): `book`, `passage`, `of`, `facts`, `surprise` (the predictor's reading surprise when it has one).
- **`lookup`** (each web search, in `Brain._inquire`): `question`, `origin`, `subject`, `status`, `query`, `title`, `url`, `facts` (the list kept).
- **`consolidation`** (each sleep) gains `memory` (the graph's counts: observations, entities, relations).
- **`pc`** from 12-A.

## 3. The endpoint

`GET /api/console/brain?source=live|<fork>&hours=48` → `ProvingGround.mindview.brain_view(state_dir, hours)`:
- `timeline`: per-hour counts of `talk` (turns), `read`, `search` (lookups), `sleep` (consolidations), `dream` (consolidations that dreamed).
- `feeling`: per-turn `ts`, `valence`, `arousal`, `mood`, `volatility`.
- `drives`: per-turn `curiosity`, `boredom`, `social`, `interest`; `curious_about` now (from `alpha_progress.json`).
- `fear`: current marks with strength (including faded ones at 0) from `alpha_aversion.json`.
- `memory`: per-sleep `observations`, `entities`, `relations`.
- `predictor`: per-`pc`-event `lessons_talk`, `lessons_reading`, `lessons_replay`, `surprise_reading`, `skill_copy`.
- `reading`: the ledger rows (book, read, of, status).
- `lookups`: the last 50 searches (newest first).

## 4. The tab

A **Brain** tab after Mind: an activity timeline (stacked bars per hour), then cards for Feeling (valence, arousal, mood, volatility), Drives & curiosity (+ the subject now), Fear marks (bars), Memory growth, Predictor learning (cumulative lessons by source, surprise, skill), Reading progress (a bar per book), and **Learned from the web** (when, question, query, article with link, facts; expandable). It reuses `charts.js`'s line chart and adds a bar chart. A source selector (live or a fork) and a Refresh button, as on the Mind tab.

## 5. Testing

- `brain_view` on a state dir with seeded telemetry (turn/read/lookup/consolidation/pc events) and organ files returns every section with the right counts and series; empty state returns empty sections, never errors.
- The workspace's turn record carries the new fields; `_inquire` records a lookup with its facts; reading records a `read` event per passage; consolidation records memory counts.
- The route serves live and fork sources; an unknown fork is 404.

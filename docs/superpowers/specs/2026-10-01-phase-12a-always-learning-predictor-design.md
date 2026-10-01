# Phase 12-A: an always-learning predictor (design)

**Date:** 2026-10-01
**Status:** approved design, ready for an implementation plan.
**Branch:** `phase12a-predictor`
**Builds on:** 7.6/7.6b (predictive organ v3, 768-1024-384, pretrained on dialogue), 8a reading (now interleaved and continuous), Phase 11 (volatility and learning progress read its surprise).

Phase 12 is three steps: **12-A** (this doc) the predictor learns all the time; **12-B** the console shows every organ over time and what Alpha's web searches found; **12-C** a scorecard that runs itself.

## 1. Why

Alpha's predictive-coding network is meant to be its plastic cortex, yet on this laptop it has learned from zero live turns (`n_seen = 0` since the 7.6b pretraining), and its last 19 sleeps replayed nothing: replay exits when fewer than two live transitions are buffered, before even rehearsing the pretraining dialogues, and that corpus (`data/pc_corpus.npz`, gitignored) does not exist on this machine. The organ only learns when someone talks to it, once per message. It feeds surprise to affect, salience, drives, volatility and curiosity, but between conversations it is idle.

## 2. Decisions (settled in brainstorming)

1. **Same network, kept apart by context**: reading trains the same weights as conversation (one cortex), but in its own lane, so books cannot scramble its picture of the person.
2. **Learn while reading** (passage i → passage i+1), **replay real experience in sleep** (consecutive turns from its own history and consecutive passages from the books), and **log** every lesson for the console (12-B).
3. Learning from Alpha's own words is left out: its reply is already half of every cue.

## 3. Units

### 3.1 Learning aside (`Memory_Drive/Plasticity/predictive_coding.py`)
`learn_aside(cue, target, source="reading") -> float`: one online lesson that does **not** move the conversation's trackers.
- Input: the cue (passage embedding) in the turn slot, **zeros** in the reply slot, **zeros** for history, the **neutral** context (all zeros), and **no topic** (an all-zero topic block, so the mixture gate uses the "no topic" row: reading's expert errors are tracked apart from the conversation's topics).
- Surprise before the update (as `learn`), one weight step at `eta`, the transition stored in the replay buffer tagged with its source (`_buf_src`, new, "talk" for `learn`); held-out transitions are never trained on (as now).
- It does not call `_track_inputs`, `_fit_anchor`, `_track_mean`, `_track_history` or `_track_topics`, and does not change `last_topic`.
- Counters: `lessons = {"talk": n, "reading": n, "replay": n}` (persisted in the checkpoint), and `last_aside_surprise`.

### 3.2 Reading teaches it (`Memory_Drive/Reading/reading.py`, `Core/Alpha.py`)
- `ReadingOrgan(..., on_passage=None)`: after a passage is grounded, `on_passage(item, idx, passages)` is called (fail-soft).
- The Brain wires `on_passage` to: if `idx + 1 < len(passages)`, `predictor.learn_aside(embed(passages[idx]), embed(passages[idx + 1]))` and save (throttled to every `ALPHA_PC_ASIDE_SAVE_EVERY` lessons). Embeddings use the mind's embedder.

### 3.3 Sleep replays real experience (`replay(..., extra=None)`; `Core/Alpha.py` pc_replay pass)
- `replay` no longer exits when the live buffer is small: it trains on the buffer **plus** `extra` (a list of `(cue, target)` pairs) **plus** borrowed dialogue when a corpus exists. Every pair from `extra` is turned into a full input with `_aside_input` (as 3.1).
- **Held-out guard for `extra`**: a deterministic 10% of the `extra` pairs is held out; skill on them (net vs copy-last) before and after decides the rollback when the own buffer has fewer than 3 held-out transitions (otherwise the existing guard).
- **Where `extra` comes from** (`Brain._sleep_sequences()`, capped at `ALPHA_PC_SLEEP_PAIRS`, seeded per sleep):
  - consecutive user turns from telemetry (`turn` events, in order; only pairs less than `ALPHA_PC_SLEEP_GAP_S` apart, i.e. within one conversation);
  - consecutive passages from the reading cache (`state/reading_cache/*.json`) for passages already read (`next_passage` from the ledger).
- Stats: `extra`, `extra_heldout`, `extra_skill_before/after`.

### 3.4 Visible (`Core/telemetry`)
- A `pc` telemetry event after each sleep's replay and every `ALPHA_PC_LOG_EVERY` reading lessons: `lessons` (talk/reading/replay), the last surprise per source, held-out skill (vs copy-last and vs the average turn), replay steps, rolled back.
- The console (12-B) charts these.

## 4. Settings

`ALPHA_PC_ASIDE_SAVE_EVERY` (10), `ALPHA_PC_SLEEP_PAIRS` (300), `ALPHA_PC_SLEEP_GAP_S` (1800), `ALPHA_PC_LOG_EVERY` (20).

## 5. Testing

- `learn_aside` learns (a repeated pair's surprise falls) and leaves the conversation's state untouched (history, topics, anchor, mean, input statistics and `last_topic` identical before and after); it counts its lessons.
- Reading calls `on_passage` with the right neighbours; the Brain's hook trains the predictor (lessons["reading"] rises).
- Replay with an empty live buffer and `extra` pairs takes steps (no early exit), and rolls back when it would make held-out `extra` skill worse (forced with a destructive learning rate).
- `_sleep_sequences` builds consecutive-turn pairs only within a conversation gap, and passage pairs only for passages already read.
- The full suite passes; with no `extra`, no reading and no corpus, behaviour is as before.

## 6. Out of scope

The console graphs (12-B), the self-running scorecard (12-C), a second predictor for reading, preparing the dialogue corpus on this laptop (it needs downloads), curiosity-driven reading order.

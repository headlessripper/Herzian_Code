# Phase 14: fixing what the deep audit found (design)

**Date:** 2026-10-02
**Status:** built ("fix and address all of them").
**Branch:** `phase14-fixes`
**Builds on:** Phase 13 (predictive recall), the audit of the live mind (recall, organs, telemetry, Proving Ground).

## 1. Why

The audit judged the live mind against its goal: thinking that lives in Alpha's own organs and learns from its own experience. It found organs whose signals were pinned (surprise about 0.94, arousal at 1.0, confidence always "high", volatility stuck at 0.85), credit given to the wrong turn, a recall that never compared a memory with the question, reading that drowned out lived memory and rewrote Alpha's identity, and a Proving Ground that could score an outage.

## 2. Fixes

| Problem | Fix |
|---|---|
| Recall never compares memories with the question (posthumanism for "where are my beehives?") | `GraphMemory.recall` ranks every candidate by cosine to the cue, adds the nearest memories by meaning (`ALPHA_GRAPH_RECALL_VECTOR_K`), runs even when no concept fits, drops what is below `ALPHA_WS_RECALL_MIN_SIM` (recall can be empty), and only the best `ALPHA_GRAPH_RECALL_BOOST_TOP` are strengthened. Recency and mood only nudge (`ALPHA_WS_RECALL_CONTEXT_WEIGHT`). |
| Similarity alone loses association (MiniLM cosines for a question are often 0.1-0.25; the bridge scenario lost its proof) | A memory's score = its similarity + `ALPHA_GRAPH_ASSOC_WEIGHT` x the activation of its most active concept (relative), so it comes up because it matches, is associated, or both; confidence still uses the raw similarity. Plus `ALPHA_WS_RECALL_BRIDGED` associative leap per turn. Live: `bridged:1` passed for the first time (2/2). |
| Reasoning habits were concept nodes ("answer_directly", "chat:general" seeded recall) | Habits are their own node type; only concepts and categories seed recall. |
| Reading drowns lived memory | A read fact counts `ALPHA_GRAPH_READ_WEIGHT` of a lived one, and at most `ALPHA_WS_RECALL_MAX_READ` per turn. |
| Confidence = number of memories | `SelfModel.assess(..., relevance=)`: from how well the best memory fits (`ALPHA_SELF_HIGH_RELEVANCE`, `ALPHA_SELF_MEDIUM_RELEVANCE`); the hedging line can now fire. |
| Surprise pinned near 0.94; arousal at 1.0; "excited" every turn | `Expectations` (Emotion_Drive/Arousal/expectation.py): surprise relative to its usual level and spread (adaptation). Affect, salience and drives get the unexpected part. |
| Affect's "RPE" was raw tone | RPE = outcome minus the running expectation. |
| Surprise did not gate encoding with an appraiser | Salience's appraisal path also encodes an unexpected turn. |
| Credit to the wrong turn (recall threshold, reasoning reward) | A reply is judged by the user's next message: `_pending` → `_judge_previous_reply` (relevance and reaction for recall, reaction against expectation for the reasoning arm), within `ALPHA_WS_REACTION_GAP_S`. |
| Volatility never comes down between sessions | `VolatilityMonitor.relax()`: halves every `ALPHA_VOL_HALF_LIFE_S`, applied at each turn and update. |
| Appraisal sees one message | It gets the last `ALPHA_APPRAISAL_HISTORY_CHARS` of conversation. |
| intent, task_type, emotion unused | The reasoning policy learns per `intent:task_type`; the person's emotion goes into the reply's context (theory of mind). |
| Consequence check after the reply streamed | Pre-send conflict check: on a charged turn the reply is drafted silently, checked, redrafted once if needed, then sent. |
| Prompt squeezed to 1,600 tokens | `ALPHA_WS_PROMPT_TOKEN_BUDGET` 4,000 (cortex has 8,192, one slot). |
| User model: names as loose facts, no surname cue, nothing learned when the cortex is down | Appraised "first name is X"/"surname is X" become name/surname records; "my surname is" cue; the phrase rules always run; a stored "surname is Great" migrates on load; the summary joins name and surname. |
| Junk concepts and hubs | `valid_concept` refuses function words and book furniture; the fan effect (`ALPHA_GRAPH_FAN_REF`) damps hubs; links saturate at `ALPHA_GRAPH_MAX_WEIGHT`; an exact repeat is one memory. |
| Drives pegged at 1.0 | Need levels off (exponential approach), so a long silence reads high but not pinned. |
| Textbooks rewrite identity | Autobiography and generalizing use lived episodes only; a far-off self-story must recur `ALPHA_NARRATIVE_PERSIST` sleeps before identity moves (`ALPHA_NARRATIVE_MIN_SIM`). |
| Reading stuck in front matter, filler facts | `Memory_Drive/Reading/filler.py`: front matter skipped without a cortex call; facts about the book dropped. |
| Lookups drift (dream → libertarianism) | Off-topic articles are not read (`ALPHA_LOOKUP_TOPIC_MIN_SIM`), follow-ups must match their question (`ALPHA_LOOKUP_FOLLOW_MIN_SIM`), depth 1. |
| Episodes have no when | Recalled episodes carry their stored time. |
| Fixed hourly sleep | Sleep pressure: each turn 1, each passage `ALPHA_SLEEP_READ_WEIGHT`; sleep at `ALPHA_SLEEP_PRESSURE` once quiet `ALPHA_SLEEP_IDLE_S`, or after `ALPHA_SLEEP_MAX_S` with anything new. |
| Proving Ground scores outages; forks believe the live user's name; one trial | The runner refuses to start without a cortex and stops (unfinished) if it dies; a trial with more than `ALPHA_PG_MAX_FAILED_REPLIES` failed replies records errors, not scores; `grow` checks the cortex; forks drop the user model; smoke runs 3 trials; the isolation test skips its mtime check while a live mind runs. |
| Polluted live state | `tools/clean_memory.py` (backup first): junk concepts, heavy links, duplicates, filler facts, near-empty memories, and `--reset-narrative`. Run once. |

## 3. Not in this phase (structural, next)

Goals that persist across turns and are checked; the organs deciding (whether to recall, whether to speak) rather than shaping a prompt; telling people apart; systems consolidation (often-replayed episodes into lasting facts); the 9c long-run memory benchmark; a source column in the memory store in place of the "(read in" prefix.

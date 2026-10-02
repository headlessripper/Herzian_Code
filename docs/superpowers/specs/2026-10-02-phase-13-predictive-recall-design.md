# Phase 13: predictive recall and a clean model of you (design)

**Date:** 2026-10-02
**Status:** approved direction ("Build 1 + 2 + clean").
**Branch:** `phase13-recall`
**Builds on:** 12-A (the always-learning predictor), the memory graph (text and vectors side by side), the workspace's usefulness scoring, Phase 11 (volatility, the model of you).

## 1. Why

The predictive-coding network is Alpha's plastic cortex, but in conversation it is a passenger: it is called once, after the reply is written, and only its surprise is used. In a brain the cortex's predictions drive retrieval: you sense where a conversation is going and the right memories come up before you need them. Phase 13 lets the network say "this is where we are going, fetch that", and adds a second, learned head that predicts which memory will turn out useful. The memories themselves stay where a brain keeps episodes: in the hippocampus-like memory graph (text plus a vector per observation), because a vector cannot be turned back into words and a slow learner smears one-off facts across its weights (complementary learning systems).

Separately, the live model of the user is polluted: a test name ("Samuel", heard twice in early September) and "facts" that are not about the user at all ("assistant is focused on math", "I successfully retrieved and provided the requested information", "user is asking for their name"). They all came through the appraisal's `salient_facts`, which nothing checks.

## 2. Units

### 2.1 Search memory by vector (`GraphMemory.recall_by_vector`)
`recall_by_vector(vec, k, min_sim) -> list[tuple[int, str, float]]`: the observations whose stored embedding is closest (cosine) to `vec`, as (id, text, similarity), at least `min_sim`. A normalized matrix of all observation embeddings is cached and rebuilt when the observation count changes. No vector database: numpy over a few thousand rows is well under a millisecond (an index can go behind the same call later).

### 2.2 Anticipatory recall (workspace)
Before replying, after the usual concept recall: the network predicts where the conversation is heading from this turn (`predictor.predict([turn, empty reply], context)`), and that prediction is a second query into memory (`ALPHA_ANTICIPATE_K` memories, at least `ALPHA_ANTICIPATE_MIN_SIM`, not already recalled). It is used only while the network has earned it: its held-out skill against "same as last" is at least `ALPHA_ANTICIPATE_MIN_SKILL`. Anticipated memories join the recalled ones (a thought: "anticipating: ..."). Ablatable as `anticipation`.

### 2.3 A learned retriever (`Memory_Drive/Plasticity/retriever.py`, `RetrievalHead`)
A small predictive-coding network of its own (384 → `ALPHA_RETRIEVER_HIDDEN` → 384, `state/alpha_retriever.pt`) that learns to map a turn to the memory that turns out useful for it:
- **Training** (in `_reflect`): on a turn whose recall was useful (the existing signal: relevance at least `USEFUL_RELEVANCE`), the target is the embedding of the recalled memory closest to the turn; one learning step. Its own skill is a running average of the cosine between what it predicted and the useful memory (`quality`).
- **Use** (in recall): its prediction is a third query into memory (`ALPHA_RETRIEVER_K`, at least `ALPHA_RETRIEVER_MIN_SIM`), only once `quality` reaches `ALPHA_RETRIEVER_MIN_QUALITY` after at least `ALPHA_RETRIEVER_MIN_LESSONS` lessons. Ablatable as `retriever`.

### 2.4 A clean model of you
- **The appraisal prompt** (System_MSG `workspace/appraisal`): salient_facts are durable facts about the speaker themselves (who they are, what they have, like, do, where they live); never facts about you (the listener), about this conversation, or what they are asking right now.
- **A gate in `UserModel`** (`_about_the_user(fact)`): a fact is refused if it speaks in the first person ("I", "me", "my"), names the listener ("assistant", "AI", "Alpha", "you", "your"), or describes the moment rather than the person ("is asking", "asked", "tested", "wants to know", "is surprised"). Refused facts are logged, not stored.
- **Cleanup** (`tools/clean_user_model.py`): backs up `state/alpha_user_model.json` to `state_backups/`, drops stored facts the gate refuses, and drops names the user names on the command line (`--drop-name Samuel`, also removing "first name is Samuel" facts). Run once on the live state.

### 2.5 Measuring it
New Proving Ground configs `-anticipation` and `-retriever` (not in the default set); the recall scenarios (`fact_survives_sleep`, `bridge_after_hierarchy`, `preference_generalised`, `learned_from_reading`) compare `full` against both. `snapshot_brain` gains `retriever.lessons` and `retriever.quality`.

## 3. Settings

`ALPHA_ANTICIPATE_K` (2), `ALPHA_ANTICIPATE_MIN_SIM` (0.35), `ALPHA_ANTICIPATE_MIN_SKILL` (0.0), `ALPHA_RETRIEVER_HIDDEN` (256), `ALPHA_RETRIEVER_K` (2), `ALPHA_RETRIEVER_MIN_SIM` (0.35), `ALPHA_RETRIEVER_MIN_QUALITY` (0.3), `ALPHA_RETRIEVER_MIN_LESSONS` (20), `ALPHA_RETRIEVER_QUALITY_RATE` (0.1).

## 4. Testing

- `recall_by_vector` returns the nearest texts in order, respects `min_sim`, and sees a memory added after the cache was built.
- Anticipation adds a memory near the prediction only when the network's skill clears the bar, never duplicates, and is absent when ablated.
- The retriever learns a turn → memory mapping (quality rises on repeated pairs), is used only after enough lessons at enough quality, survives a restart.
- The gate refuses each kind of non-fact and keeps real ones ("surname is Great", "lives in Lagos", "keeps beehives"); the cleanup backs up first and removes exactly what it should.
- The full suite passes; with both organs ablated recall is as before.

## 5. Out of scope

Replacing the memory stores with the network; decoding vectors back to text; a vector database; observation ids in the predictor's replay buffer (not needed for vector recall).

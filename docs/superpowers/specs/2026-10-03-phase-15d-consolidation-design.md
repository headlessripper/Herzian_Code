# Phase 15-D: lasting facts from replayed episodes (design)

**Date:** 2026-10-03
**Status:** approved design ("keep episodes, fade faster").
**Branch:** `phase15d-consolidation`
**Builds on:** 15-A (provenance), 15-B (benchmark), 15-C (people, per-person user models), sleep (replay, generalising).

## 1. Why

Complementary learning systems (McClelland, McNaughton & O'Reilly, 1995): the hippocampus stores episodes and replays them; the neocortex slowly extracts what is lasting, and an episode's details fade once its gist is held (semanticization). Alpha had episodes but no lasting fact that updates: the facts about a person expired after 30 days, sleep's "generalising" added loose sentences, and in the month run "I moved to Lagos" lost to four chatter gists that each restated "lives in Ibadan" (the gist writer also copied background into every gist).

## 2. Lasting facts with a history (the person's user model)

The per-person user model is the fact store. A fact gains `lasting` (exempt from expiry), `support` (episode ids), `since`, and `was` (the value it replaced). Replaced facts move to the person's past (`_past`: text, until). The summary in the prompt shows current facts, with "(before: Ibadan)" for a recent replacement.

## 3. Updating while awake

The appraisal always sees the current speaker's beliefs (when Alpha is sure who it is) and returns `changes`: `[{"was": belief, "now": new fact}]` when the turn changes something believed. The workspace replaces the matching fact (best word overlap with `was`), and marks the person's lived memories that mention the old value (its distinctive words, absent from the new one) as `stale`.

## 4. Consolidation in sleep (replaces "generalize")

Per person: the newest `ALPHA_CONSOLIDATE_EPISODES` lived episodes not yet consolidated are clustered by meaning (greedy, cosine at least `ALPHA_CONSOLIDATE_CLUSTER_SIM`). A cluster is ready when it has at least `ALPHA_CONSOLIDATE_MIN_EPISODES` episodes or has been recalled at least `ALPHA_CONSOLIDATE_MIN_RECALLS` times. The cortex states the lasting facts about the person in it, given their current facts, as JSON `{"facts": [{"fact", "replaces"}]}`; each becomes a lasting fact in their user model (and a `general` memory tagged with them), `replaces` replaces a held fact (and makes its episodes stale). The cluster's episodes are marked `consolidated` and their strength multiplied by `ALPHA_CONSOLIDATE_FADE` once: they stay recallable but fade faster.

## 5. Recall

A `stale` memory ranks at `ALPHA_GRAPH_STALE_WEIGHT` of its score and is labelled "(you told me, 12 days ago; since changed)".

## 6. Gists

The gist prompt asks for only what is new in the exchange, not background already known.

## 7. Storage

Observations gain `stale INTEGER DEFAULT 0` and `consolidated REAL DEFAULT 0` (additive migration).

## 8. Measuring

`ProvingGround/longrun/lives/updates.yaml` (12 days): a home and a job each told, restated in chatter many times (`lines`, a new life field for scripted extra lines), then changed once; probes 1-3 days after each telling and each change. Baseline measured before the build; the month and household re-run after.

## 9. Settings

`ALPHA_CONSOLIDATE_EPISODES` (40), `ALPHA_CONSOLIDATE_CLUSTER_SIM` (0.55), `ALPHA_CONSOLIDATE_MIN_EPISODES` (2), `ALPHA_CONSOLIDATE_MIN_RECALLS` (3), `ALPHA_CONSOLIDATE_FADE` (0.5), `ALPHA_GRAPH_STALE_WEIGHT` (0.4).

## 10. Testing

A change replaces the fact, keeps the old one as past, marks the old value's episodes stale and stale ranks lower; lasting facts never expire; clustering groups similar episodes and leaves singletons; consolidation (fake cortex) adds lasting facts, replaces, fades the episodes once; the appraisal parses `changes`; the gist prompt; the updates life compiles with its lines.

## 11. What the live runs changed (updates life, Qwen3.5-9B)

| run | retention 1/2/3d | updates | change |
|---|---|---|---|
| baseline (before 15-D) | 1.00/1.00/1.00 | 0.67 (re-scored) | the new value lost to repeated chatter ("Ibadan" three days after moving) |
| 1 | 0.50/1.00/0.50 | 0.92 | first build; the gist dropped the person's own words ("chemist" for "pharmacist") |
| 2 | 1.00/0.50/0.50 | 0.83 | gists keep their words; but the cortex's `changes` fired on passing remarks ("long day at work" replaced the job) and stale-marking matched "user"/"work" |
| 3 | 1.00/1.00/1.00 | 0.67 | changes only on the person's own word (a change cue: moved, quit, now, no longer...; never a question); stale words must be distinctive (rare in their memories); questions are never facts. The job change failed: a duplicate "works as a pharmacist" survived the replacement, and the change itself was marked stale |
| 4 | 1.00/1.00/1.00 | 1.00 | `replace` retires every fact carrying the old value; stale-marking spares memories carrying the new one |

Also: facts written to the shared `alpha_user_model.json` by a machine on older code are merged into the first person's model on every start.

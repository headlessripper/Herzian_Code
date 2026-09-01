# Alpha Phase 4: Deep Memory

**Date:** 2026-08-28
**Status:** Approved (design), proceeding to implementation plan
**Scope:** Make Alpha's memory behave like a living human memory: it fades on a
realistic forgetting curve (strengthened by retrieval), updates when re-remembered
(reconsolidation), consolidates during idle "sleep" (replay + episodic-to-semantic
generalization), and learns habits (procedural memory that biases action selection).
Built on the existing `GraphMemory` substrate and the Phase 1-3 faculties.

This is Phase 4 of the program to build Alpha's complete human cognitive
architecture. Phases 1 (core), 2 (self & other), and 3 (motivation & imagination)
are merged.

---

## 1. Problem statement

After Phases 1-3 Alpha remembers, but its memory is not yet lifelike:

1. **No realistic forgetting.** `GraphMemory` decays every edge by a flat factor on
   each consolidation pass, and **observations never fade at all**. There is no
   time-based forgetting curve and no benefit from retrieval (the spacing/testing
   effect), so memory neither forgets the trivial the way people do nor gets more
   durable for the things it keeps recalling.
2. **No reconsolidation.** Every salient exchange appends a fresh observation, so
   near-duplicate memories accumulate and an existing memory can never be *updated*
   by a later, related recall - memory bloats instead of evolving.
3. **Shallow consolidation.** The idle loop only decays and writes an autobiography
   chapter. It never *replays* salient episodes to strengthen them, and never distills
   repeated episodes into stable semantic knowledge (episodic to semantic transfer).
4. **No procedural memory.** Alpha has declarative memory (facts/events) but no memory
   of *how to do things* - no habit formation, so a situation it has handled well many
   times gets no more fluent or automatic with repetition.

## 2. Goal

Give Alpha a memory that forgets, updates, consolidates, and learns skills like a
human's.

Success looks like:

- Trivial, unretrieved memories fade and (conservatively) prune; frequently-recalled
  ones become durable. Retrieval measurably boosts a memory's retention.
- Re-encoding something very similar to an existing memory **updates that memory**
  rather than adding a duplicate.
- Idle "sleep" strengthens the most salient recent episodes and distills repeated
  patterns into durable semantic facts.
- Repeated successful actions form habits that **bias** future action selection (a
  learned prior), always still subject to the Phase 3 intent gate and inhibition.
- With the new pieces absent, behavior is exactly Phase 3 (no regression); existing
  memory DBs migrate safely.

## 3. Decisions locked during brainstorming

| Decision | Choice |
| --- | --- |
| Forgetting model | Ebbinghaus-style retention `R = exp(-elapsed / halflife)`, where `halflife` grows with `strength`; retrieval boosts strength (spacing effect) |
| Pruning | **Conservative**: hard-prune only when a memory is old AND rarely/never retrieved AND below a low retention floor. Reinforced memories are kept. |
| Reconsolidation | On encode, if a highly-similar observation exists, **merge/update** it (refresh strength, integrate new detail) instead of appending a duplicate |
| Sleep replay | Idle consolidation replays the top-salient recent episodes (reinforce their concept links) and distills repeated episodes into semantic facts via the LLM |
| Procedural memory | Habits **bias** action selection only (a prior / confidence boost); they never bypass the Phase 3 inhibition veto |
| Substrate | Add `last_accessed`, `strength`, `recall_count` columns to `observations` via a guarded add-column-if-missing migration; add supporting methods to `Storage`/`GraphMemory` |
| No regression | New faculties absent (None / disabled) -> Phase 3 behavior; old DBs load and migrate |

**Out of scope (later phases):** default-mode mind-wandering / dreaming; emotion
regulation. Also out of scope: rewriting recall's spreading-activation algorithm or
the embedding model - Phase 4 layers on top of them.

## 4. Architecture

### File layout

```
GraphMemory/
  storage.py         # MODIFY: migration + observation strength/access columns & methods
  graph_memory.py    # MODIFY: recall boosts strength; expose access/prune/similar helpers
Cognition/
  forgetting.py      # NEW: ForgettingCurve - retention math + prune decision
  reconsolidation.py # NEW: Reconsolidator - merge/update a similar existing memory
  procedural.py      # NEW: ProceduralMemory - habit strengths that bias action selection
  episodic.py        # MODIFY (small): encode routes through the Reconsolidator
Alpha.py             # MODIFY: sleep replay + generalization in consolidation_loop;
                     #         procedural record + bias in the act branch; wiring
test.py              # kept byte-identical to Alpha.py
```

### Components (each independently testable)

**`GraphMemory` substrate changes**
- `Storage`: a `_migrate()` run in `_setup()` that `ALTER TABLE observations ADD COLUMN`
  for `last_accessed REAL`, `strength REAL DEFAULT 1.0`, `recall_count INTEGER DEFAULT 0`
  only if the column is missing (checked via `PRAGMA table_info`); backfill
  `last_accessed = created` for existing rows.
- `Storage.touch_observations(ids, now, boost)`: on retrieval, set `last_accessed=now`,
  `strength = min(cap, strength + boost)`, `recall_count += 1` for the given rows.
- `Storage.prune_observations(cutoff_strength, min_age_seconds, max_recall_count, now)`:
  delete observations that are older than `min_age_seconds`, have `recall_count <=
  max_recall_count`, AND whose *current retention* is below `cutoff_strength` - the
  conservative AND. Returns count pruned.
- `Storage.observations_with_meta(...)`: return observations including
  `strength`/`last_accessed`/`recall_count` (a dataclass gains these fields, defaulting
  so old code paths are unaffected).
- `GraphMemory.recall(...)`: after selecting the observations to return, call
  `touch_observations` on them (retrieval boost). Guarded/fail-soft.
- `GraphMemory.find_similar_observation(text, threshold) -> (id, content) | None`: cosine
  similarity of the embedder's vectors against stored observation embeddings; used by the
  Reconsolidator. (The embedder already exists; this reuses it.)

**`Cognition/forgetting.py` -> `ForgettingCurve`** (pure Python).
- `retention(strength, last_accessed, now) -> float`: `exp(-(now-last_accessed)/halflife)`
  where `halflife = BASE_HALFLIFE * strength` (stronger memories fade slower). 0..1.
- `should_prune(strength, last_accessed, recall_count, now) -> bool`: the conservative
  rule - `retention < FLOOR` AND `age > MIN_AGE` AND `recall_count <= KEEP_RECALLS`.
- Named constants (`BASE_HALFLIFE`, `FLOOR`, `MIN_AGE`, `KEEP_RECALLS`) tuned so only
  true noise is pruned. Pure math, no I/O - trivially testable.

**`Cognition/reconsolidation.py` -> `Reconsolidator`** (wraps a `GraphMemory`).
- `encode(text, mentions, similarity_threshold) -> ("new"|"merged", obs_id)`: if
  `memory.find_similar_observation(text, threshold)` hits, **update** that observation
  (merge text if the new one adds detail, refresh `last_accessed`/`strength`, keep its
  id) rather than inserting; else insert a new observation (the current behavior).
- Fails soft: on any error, falls back to a plain `memory.remember(...)` insert.

**`Cognition/procedural.py` -> `ProceduralMemory`** (backed by the graph / a small store).
- `record(situation, action, success: bool)`: strengthen (or weaken) a
  `situation --habit--> action` association; a Hebbian counter of successful repetitions.
- `bias(situation, action) -> float`: a 0..1 prior for choosing `action` in `situation`,
  rising with successful repetitions (a saturating function of the count). Used only to
  *bias* selection - never to bypass inhibition.
- `strongest(situation) -> (action, bias) | None`: the most-practiced action for a
  situation, if any.
- Persists via `GraphMemory.relate(situation, action, relation="habit")` weighted edges
  (reusing the durable synapse store): each successful repetition adds weight, so the
  habit strength IS the edge weight, it survives restart, and it decays with the rest of
  the graph during consolidation. `bias` reads the edge weight via
  `GraphMemory.edge_strength(situation, action, "habit")` and maps it through a
  saturating function to 0..1. (No separate table - one durable store.)

### Modified flow

- **`EpisodicMemory.encode`** routes through the `Reconsolidator` when one is attached
  (constructor gains an optional `reconsolidator=None`; absent -> current insert
  behavior, so Phase 1-3 tests are unaffected).
- **`GraphMemory.recall`** boosts retrieved observations' strength (the testing effect).
- **`Brain.consolidation_loop`** (idle, background) additionally:
  1. **Replay**: take the top-N salient recent episodes and re-`recall`/reinforce their
     concept links (strengthening) - hippocampal replay.
  2. **Generalize**: ask the LLM to distill repeated recent episodes into 0-2 stable
     semantic facts, stored as durable observations (episodic to semantic).
  3. **Prune**: call `prune_observations(...)` with the conservative thresholds.
- **`Brain.think` act branch** (Phase 3): on a successful action, call
  `procedural.record(situation, action, True)`; when choosing, `procedural.bias(...)`
  can raise confidence in the routed action - but the intent gate + inhibition still run
  first and unchanged (bias never overrides a refusal).

## 5. Data flow

### Retrieval (every recall)
```
recall(cue):
  ... existing spreading activation selects observations ...
  storage.touch_observations(selected_ids, now, boost=BOOST)   # strengthen on retrieval
  return result                                                # (fail-soft around the touch)
```

### Encoding (salient turn, via EpisodicMemory)
```
encode(user, reply, feeling, mentions):
  if reconsolidator:
     mode, id = reconsolidator.encode(episode_text, mentions, SIMILARITY_THRESHOLD)
     # "merged" -> updated an existing near-duplicate; "new" -> inserted
  else:
     memory.remember(episode_text, mentions)     # Phase 1-3 behavior
```

### Idle consolidation (background loop, extends Phase 2/3)
```
after decay + checkpoint + autobiography chapter + drive tick:
  replay:     for ep in top_salient_recent(N): memory.recall(ep.cue)      # reinforce
  generalize: facts = llm.distill(repeated_recent_episodes)               # 0-2 facts
              for f in facts: memory.remember(f, mentions=keywords(f))
  prune:      storage.prune_observations(FLOOR, MIN_AGE, KEEP_RECALLS, now)  # conservative
```

### Action (Phase 3 act branch, extended)
```
think(text) act branch:
  ... intent gate + inhibition unchanged (refusal still wins) ...
  mind.think(text)                       # deterministic router runs the handler
  if outcome success:
     procedural.record(situation, action, True)   # habit forms/strengthens
  # bias is available to nudge selection confidence; it never overrides inhibition
```

## 6. Integration with existing code

- The substrate changes are additive and migration-guarded; `GraphMemory` used without
  the new helpers behaves as before.
- `Reconsolidator`/`ForgettingCurve`/`ProceduralMemory` are new Cognition units; Brain
  builds them and injects them (into `EpisodicMemory`, the consolidation loop, the act
  branch). Absent -> Phase 3 behavior.
- Sleep replay/generalization reuse the LLM already available (`LazyLLM`), and run only
  in the background consolidation thread.
- `alpha_drives.json` etc. are unaffected; procedural memory persists in the graph DB.

## 7. Error handling

- Migration: wrapped; if `ALTER TABLE` fails (e.g. column exists), it is detected first
  via `PRAGMA table_info` and skipped; a hard failure is logged and the store still opens
  (new columns simply absent -> forgetting features no-op).
- `touch_observations` / `prune_observations` / recall boost: fail soft (logged), never
  break a recall or a turn.
- `Reconsolidator`: on any error falls back to a plain insert (never loses the memory).
- Generalization LLM call: fails soft (skip this pass).
- `ProceduralMemory`: bias/record errors are logged and ignored; the act branch proceeds.

## 8. Testing

**Unit (no model, no GUI, no audio):**
- `ForgettingCurve`: retention decreases with elapsed time; a higher `strength` yields
  higher retention at the same age; `should_prune` is True only when all three
  conservative conditions hold, False if any fails (old-but-recalled kept; recent kept;
  strong kept).
- `Storage` migration + methods (temp DB): opening an *old-schema* DB (created without
  the new columns) migrates and backfills; `touch_observations` raises strength/recall
  and sets last_accessed; `prune_observations` deletes only rows meeting the conservative
  AND; `observations_with_meta` returns the new fields.
- `GraphMemory.recall` boosts strength of returned observations (recall twice -> strength
  and recall_count rise); `find_similar_observation` returns a near-duplicate above
  threshold and None below.
- `Reconsolidator.encode`: a near-duplicate of an existing memory -> ("merged", same id)
  and no new row; a novel memory -> ("new", new id); a raising memory -> falls back to a
  plain insert.
- `ProceduralMemory`: `record` repeated successes raises `bias`; `bias` saturates in
  [0,1]; `strongest` returns the most-practiced action; a failure lowers the habit.
- `EpisodicMemory.encode` with a `Reconsolidator` merges a duplicate; without one, inserts
  (Phase 1-3 unchanged).

**Integration (heavy, opt-in `@pytest.mark.integration`):**
- Real-LLM generalization: feed several similar episodes, run the distill step, assert a
  non-empty semantic fact is produced and stored.

## 9. Definition of done

1. Observations carry strength/last_accessed/recall_count; old DBs migrate safely.
2. Recall boosts retention (spacing effect); the forgetting curve computes retention and
   the conservative prune removes only aged, unretrieved, faded memories.
3. Re-encoding a near-duplicate updates the existing memory instead of adding a new row.
4. Idle consolidation replays salient episodes and distills repeated ones into durable
   semantic facts.
5. Successful repeated actions form habits that bias selection; inhibition still wins.
6. With the new pieces absent, behavior matches Phase 3; unit tests pass with no model,
   GUI, or audio; the opt-in integration test passes with the local model. `Alpha.py`
   and `test.py` stay byte-identical.

## 10. Roadmap (context - the final phase, not built here)

- **Phase 5 - Spontaneous mind:** default-mode mind-wandering / dreaming (offline
  recombination of memories into novel thoughts), and emotion regulation (Alpha
  modulating its own affect rather than only reacting).

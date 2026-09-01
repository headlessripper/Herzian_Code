# Alpha Phase 6: Memory Engine Gen 1

**Date:** 2026-09-01
**Status:** Approved (design), proceeding to implementation plan
**Scope:** Unify Alpha's memory behind a single `MemoryController` that does *hybrid*
retrieval — semantic vector similarity on the episodes themselves, graph spreading
activation, recency (the forgetting curve), and emotional congruence to current mood —
fixing the "Generation 0" flaws where recall was graph-only, unindexed, and blind to
recency and feeling. Built on the Phase 1-5 architecture; no new heavy dependencies.

This is Phase 6, the first phase of the "next generation" memory work. It matches the
core of the user's HUMAN-LIKE AI MEMORY ENGINE architecture (a single controller doing
hybrid retrieval across working/episodic/semantic/procedural stores). Typed knowledge-graph
extraction and an ANN index are deliberately left as clean seams for later phases.

---

## 1. Problem statement (the Gen-0 flaws, confirmed in code)

Alpha already has real semantic embeddings (`LocalTransformerEmbedder`, 384-d MiniLM,
active) and four memory faculties (working, episodic, semantic graph, procedural). The
flaw is not the vectors or the faculties — it is *retrieval*:

1. **Recall never vector-searches the episodes themselves.** `GraphMemory.recall()`
   embeds the cue, finds nearest *concept* nodes, spreads activation, then pulls
   observations only via concept -> mention graph joins. Every observation *has* an
   embedding, but direct semantic episodic retrieval is absent.
2. **The one vector scan it does is O(n) in pure Python.** A per-node `for` loop computing
   cosine one node at a time — not vectorized, not batched.
3. **Recency exists but never ranks recall.** `strength`, `last_accessed`, `recall_count`
   live on every observation and drive the `ForgettingCurve`, but recall ignores them:
   a stale memory and a fresh one rank identically.
4. **Emotion is text, not a signal.** The felt state is baked into the observation string
   as `"| felt: gloomy"`. It is never a number, never a retrieval dimension; there is no
   mood-congruent recall.
5. **No unified controller.** `GlobalWorkspace._recall_semantic` and `_recall_episodes`
   make two overlapping calls (both ultimately hit `GraphMemory.recall`) and concatenate
   the results. There is no single place that fuses signals or that a future faculty can
   query.

## 2. Goal

One `MemoryController.retrieve(cue)` that returns memories ranked by a *fusion* of
semantic similarity, associative activation, recency, and emotional congruence — the way
human recall blends what-is-similar, what-is-linked, what-is-recent, and what-fits-how-
I-feel.

Success looks like:

- A cue surfaces episodes by *direct* semantic match to the episode text, not only via
  concept mentions.
- Two episodes of equal semantic similarity are ordered by recency (fresh/strong over
  stale/weak) and by emotional congruence (an episode felt the way Alpha feels now gets a
  gentle boost — the mood-congruent memory effect).
- The vector scan is a single batched numpy matrix product, not a Python loop.
- The workspace makes exactly one retrieval call; the fused result feeds `_respond`
  exactly as the concatenated list does today.
- With the controller absent, behavior is exactly Phase 5 (no regression).

## 3. Decisions locked during brainstorming

| Decision | Choice |
| --- | --- |
| Controller boundary | **New layer over `GraphMemory`.** `MemoryController` wraps the existing `GraphMemory` + `EpisodicMemory` + `ForgettingCurve` + `AffectiveState` and does the fusion. `GraphMemory.recall()` stays intact (still used internally for the activation signal). Lowest risk; the durable store and its 199 tests are untouched. |
| Emotional recall | **Mood-congruent, weak pull.** Store `valence`+`arousal` per episode; at recall, gently boost episodes whose felt state matches Alpha's current mood. Weighted as one signal among four so it colors recall without mood-locking it. |
| Vector index | **Vectorized numpy batch scan now.** Stack all observation embeddings into one matrix, one dot-product per query. Zero new deps, exact, offline, fine well past Alpha's realistic scale. ANN (hnswlib/faiss) can slot in behind the same interface later if ever needed. |
| Typed KG / extraction | **Deferred.** Bag-of-words `mentions` stay this phase. Upgrading to typed entity/relation extraction is a large separate effort and gets its own phase. |
| No regression | Controller absent (`None`) -> the workspace keeps its current two-path recall verbatim = Phase 5. Every signal fails soft to 0. |

**Out of scope this phase:** typed-KG extractor and schema; an ANN index; changing the
`Working`/`Procedural` faculties (the controller reads episodic+semantic; procedural and
working memory are unchanged); any change to how replies are composed.

## 4. Architecture

### File layout

```
Cognition/
  memory_engine.py   # NEW: MemoryController + MemoryHit - hybrid retrieval/fusion
  episodic.py        # MODIFY: encode() accepts optional valence/arousal
  workspace.py       # MODIFY: one controller.retrieve() replaces the two recall calls
  __init__.py        # MODIFY: export MemoryController, MemoryHit
GraphMemory/
  storage.py         # MODIFY: additive valence/arousal columns; observation_matrix(); meta carries emotion
Alpha.py             # MODIFY: build MemoryController, inject into GlobalWorkspace
test.py              # kept byte-identical to Alpha.py
```

### Components (each independently testable)

**`Cognition/memory_engine.py` -> `MemoryController`** (pure orchestration; all deps injected).

```python
@dataclass
class MemoryHit:
    text: str
    score: float          # fused, normalized
    semantic: float       # cosine(cue, obs.embedding)
    activation: float     # graph spreading activation contribution
    recency: float        # ForgettingCurve.retention(strength, last_accessed, now)
    congruence: float     # emotional match to current mood (0 if episode has no felt state)
    obs_id: int
```

- Constructed with `memory: GraphMemory`, `episodic: EpisodicMemory`,
  `forgetting: ForgettingCurve`, and `affect: AffectiveState` (all optional; missing deps
  degrade that signal to 0, never raise).
- `retrieve(cue: str, k: int = 5, now: float | None = None) -> list[MemoryHit]`:
  1. **Single candidate source.** Pull `storage.observations_with_meta()` once — every
     observation with its `content`, `embedding`, `strength`, `last_accessed`,
     `recall_count`, `valence`, `arousal`. This one aligned row set is the candidate pool;
     there is no separate id/matrix query and no fragile id-union to maintain. (At Alpha's
     scale the non-semantic signals are a cheap per-row `exp`/distance; if the pool ever
     grows large, a pre-filter to the top-N semantic rows slots in here behind the same
     method.)
  2. **Signals per candidate.**
     - *semantic* = cosine(cue, obs.embedding), computed as one batched numpy product: stack
       the rows' embeddings into a matrix `M` and take `M @ embed(cue)` (both already unit
       vectors, so the dot product is cosine), clamped to a floor of 0 so it stays in [0,1].
       Rows with no embedding get semantic 0.
     - *activation* = a rank-based score from `memory.recall(cue, reinforce=False)`, whose
       `.observations` is an ordered `list[str]`. Build a map `content -> 1/(1+rank)`; a
       candidate whose `content` is in that map takes its rank score, else 0. (Content is the
       stable join key since recall returns text, not ids — matching the existing store, no
       change to `GraphMemory.recall`'s return type.)
     - *recency* = `forgetting.retention(strength, last_accessed, now)` (0 if no `forgetting`
       dep).
     - *congruence* = `1 - dist / DIST_MAX`, where `dist` is Euclidean distance between the
       episode's `(valence, arousal)` and the current `(affect.valence, affect.arousal)` and
       `DIST_MAX` is the max possible distance over the space (valence in [-1,1], arousal in
       [0,1]) so congruence lands in [0,1]. `0` when the episode has NULL felt state or
       `affect` is absent (no boost, no penalty).
  3. **Fuse.** Weight the four **raw** signals directly:
     `score = W_SEM*sem + W_ACT*act + W_REC*rec + W_EMO*cong` with named module constants.
     Every signal is already in a comparable [0,1] range by construction (clamped cosine,
     `1/(1+rank)`, retention, congruence), so no per-query normalization is applied — and
     the weights sum to 1.0, keeping `score` in [0,1]. (**Design note:** an earlier draft
     min-max normalized each signal across the candidate set; testing showed that flattens
     magnitude on small candidate sets — a microsecond recency difference could outweigh a
     large semantic match — so it was dropped in favor of raw weighting. Min-max is the one
     thing NOT to reintroduce here.)
     **Starting weights:** `W_SEM=0.45, W_ACT=0.30, W_REC=0.15, W_EMO=0.10`.
     **Conditional tuning:** if testing shows Alpha clinging to past conversational context
     instead of adapting to instructions given in recent turns, shift to
     `W_ACT=0.20, W_REC=0.25` (recency up, activation down; `W_SEM`/`W_EMO` unchanged, still
     sums to 1.0). Both sets are defined as named constants so the switch is a one-line
     change, not a re-derivation.
  4. Return the top-`k` `MemoryHit`s, highest score first.
- `retrieve_texts(cue, k) -> list[str]` convenience returning just `hit.text`, so the
  workspace substitution is a drop-in for today's `list[str]`.
- If `observations_with_meta()` is empty or numpy stacking fails, the semantic signal is 0
  for all rows and ranking falls back to the remaining signals (activation/recency); an
  empty pool returns `[]`.

**`GraphMemory/storage.py`** (additive, idempotent — the established `_migrate` pattern).
- `_migrate`: `ALTER TABLE observations ADD COLUMN valence REAL` and `... arousal REAL`
  if absent (nullable; NULL = no felt state recorded). Fails soft like the existing
  strength/recall_count migration.
- `add_observation(content, embedding, entity_ids=None, valence=None, arousal=None)`:
  write the two new columns when provided.
- `observations_with_meta()`: extend the returned `Observation` to carry `valence`/`arousal`
  (add nullable fields to the `Observation` dataclass, defaulting to `None`) and to include
  the `embedding` (already loaded). This one method is the controller's single candidate
  source — id, content, embedding, strength, last_accessed, recall_count, valence, arousal —
  so no separate matrix/id query is needed; the controller stacks the embeddings itself.

**`Cognition/episodic.py`** — `encode(user_text, reply, feeling=None, mentions=None,
valence=None, arousal=None)`: unchanged text format (still appends `"| felt: label"`), but
threads `valence`/`arousal` through to `memory.remember`/the reconsolidator so the felt
numbers persist. Backward compatible: omitting them stores NULL.
- `GraphMemory.remember(...)` and `Reconsolidator.encode(...)` gain optional
  `valence`/`arousal` pass-through to `Storage.add_observation`. Fail soft (NULL) on the
  reconsolidation merge path.

### Modified flow

- **`GlobalWorkspace.__init__`** takes an optional `controller: MemoryController | None`.
- **`GlobalWorkspace.process`**: if a controller is present, `recalled =
  self.controller.retrieve_texts(user_text, k=5)` replaces the `_recall_semantic +
  _recall_episodes` pair; the existing dedupe, the "recalling: ..." inner-monologue line,
  `self_model.assess`, `_respond`, and `_reflect` are unchanged. If the controller is
  `None`, the current two-path code runs verbatim (Phase 5).
- **`GlobalWorkspace._reflect`**: when it encodes the episode, pass the current affect's
  `valence`/`arousal` into `episodic.encode(...)` so the felt state is stored as numbers.
- **`Brain` (Alpha.py / test.py)**: build `MemoryController(memory, episodic, forgetting,
  affect)` and pass it to `GlobalWorkspace`. Absent -> old path.

## 5. Data flow

### Retrieval (replaces the two-call recall in a turn)
```
controller.retrieve(cue):
  rows       = storage.observations_with_meta()       # one aligned candidate pool
  sem[]      = stack(row.embedding) @ embed(cue)       # batched cosine
  rank_map   = { c: 1/(1+i) for i,c in memory.recall(cue, reinforce=False).observations }
  for row in rows:                                     # four signals per row
    act  = rank_map.get(row.content, 0.0)              #   associative activation
    rec  = forgetting.retention(row.strength, row.last_accessed, now)
    cong = emotional_congruence(row.valence, row.arousal, affect)   # 0 if NULL/absent
  score = W_SEM*sem + W_ACT*act + W_REC*rec + W_EMO*cong   # raw [0,1] signals, no normalization
  return top-k MemoryHit                               # -> retrieve_texts -> _respond
```

### Encode (stores the felt state as numbers)
```
_reflect(...):
  episodic.encode(user_text, reply, feeling=label,
                  valence=affect.valence, arousal=affect.arousal, mentions=cues)
    -> storage.add_observation(..., valence=?, arousal=?)   # NULL if omitted
```

## 6. Integration with existing code

- `MemoryController` is a new Cognition unit; Brain builds it and injects it into the
  workspace. Absent -> Phase 5 behavior (the workspace's old methods remain as the fallback
  and are exercised by the controller-None composition test).
- It *reuses* `GraphMemory.recall` for the activation signal (does not reimplement spreading
  activation) and `ForgettingCurve.retention` for recency (does not reimplement the curve),
  so the two hardest-won pieces are unchanged.
- Storage changes are additive and idempotent; existing databases migrate on open and old
  rows read back with NULL valence/arousal (neutral, no congruence signal). The GraphMemory
  test suite is untouched in behavior.
- The embedder is already normalized and shared, so the batched matrix product is exact
  cosine with no extra normalization.

## 7. Error handling

- `observations_with_meta()` empty -> `retrieve` returns `[]`. All-NULL or unstackable
  embeddings -> semantic signal 0 for all rows; ranking falls back to activation + recency
  (+ congruence). Any stacking error is caught and treated as semantic 0.
- Missing dep: no `forgetting` -> recency signal 0; no `affect` or NULL felt state ->
  congruence 0; no `memory` recall result -> activation 0. Any single signal that raises is
  caught and contributes 0; retrieval never raises.
- Empty candidate set -> `retrieve` returns `[]` (and `retrieve_texts` -> `[]`), which the
  workspace already handles (no "recalling" line, no memory block in the prompt).
- Migration failure -> store still opens; emotional columns simply absent and congruence is
  0 everywhere (graceful degrade to a three-signal blend).

## 8. Testing

**Unit (no model, no GUI, no audio):**
- Fusion math on a fake/temp store:
  - a candidate with the highest semantic cosine and no other signal ranks first when only
    `W_SEM` is non-zero;
  - of two candidates with equal semantic similarity, the one whose (valence, arousal)
    matches the current affect ranks above the incongruent one;
  - of two with equal semantic similarity, the fresher/stronger (higher retention) ranks
    above the stale/weak one;
  - NULL felt state -> congruence 0 (no boost, no penalty); missing `affect`/`forgetting`
    dep -> that signal 0 and retrieval still returns sensibly ranked hits;
  - empty store / empty candidate set -> `[]`; a signal function that raises is swallowed
    (contributes 0), retrieval still returns.
- `Storage`: migration adds `valence`/`arousal` idempotently (running twice is a no-op);
  `add_observation` with and without emotion round-trips; `observations_with_meta` carries
  the embedding plus the new `valence`/`arousal` fields (NULL round-trips as `None`).
- `EpisodicMemory.encode`: with valence/arousal, the stored observation has them; without,
  they are NULL (backward compat). Reconsolidation path fails soft (NULL) and does not
  raise.
- Workspace wiring (composition): with a controller present, `process` calls
  `controller.retrieve_texts` and the fused list flows into `_respond`; with controller
  `None`, the old `_recall_semantic + _recall_episodes` path runs and results are identical
  to Phase 5.

**Integration (heavy, opt-in `@pytest.mark.integration`):**
- Real embedder + real `AffectiveState` + a small seeded store: `retrieve` orders a clearly
  on-topic recent episode above an off-topic old one, and a mood-congruent episode above an
  equally-similar incongruent one. End-to-end sanity, no assertion on exact scores.

## 9. Definition of done

1. `MemoryController.retrieve` fuses semantic + activation + recency + congruence with a
   single batched vector scan, returning ranked `MemoryHit`s; `retrieve_texts` is a drop-in
   for the workspace's `list[str]`.
2. Episodes store their felt state as `valence`/`arousal` numbers (additive, idempotent
   migration; old rows read back neutral).
3. The workspace makes one retrieval call when a controller is present, and the exact
   Phase-5 two-path behavior when it is absent.
4. Emotion is a weak mood-congruent signal; recency ranks equal-similarity memories;
   neither dominates.
5. Unit tests pass with no model, GUI, or audio; the opt-in integration test passes with the
   local model; the GraphMemory suite is unchanged; `Alpha.py` and `test.py` stay
   byte-identical.

## 10. Closing note

Gen 0 stored memories well and linked them associatively, but recalled them as if the only
question were "what concepts does this cue touch?" Gen 1 asks the fuller human question —
"what is similar, what is linked, what is recent, and what fits how I feel right now?" — and
answers it through one controller. That controller is the seam the rest of the memory
engine grows from: typed-KG extraction, an ANN index, and eventually a plastic fast-weight
layer all plug in behind `retrieve()` without the workspace ever changing again.

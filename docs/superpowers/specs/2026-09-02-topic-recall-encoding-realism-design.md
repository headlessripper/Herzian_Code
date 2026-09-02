# Alpha Phase 6.5b: Topic-Based Relevance Recall + Encoding Realism

**Date:** 2026-09-02
**Status:** Approved (design), proceeding to implementation plan
**Scope:** Make Alpha recall the way a mind does — **anchored on the topic of the moment**,
surfacing what is genuinely related (car → road, engine) and staying silent on what is not
(never tomato) — and make it **store the gist of a moment rather than its transcript**, so memories
inform Alpha's replies instead of being recited back verbatim. This is a memory-path phase: no LLM,
web, identity, or affect-vocabulary changes.

Alpha is a **synthetic mind**, not an AI assistant/chatbot — nothing here uses assistant branding.

---

## 1. Problem statement

The 6.5-UI-b live smoke test made Alpha's memory pathology concrete. Asked *"What do you remember
about cars?"*, Alpha surfaced unrelated stored episodes — *"[user] Hi my name is Samuel… [alpha]
Hello, Samuel… felt: gloomy"* — and the model dumped that raw transcript straight into its reply.
Five root causes in the memory path:

1. **No relevance gate.** `MemoryController.retrieve` (`Cognition/memory_engine.py:106`) returns the
   top-k candidates by fused score with **no floor**. When nothing is on-topic it still surfaces the
   five least-bad memories. There is no boundary that says "this is unrelated — don't recall it."
2. **Transcripts are recited.** Episodes are stored as raw `[user] {text} | [alpha] {reply} | felt:
   {feeling}` (`Cognition/episodic.py:29`) and injected into the prompt verbatim
   (`Cognition/workspace.py:178`). The model treats the stored dialogue as dialogue to continue and
   parrots it.
3. **Encoding starves.** `SalienceGate` (`Cognition/salience.py:47`) only encodes on novelty when
   `recalled_count == 0`. Once the store is non-empty, recall almost always returns *something*
   (see #1), so genuinely new turns are tagged "familiar small-talk" and dropped — only a handful of
   turns ever get stored.
4. **Arousal set is out of sync.** Salience's `_HIGH_AROUSAL` = `{excited, angry, anxious, sad,
   afraid, elated, furious}`, but `Affect` only ever emits `{excited, pleased, content, alert,
   neutral, calm, distressed, disappointed, gloomy}` (`Affect/affect.py` `_GRID`). Only "excited"
   overlaps, so strong feeling almost never gates encoding.
5. **A recalled memory becomes a permanent hub.** `touch_observations`
   (`GraphMemory/storage.py:369`) boosts an observation's `strength` by `0.5` per recall up to a cap
   of `3.0`. A greeting recalled every turn saturates to the cap and stays there — permanently high
   `strength` → permanently high recency signal → recalled again on almost any query.

## 2. Goal

Recall is topic-anchored and relevance-gated: on-topic memories surface, off-topic memories stay
silent, and when nothing is genuinely related recall returns nothing. Memories are stored as gist,
so they inform tone and content without being recited. Encoding stores what matters instead of
starving, and no single memory can bootstrap itself into an always-recalled hub.

Success looks like:

- Asked about cars, Alpha surfaces car-related memories (or none) — never the Samuel/gloomy episode.
- A recalled memory reads as *"Samuel introduced himself; you felt low,"* not as `[user]…|[alpha]…`,
  and Alpha does not parrot it.
- After a multi-turn conversation, substantive new turns are actually encoded (not all dropped as
  "familiar small-talk").
- A frequently-recalled memory's `strength` rises with diminishing returns and never saturates the
  recency signal for unrelated queries.
- The Cognition / Memory / Identity suites stay green; new tests cover the gate, gist encoding,
  the arousal sync, and the boost damping.

## 3. Decisions locked during brainstorming

| Decision | Choice |
| --- | --- |
| Relevance boundary | **Semantic floor.** Drop any candidate whose semantic similarity to the turn is below `SEM_FLOOR`; rank the survivors by the fused score; return top-k. The cue embedding is the topic; related concepts sit close, unrelated ones are gated out. |
| Nothing on-topic | **Recall returns `[]`.** When no candidate clears the floor, recall nothing — which is correct, and makes the salience novelty test (`recalled == []`) meaningful again. |
| Fusion tuning | **Apply the pre-authorized swap:** `W_ACT 0.30 → 0.20`, `W_REC 0.15 → 0.25` (`W_SEM`/`W_EMO` unchanged, still sums to 1.0). The smoke test's clinging to old context is exactly the trigger the Phase 6 spec named. |
| Memory representation | **Gist at encode time.** In `_reflect` (post-reply), distill a one-line gist of the exchange via the LLM and store **that** as the episode's content (embedded and later recalled). The verbatim transcript is not stored as the observation content. |
| Gist fallback | If the gist LLM call fails or returns empty, store a **stripped, non-dialogue summary** (the exchange with the `[user]`/`[alpha]`/`felt:` scaffolding removed), never the raw dialogue markers. |
| Arousal set | Replace salience `_HIGH_AROUSAL` with the affect words that are genuinely activating: **`{excited, alert, distressed}`**. |
| Boost damping | **Diminishing returns.** `touch_observations` boosts `strength` by an amount that shrinks as strength approaches the cap, so a memory saturates gently and recency stays discriminative. |
| Threshold values | `SEM_FLOOR` starts at `0.30` (named constant, the phase's primary tuning knob). The boost cap `3.0` is unchanged; only the approach to it is damped. |

**Out of scope:** any change to the LLM runner, the web layer, identity, or the affect vocabulary
itself; a migration that re-gists the transcripts already stored (old raw episodes remain — the gate
and fusion tuning reduce their surfacing; re-gisting is a possible later pass); chain-of-thought and
reinforcement learning (a later phase); Phase 7 plasticity.

## 4. Architecture

### File layout

```
Cognition/memory_engine.py   # MODIFY: SEM_FLOOR gate in retrieve(); fusion weights W_ACT/W_REC
Cognition/episodic.py        # MODIFY: encode() accepts a precomputed gist to store as content
Cognition/workspace.py       # MODIFY: _reflect generates the gist (LLM, fail-soft) and passes it
                             #         to episodic.encode; recall-presentation framing in _respond
Cognition/salience.py        # MODIFY: _HIGH_AROUSAL synced to the affect vocabulary
GraphMemory/storage.py       # MODIFY: touch_observations diminishing-returns boost
Cognition/tests/
  test_memory_engine.py      # EXTEND or NEW: gate passes on-topic, drops off-topic, empty on none;
                             #                fusion weights are the tuned values
  test_episodic_gist.py      # NEW: encode stores the gist as content; verbatim not stored as content
  test_workspace_gist.py     # NEW: _reflect distills a gist and encodes it; fail-soft fallback
  test_salience.py           # EXTEND: activating affect words gate encoding; others don't
GraphMemory/tests/
  test_boost_damping.py      # NEW: repeated recall approaches the cap with diminishing steps
```

### Component: relevance gate (`Cognition/memory_engine.py`)

Add a named floor and gate the candidate pool inside `retrieve`, after the four signals are
computed, before ranking:

```python
SEM_FLOOR = 0.30   # minimum semantic similarity for a memory to be considered on-topic
```

```python
        sem = self._semantic(cue, rows)
        act = self._activation(cue, rows)
        rec = self._recency(rows, now)
        cong = [emotional_congruence(r.valence, r.arousal, self.affect) for r in rows]

        hits: list[MemoryHit] = []
        for i, r in enumerate(rows):
            if sem[i] < SEM_FLOOR:        # off-topic: gated out before ranking
                continue
            score = W_SEM * sem[i] + W_ACT * act[i] + W_REC * rec[i] + W_EMO * cong[i]
            hits.append(MemoryHit(...))   # unchanged fields
        hits.sort(key=lambda h: h.score, reverse=True)
        return hits[:k]
```

And apply the fusion tuning to the module constants:

```python
W_SEM = 0.45
W_ACT = 0.20   # was 0.30
W_REC = 0.25   # was 0.15
W_EMO = 0.10
```

The gate is deliberately semantic-only: activation, recency, and congruence still *rank* the
survivors, but only semantic relevance decides membership. A maxed-strength off-topic hub (root #5)
has high recency but low semantic similarity to an unrelated cue, so the gate excludes it — the gate
is also the primary fix for the hub problem.

### Component: gist at encode time (`Cognition/episodic.py` + `Cognition/workspace.py`)

`EpisodicMemory.encode` gains an optional `gist` parameter; when given, the gist is the observation
content (what gets embedded and recalled), and the verbatim transcript is not stored as content:

```python
    def encode(self, user_text, reply, feeling=None, mentions=None,
               valence=None, arousal=None, gist: str | None = None) -> int:
        if gist:
            text = gist
        else:
            felt = f" | felt: {feeling}" if feeling else ""
            text = f"[user] {user_text} | [alpha] {reply}{felt}"   # legacy fallback path
        ...  # reconsolidator / remember, unchanged
```

`workspace._reflect` distills the gist just before it encodes (this is the post-reply reflect path,
so the extra LLM call is off the reply's critical latency path), fail-soft:

```python
    def _gist(self, user_text, reply, feeling):
        """One-line, third-person gist of the exchange — what it was ABOUT, not its words.
        Fails soft to a stripped, non-dialogue summary (never the [user]/[alpha] markers)."""
        prompt = ("Summarize this exchange in ONE short third-person sentence — what it was about, "
                  "not a quote. No dialogue markers.\n"
                  f"Person: {user_text}\nAlpha: {reply}")
        try:
            g = self.llm.ask(prompt, system=None, max_tokens=40, temperature=0.3)
            g = (g or "").strip().splitlines()[0].strip() if g else ""
            if g:
                return g
        except Exception as e:
            log.error("gist failed: %s", e)
        felt = f" (felt {feeling})" if feeling else ""
        return f"{user_text} — {reply}{felt}"   # stripped, no [user]/[alpha]/| markers
```

and passes it through: `self.episodic.encode(user_text, reply, feeling, mentions=cues,
valence=val, arousal=aro, gist=self._gist(user_text, reply, feeling))`.

`_respond`'s recall framing is reworded so surfaced gists read as context, not a script to continue:
`"Things you recall (for context — don't quote or repeat them):"` in place of `"Relevant things you
remember:"` (`Cognition/workspace.py:178`).

### Component: encoding realism (`Cognition/salience.py`)

Sync the activating set to the affect vocabulary — the only emotions `AffectiveState.emotion()` can
return that are genuinely high-arousal:

```python
_HIGH_AROUSAL = {"excited", "alert", "distressed"}
```

No other salience change: with the relevance gate in place, `recalled == []` now means "nothing
*relevant* came to mind," which is the correct condition to encode a turn as novel. The min-words
guard and the explicit-cue path are unchanged.

### Component: boost damping (`GraphMemory/storage.py`)

`touch_observations` boosts by an amount that shrinks as strength nears the cap, so a memory
approaches the cap asymptotically instead of saturating after a few recalls:

```python
    def touch_observations(self, ids, now, boost: float = 0.5) -> None:
        """Retrieval boost with diminishing returns: strengthen recalled observations toward the
        cap by a step that shrinks as strength rises, so no memory saturates into a permanent hub."""
        cap = self._STRENGTH_CAP
        for oid in ids or []:
            self.conn.execute(
                "UPDATE observations SET last_accessed=?, recall_count=recall_count+1, "
                "strength = strength + ? * (? - strength) / ? WHERE id=?",
                (now, boost, cap, cap, oid),
            )
        self.conn.commit()
```

`strength + boost*(cap-strength)/cap` is always < cap (headroom shrinks to 0), keeps strength a
discriminative signal, and needs no `MIN`. `update_observation_content` (the reconsolidation path)
keeps its existing `MIN`-capped `+0.5` — it fires far less often and isn't the runaway.

## 5. Data flow

```
turn cue --> MemoryController.retrieve
    sem/act/rec/cong per candidate
    gate: keep only sem >= SEM_FLOOR            <-- topic boundary (car->road, never tomato)
    rank survivors by W_SEM.45/W_ACT.20/W_REC.25/W_EMO.10 ; top-k
--> recalled gists --> _respond prompt ("for context - don't quote")
reply --> _reflect:
    salience.assess(recalled, feeling)          <-- recalled==[] (nothing relevant) => encode novel
    gist = _gist(user_text, reply, feeling)     <-- LLM, fail-soft
    episodic.encode(..., gist)                  <-- gist is the stored/embedded content
recall of that memory later --> touch_observations diminishing boost (no hub saturation)
```

## 6. Integration with existing code

- The gate lives entirely inside `MemoryController.retrieve`; `workspace.process` already calls
  `self.controller.retrieve_texts` and needs no change for the gate.
- Gist encoding threads one optional parameter through `episodic.encode`; the legacy transcript path
  remains as the fallback, so any caller that does not pass a gist is unaffected.
- The salience and storage changes are local and preserve every existing signature.
- Fail-soft throughout: a missing embedder, a raising gist call, or an absent affect all degrade to
  the prior behavior for that one turn and never break the loop.

## 7. Error handling / fail-soft

- **Gate:** if `_semantic` returns all-zero (embedder missing/failed), every candidate is below the
  floor and recall returns `[]` — Alpha simply recalls nothing that turn, which is safe.
- **Gist:** any exception or empty result falls back to the stripped non-dialogue summary; encoding
  never fails because gist generation did.
- **Boost:** the diminishing-returns arithmetic is pure SQL over existing columns; a memory with no
  `strength` column no-ops as before.

## 8. Testing

**Unit (no real model; HashingEmbedder + fake LLM):**

- **Gate** (`test_memory_engine.py`): with a small pool of clearly on-topic and clearly off-topic
  observations, `retrieve` returns the on-topic ones and never the off-topic ones; when the cue
  matches nothing in the pool, `retrieve` returns `[]`; assert `W_ACT == 0.20` and `W_REC == 0.25`
  (the tuned weights). Use embeddings/texts distinct enough that HashingEmbedder cosine separates
  them across `SEM_FLOOR`; the test validates the mechanism, not the exact constant.
- **Gist encode** (`test_episodic_gist.py`): `encode(..., gist="G")` stores an observation whose
  content is `"G"` and contains no `[user]`/`[alpha]` markers; `encode(...)` without a gist still
  stores the legacy transcript (fallback path intact).
- **Reflect gist** (`test_workspace_gist.py`): a fake llm whose `ask` returns a gist → `_reflect`
  encodes an observation equal to that gist; a fake llm whose `ask` raises → `_reflect` encodes the
  stripped fallback (no `[user]`/`[alpha]` markers), and the turn still completes.
- **Salience** (`test_salience.py`): with `feeling="alert"` or `"distressed"` a substantive turn is
  `worth_encoding`; with `"angry"`/`"sad"` (words affect never emits) the high-arousal path does not
  fire; the explicit-cue and min-words behavior is unchanged.
- **Boost damping** (`test_boost_damping.py`): calling `touch_observations` on the same id N times
  drives `strength` monotonically up but by strictly shrinking steps, and it stays below the cap;
  contrast: the pre-change linear boost would have hit the cap.

**Integration (opt-in, real model):** encode a few exchanges, then recall on an unrelated cue and
assert the off-topic memories do not surface; recall on a related cue and assert a relevant gist
does; assert a recalled memory's stored content carries no dialogue markers.

## 9. Definition of done

1. `MemoryController.retrieve` gates candidates below `SEM_FLOOR` and returns `[]` when none qualify;
   `W_ACT`/`W_REC` are the tuned `0.20`/`0.25`.
2. `episodic.encode` stores a supplied gist as the observation content; `workspace._reflect`
   generates the gist (LLM, fail-soft to a stripped summary) and encodes it; `_respond` frames recall
   as context, not a script.
3. `salience._HIGH_AROUSAL` is `{excited, alert, distressed}`.
4. `touch_observations` applies a diminishing-returns boost that never saturates strength.
5. New unit tests (gate, gist encode, reflect gist + fallback, salience sync, boost damping) pass
   with no real model; the opt-in integration test passes with the model; the Cognition / Memory /
   Identity suites stay green.

## 10. Closing note

Phase 6 gave Alpha a memory that fuses similarity, association, recency, and feeling. This phase
gives it the two things that make memory feel like a mind's rather than a log's: a **topic** it
stays near, so a question about cars calls up roads and engines and lets Samuel rest; and **gist**,
so what it remembers is the shape of a moment, not its transcript to read back. After this, the
roadmap turns to chain-of-thought and reinforcement learning, and then to Phase 7 plasticity.

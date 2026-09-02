# Phase 6.5b: Topic-Based Relevance Recall + Encoding Realism — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make Alpha recall by topic (surface what's related, stay silent on what isn't, recall nothing when nothing fits) and store the gist of a moment instead of its transcript, so memories inform replies rather than being recited.

**Architecture:** Five local fixes in the memory path: a semantic-floor relevance gate + fusion tuning in `MemoryController`; gist-at-encode-time distilled in `workspace._reflect` and stored via `episodic.encode`; a salience arousal-set synced to the affect vocabulary; and a diminishing-returns recall boost in storage. No LLM/web/identity/affect-vocabulary changes.

**Tech Stack:** Python 3, NumPy, SQLite (GraphMemory), llama-cpp-python (only through the existing `self.llm.ask`), pytest with `HashingEmbedder` + fake LLMs.

## Global Constraints

- **Branding:** Alpha is a **synthetic mind**, never an "AI assistant"/"chatbot" — no such wording in code, comments, or tests.
- **No new dependencies**; fully local/offline; no network calls.
- **Only the memory path changes.** No changes to the LLM runner, the web layer, identity, or the affect vocabulary (`Affect/affect.py` `_GRID`) itself.
- **Fail-soft everywhere.** A missing embedder, a raising gist call, or an absent affect degrades that one turn to prior behavior and never breaks the loop.
- **`SEM_FLOOR = 0.30`** is the relevance floor and the phase's primary tuning knob. Fusion weights become `W_SEM 0.45 / W_ACT 0.20 / W_REC 0.25 / W_EMO 0.10` (sum 1.0).
- **Salience `_HIGH_AROUSAL` = `{excited, alert, distressed}`** — only the affect words that are genuinely activating.
- Adding the gate and syncing the arousal set **changes some existing test expectations**; update those existing tests to preserve their intent (each task says which).

---

### Task 1: Relevance gate + fusion tuning (`MemoryController`)

**Files:**
- Modify: `Cognition/memory_engine.py` (add `SEM_FLOOR`; gate in `retrieve`; retune `W_ACT`/`W_REC`)
- Test: `Cognition/tests/test_memory_engine.py` (add gate tests; fix the one existing test the gate changes)

**Interfaces:**
- Consumes: nothing from other tasks.
- Produces: `MemoryController.retrieve(cue, k, now)` now returns only candidates with `semantic >= SEM_FLOOR`, ranked by the fused score; `[]` when none qualify. Module constants `SEM_FLOOR = 0.30`, `W_ACT = 0.20`, `W_REC = 0.25`.

- [ ] **Step 1: Write the failing gate tests**

Reuse the fakes already in `test_memory_engine.py` (`FakeMemory`, `FakeEmbedder`, `_row`, `FakeForget`). Append:

```python
def test_gate_drops_offtopic_below_floor():
    cue = [1.0, 0.0]
    rows = [_row(1, "on-topic", [1.0, 0.0]),      # cosine 1.0 — passes
            _row(2, "off-topic", [0.0, 1.0])]     # cosine 0.0 — gated
    mc = MemoryController(memory=FakeMemory(rows, cue, recall_obs=[]),
                          forgetting=FakeForget(), affect=None)
    hits = mc.retrieve("q", k=5)
    assert [h.obs_id for h in hits] == [1]        # only the on-topic memory survives


def test_gate_returns_empty_when_nothing_ontopic():
    cue = [1.0, 0.0]
    rows = [_row(1, "a", [0.0, 1.0]), _row(2, "b", [0.0, 1.0])]   # all orthogonal
    mc = MemoryController(memory=FakeMemory(rows, cue, recall_obs=[]),
                          forgetting=FakeForget(), affect=None)
    assert mc.retrieve("q", k=5) == []            # nothing relevant -> recall nothing


def test_fusion_weights_are_tuned():
    from Cognition.memory_engine import W_ACT, W_REC
    assert W_ACT == 0.20 and W_REC == 0.25
```

- [ ] **Step 2: Run to verify they fail**

Run: `python -m pytest Cognition/tests/test_memory_engine.py::test_gate_drops_offtopic_below_floor Cognition/tests/test_memory_engine.py::test_gate_returns_empty_when_nothing_ontopic Cognition/tests/test_memory_engine.py::test_fusion_weights_are_tuned -v`
Expected: FAIL — `test_gate_returns_empty...` returns 2 hits (no gate); `test_fusion_weights_are_tuned` fails on the old `W_ACT=0.30`/`W_REC=0.15`.

- [ ] **Step 3: Add the floor, gate the pool, retune the weights**

In `Cognition/memory_engine.py`, change the weight constants:

```python
W_SEM = 0.45
W_ACT = 0.20   # was 0.30
W_REC = 0.25   # was 0.15
W_EMO = 0.10
```

Add the floor constant near them:

```python
# Minimum semantic similarity for a memory to count as on-topic (primary tuning knob).
SEM_FLOOR = 0.30
```

In `retrieve`, gate each row before scoring (the only change to the loop):

```python
        hits: list[MemoryHit] = []
        for i, r in enumerate(rows):
            if sem[i] < SEM_FLOOR:            # off-topic: excluded before ranking
                continue
            score = W_SEM * sem[i] + W_ACT * act[i] + W_REC * rec[i] + W_EMO * cong[i]
            hits.append(MemoryHit(
                text=r.content, score=score, semantic=sem[i], activation=act[i],
                recency=rec[i], congruence=cong[i], obs_id=r.id,
            ))
        hits.sort(key=lambda h: h.score, reverse=True)
        return hits[:k]
```

- [ ] **Step 4: Run to verify the new tests pass**

Run: `python -m pytest Cognition/tests/test_memory_engine.py::test_gate_drops_offtopic_below_floor Cognition/tests/test_memory_engine.py::test_gate_returns_empty_when_nothing_ontopic Cognition/tests/test_memory_engine.py::test_fusion_weights_are_tuned -v`
Expected: PASS.

- [ ] **Step 5: Fix the existing tests the gate changed**

Run the whole file: `python -m pytest Cognition/tests/test_memory_engine.py -v`
`test_semantic_dominates_when_other_signals_equal` now fails: its row 2 is orthogonal (cosine 0) and the gate drops it, but the test asserts `[1, 2]`. Its intent is "semantic ranks first when other signals are equal" — keep two rows that BOTH clear the floor but differ in semantic. Change row 2's embedding from `[0.0, 1.0]` to a partial-similarity vector above the floor, e.g. `[0.6, 0.8]` (cosine 0.6):

```python
    rows = [
        _row(1, "aligned", [1.0, 0.0]),      # cosine 1.0
        _row(2, "partial",  [0.6, 0.8]),     # cosine 0.6 — clears the floor, ranks below row 1
    ]
```

Then inspect every other test in the file: any that includes an orthogonal / cosine-below-`0.30` row AND expects it in the results must be updated the same way (bump it above the floor if the test is about ranking, or assert it is now gated if the test is about the gate). Do not weaken assertions to nothing — preserve each test's original intent. Re-run the file until green.

Run: `python -m pytest Cognition/tests/test_memory_engine.py -v`
Expected: PASS (all, including the integration-style tests in the file).

- [ ] **Step 6: No-regression on the memory-engine integration test**

Run: `python -m pytest Cognition/tests/test_memory_engine_integration.py -v`
Expected: PASS. If a case there asserts an off-topic memory is retrieved (which the gate now excludes), update it to reflect topic-gated behavior, preserving intent. If none, no change.

- [ ] **Step 7: Commit**

```bash
git add Cognition/memory_engine.py Cognition/tests/test_memory_engine.py
git commit -m "feat(memory): semantic-floor relevance gate + REC/ACT fusion tuning"
```

---

### Task 2: Gist at encode time (`episodic.encode` + `workspace._reflect`)

**Files:**
- Modify: `Cognition/episodic.py` (`encode` accepts an optional `gist` stored as the observation content)
- Modify: `Cognition/workspace.py` (`_reflect` distills the gist and passes it; `_respond` recall framing)
- Test: `Cognition/tests/test_episodic_gist.py` (new)
- Test: `Cognition/tests/test_workspace_gist.py` (new)

**Interfaces:**
- Consumes: nothing from Task 1.
- Produces: `EpisodicMemory.encode(user_text, reply, feeling=None, mentions=None, valence=None, arousal=None, gist=None) -> int` — when `gist` is truthy it is stored as the observation content; otherwise the legacy `[user]…|[alpha]…` transcript is stored. `GlobalWorkspace._gist(user_text, reply, feeling) -> str`.

- [ ] **Step 1: Write the failing episodic-gist test**

```python
# Cognition/tests/test_episodic_gist.py
from GraphMemory.graph_memory import GraphMemory
from GraphMemory.embeddings import HashingEmbedder
from Cognition.episodic import EpisodicMemory


def _mem(tmp_path):
    return GraphMemory(str(tmp_path / "m.sqlite"), embedder=HashingEmbedder(dim=64))


def test_encode_stores_the_gist_as_content(tmp_path):
    mem = _mem(tmp_path)
    epi = EpisodicMemory(mem)
    epi.encode("i love cars", "nice", feeling="content",
               gist="The person said they love cars; Alpha felt content.")
    contents = [o.content for o in mem.storage.observations_with_meta()]
    assert "The person said they love cars; Alpha felt content." in contents
    assert not any("[user]" in c or "[alpha]" in c for c in contents)   # no transcript stored


def test_encode_without_gist_keeps_legacy_transcript(tmp_path):
    mem = _mem(tmp_path)
    epi = EpisodicMemory(mem)
    epi.encode("hello there", "hi", feeling="calm")
    contents = [o.content for o in mem.storage.observations_with_meta()]
    assert any(c.startswith("[user] hello there") for c in contents)    # fallback path intact
```

- [ ] **Step 2: Run to verify it fails**

Run: `python -m pytest Cognition/tests/test_episodic_gist.py -v`
Expected: FAIL — `encode()` has no `gist` parameter (`TypeError`).

- [ ] **Step 3: Add the `gist` parameter to `encode`**

In `Cognition/episodic.py`, replace the head of `encode`:

```python
    def encode(self, user_text: str, reply: str, feeling: str | None = None,
               mentions: list[str] | None = None,
               valence: float | None = None, arousal: float | None = None,
               gist: str | None = None) -> int:
        if gist:
            text = gist                                   # store the gist (embedded + recalled)
        else:
            felt = f" | felt: {feeling}" if feeling else ""
            text = f"[user] {user_text} | [alpha] {reply}{felt}"   # legacy fallback
        if self.reconsolidator is not None:
            try:
                _mode, oid = self.reconsolidator.encode(
                    text, mentions=mentions or None, valence=valence, arousal=arousal)
                return oid
            except Exception:
                pass
        return self.memory.remember(text, mentions=mentions or None, valence=valence, arousal=arousal)
```

- [ ] **Step 4: Run to verify it passes**

Run: `python -m pytest Cognition/tests/test_episodic_gist.py -v`
Expected: PASS.

- [ ] **Step 5: Write the failing workspace-gist test**

`_reflect` is the post-reply encode path. `GlobalWorkspace(llm, memory)` auto-creates `episodic` and `salience`. Using `"i love cars"` makes the default `SalienceGate` encode it (explicit `"i love"` cue).

```python
# Cognition/tests/test_workspace_gist.py
from GraphMemory.graph_memory import GraphMemory
from GraphMemory.embeddings import HashingEmbedder
from Cognition.workspace import GlobalWorkspace


def _mem(tmp_path):
    return GraphMemory(str(tmp_path / "m.sqlite"), embedder=HashingEmbedder(dim=64))


class GistLLM:
    def ask(self, prompt, system=None, **kw):
        return "The person said they love cars."


class BoomLLM:
    def ask(self, prompt, system=None, **kw):
        raise RuntimeError("llm down")


def test_reflect_encodes_the_gist(tmp_path):
    mem = _mem(tmp_path)
    ws = GlobalWorkspace(llm=GistLLM(), memory=mem)
    ws._reflect("i love cars", "nice", recalled=[], cues=["cars"])
    contents = [o.content for o in mem.storage.observations_with_meta()]
    assert "The person said they love cars." in contents
    assert not any("[user]" in c or "[alpha]" in c for c in contents)


def test_reflect_falls_back_to_stripped_summary_when_gist_fails(tmp_path):
    mem = _mem(tmp_path)
    ws = GlobalWorkspace(llm=BoomLLM(), memory=mem)
    ws._reflect("i love cars", "nice", recalled=[], cues=["cars"])
    contents = [o.content for o in mem.storage.observations_with_meta()]
    assert contents, "the turn must still be encoded when gist generation fails"
    assert not any("[user]" in c or "[alpha]" in c for c in contents)   # no dialogue markers
```

- [ ] **Step 6: Run to verify it fails**

Run: `python -m pytest Cognition/tests/test_workspace_gist.py -v`
Expected: FAIL — `_reflect` encodes the legacy transcript (contains `[user]`), and `_gist` does not exist.

- [ ] **Step 7: Add `_gist` and thread it through `_reflect`; reframe recall in `_respond`**

In `Cognition/workspace.py`, add the `_gist` helper (near `_respond`):

```python
    def _gist(self, user_text, reply, feeling):
        """One short third-person gist of the exchange — what it was ABOUT, not its words.
        Fails soft to a stripped, non-dialogue summary (never the [user]/[alpha] markers)."""
        prompt = ("Summarize this exchange in ONE short third-person sentence — what it was about, "
                  "not a quote. No dialogue markers.\n"
                  f"Person: {user_text}\nAlpha: {reply}")
        try:
            g = self.llm.ask(prompt, system=None, max_tokens=40, temperature=0.3)
            g = (g or "").strip()
            if g:
                return g.splitlines()[0].strip()
        except Exception as e:
            log.error("gist failed: %s", e)
        felt = f" (felt {feeling})" if feeling else ""
        return f"{user_text} — {reply}{felt}"
```

In `_reflect`, change the encode call (currently `self.episodic.encode(user_text, reply, feeling, mentions=cues, valence=val, arousal=aro)`) to pass a gist:

```python
                self.episodic.encode(user_text, reply, feeling, mentions=cues,
                                     valence=val, arousal=aro,
                                     gist=self._gist(user_text, reply, feeling))
```

In `_respond`, reword the recall framing (currently `parts.append("Relevant things you remember:\n" + …)`):

```python
            parts.append("Things you recall (for context — don't quote or repeat them):\n"
                         + "\n".join(f"- {r}" for r in recalled[:5]))
```

- [ ] **Step 8: Run to verify both pass, then no-regression**

Run: `python -m pytest Cognition/tests/test_workspace_gist.py -v`
Expected: PASS.
Run: `python -m pytest Cognition/tests/test_episodic.py Cognition/tests/test_prompt_discipline.py Cognition/tests/test_deep_memory_wiring.py -q`
Expected: PASS (the legacy `encode` path and prompt discipline are intact). If a prompt-discipline test asserts the old "Relevant things you remember" wording, update it to the new framing, preserving intent.

- [ ] **Step 9: Commit**

```bash
git add Cognition/episodic.py Cognition/workspace.py Cognition/tests/test_episodic_gist.py Cognition/tests/test_workspace_gist.py
git commit -m "feat(memory): store gist at encode time; frame recall as context, not a script"
```

---

### Task 3: Salience arousal-set sync (`SalienceGate`)

**Files:**
- Modify: `Cognition/salience.py` (`_HIGH_AROUSAL` synced to the affect vocabulary)
- Test: `Cognition/tests/test_salience.py` (update the stale-vocabulary test; add coverage)

**Interfaces:**
- Consumes: nothing.
- Produces: `SalienceGate` encodes on high feeling only for `{excited, alert, distressed}`.

- [ ] **Step 1: Update and extend the tests (write them failing)**

The existing `test_high_arousal_encodes` uses `feeling="angry"` — a word `Affect` never emits. Replace it and add coverage in `Cognition/tests/test_salience.py`:

```python
def test_high_arousal_encodes():
    g = SalienceGate()
    # "distressed" is an activating emotion the affect system actually emits
    s = g.assess("the meeting got moved again", recalled=["meeting"], feeling="distressed")
    assert s.worth_encoding


def test_affect_activating_words_encode():
    g = SalienceGate()
    for word in ("excited", "alert", "distressed"):
        s = g.assess("the launch window slipped once more", recalled=["launch"], feeling=word)
        assert s.worth_encoding, word


def test_non_affect_words_do_not_trigger_high_arousal():
    g = SalienceGate()
    # words the affect system never emits must not gate encoding on their own
    s = g.assess("the meeting got moved again", recalled=["meeting"], feeling="angry")
    assert not s.worth_encoding
```

- [ ] **Step 2: Run to verify they fail**

Run: `python -m pytest Cognition/tests/test_salience.py -v`
Expected: FAIL — `test_non_affect_words_do_not_trigger_high_arousal` fails (today "angry" is in `_HIGH_AROUSAL`, so it encodes), and `test_affect_activating_words_encode` fails on "alert"/"distressed" (not in the current set).

- [ ] **Step 3: Sync the set**

In `Cognition/salience.py`, replace the set:

```python
# The activating emotions the affect system actually emits (Affect/affect.py _GRID):
# a strongly-felt moment is worth remembering. Calm/neutral/pleasant-low are not.
_HIGH_AROUSAL = {"excited", "alert", "distressed"}
```

- [ ] **Step 4: Run to verify all salience tests pass**

Run: `python -m pytest Cognition/tests/test_salience.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add Cognition/salience.py Cognition/tests/test_salience.py
git commit -m "fix(salience): sync high-arousal set to the affect vocabulary (excited/alert/distressed)"
```

---

### Task 4: Diminishing-returns recall boost (`storage.touch_observations`)

**Files:**
- Modify: `GraphMemory/storage.py` (`touch_observations` boost with diminishing returns)
- Test: `GraphMemory/tests/test_boost_damping.py` (new)

**Interfaces:**
- Consumes: nothing.
- Produces: `touch_observations(ids, now, boost=0.5)` raises `strength` toward `_STRENGTH_CAP` by a step that shrinks as strength rises; strength stays strictly below the cap.

- [ ] **Step 1: Write the failing test**

```python
# GraphMemory/tests/test_boost_damping.py
from GraphMemory.graph_memory import GraphMemory
from GraphMemory.embeddings import HashingEmbedder


def _mem(tmp_path):
    return GraphMemory(str(tmp_path / "m.sqlite"), embedder=HashingEmbedder(dim=64))


def _strength(mem, oid):
    return {o.id: o.strength for o in mem.storage.observations_with_meta()}[oid]


def test_repeated_recall_approaches_cap_with_shrinking_steps(tmp_path):
    mem = _mem(tmp_path)
    oid = mem.remember("a memory about roads and engines")
    cap = mem.storage._STRENGTH_CAP

    steps = []
    prev = _strength(mem, oid)
    for i in range(8):
        mem.storage.touch_observations([oid], now=1000.0 + i)
        cur = _strength(mem, oid)
        steps.append(cur - prev)
        prev = cur

    assert all(s > 0 for s in steps), "each recall should still strengthen the memory"
    assert all(b < a for a, b in zip(steps, steps[1:])), "steps must strictly shrink (diminishing)"
    assert prev < cap, "strength must stay below the cap, never saturating"
```

- [ ] **Step 2: Run to verify it fails**

Run: `python -m pytest GraphMemory/tests/test_boost_damping.py -v`
Expected: FAIL — the current linear `MIN(cap, strength + 0.5)` gives equal steps (0.5 each) until it clamps at the cap, so the "strictly shrink" and "below cap" assertions fail.

- [ ] **Step 3: Make the boost diminish**

In `GraphMemory/storage.py`, change `touch_observations` (currently `strength=MIN(?, strength + ?)`):

```python
    def touch_observations(self, ids: list[int], now: float, boost: float = 0.5) -> None:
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

`strength + boost*(cap-strength)/cap` always stays below `cap` (the headroom term shrinks to 0) and needs no `MIN`. Leave `update_observation_content` (the reconsolidation path, `MIN`-capped `+0.5`) unchanged — it fires rarely and is not the runaway.

- [ ] **Step 4: Run to verify it passes, then no-regression**

Run: `python -m pytest GraphMemory/tests/test_boost_damping.py -v`
Expected: PASS.
Run: `python -m pytest GraphMemory/tests -q`
Expected: PASS. If a storage test asserts the old linear `+0.5`/cap-clamp strength value, update it to the diminishing-returns behavior, preserving intent.

- [ ] **Step 5: Commit**

```bash
git add GraphMemory/storage.py GraphMemory/tests/test_boost_damping.py
git commit -m "fix(memory): diminishing-returns recall boost so no memory becomes a permanent hub"
```

---

## Final verification

- [ ] **Run the full suite**

Run: `python -m pytest -q`
Expected: all green except the known pre-existing live-model flake `LLMRunner/tests/test_llm_live.py::test_extractor_populates_graph` (unrelated to this phase).

- [ ] **Confirm the definition of done** (spec §9): gate excludes sub-`SEM_FLOOR` candidates and returns `[]` when none qualify, weights tuned (T1); `encode` stores a supplied gist and `_reflect` distills it fail-soft, recall framed as context (T2); `_HIGH_AROUSAL` synced (T3); boost diminishes without saturating (T4).

## Self-review notes (author)

- **Spec coverage:** §5 gate + fusion → T1; §5 gist encode + reflect + recall framing → T2; §5 salience arousal sync → T3; §5 boost damping → T4. §8 tests → each task's tests; the opt-in integration case is covered by the memory-engine integration file check (T1 Step 6) and manual use.
- **Placeholder scan:** every code and test block is concrete; no TBD/TODO.
- **Type/name consistency:** `SEM_FLOOR`/`W_ACT`/`W_REC` defined in T1 and asserted by its test; `gist=` parameter name identical in `episodic.encode` (T2 Step 3) and `_reflect`'s call (T2 Step 7); `_gist` defined and used in T2; `touch_observations` signature unchanged in T4. Breaking existing tests are named and fixed in T1 (Step 5) and T3 (Step 1).

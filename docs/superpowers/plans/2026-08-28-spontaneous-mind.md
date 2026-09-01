# Spontaneous Mind Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Give Alpha a default-mode mind that wanders and dreams (recombining distant memories into novel thoughts during idle sleep, forging new edges, occasionally sharing a musing), active emotion regulation (dampening extremes toward baseline), and activation of Phase 4's recorded procedural habits (read + surface the habit confidence). This is the final phase.

**Architecture:** Two new Cognition units — `wandering.py` (Wanderer: recombine two unlinked graph concepts into a dream via the LLM; forge a new edge) and `regulation.py` (EmotionRegulator: nudge extreme valence/arousal toward baseline, pure). Brain wiring in `Alpha.py`: dream in the idle `consolidation_loop`, regulate after each conversational turn, and read+narrate the procedural habit bias in the act branch. All additive and fail-soft; absent → Phase 4.

**Tech Stack:** Python 3.11 stdlib + existing packages (`GraphMemory`, `Affect`, `Cognition`, `LLMRunner`), PySide6 (GUI unchanged), pytest.

## Global Constraints

- Fully offline; **no new third-party dependencies** (stdlib + existing packages only).
- Platform Windows; run Python via `.venv/Scripts/python.exe` (pytest, py_compile).
- Unit tests must pass with **no model, no GUI, no audio device** (fakes + temp DBs). Heavy end-to-end checks go behind `@pytest.mark.integration` (deselected by the existing `pytest.ini`).
- Every stage fails soft — a raising wander/integrate/regulate/bias call is logged and skipped; a turn or the consolidation loop always completes.
- **No Phase 4 regression:** with the new units absent (None / not built), `Brain.think` and `consolidation_loop` behave exactly as Phase 4.
- **Habits bias only:** procedural activation must NOT change which action runs or bypass the Phase 3 intent gate / inhibition — it only reads and surfaces the habit strength.
- `Alpha.py` and `test.py` kept **byte-identical**: after any edit to `Alpha.py`, run `cp Alpha.py test.py`; verify `cmp Alpha.py test.py`.
- Existing API facts: `GraphMemory.storage.all_entities() -> list[Node]` (`.id/.name`); `storage.all_edges() -> list[Edge]` (`.src/.dst`); `GraphMemory.relate(src_name, relation, dst_name, weight_delta=1.0)`; `GraphMemory.remember(text, mentions=None) -> int`; `AffectiveState` has mutable `valence`, `arousal`, `mood`, `arousal_baseline` floats and `emotion() -> str`; `GlobalWorkspace.self_initiate(seed) -> str`; `DriveSystem.impulse(now=None)`; `ProceduralMemory.bias(situation, action) -> float`; the injected `llm` exposes `ask(prompt, system=None, **kw) -> str`.
- Run a single test: `.venv/Scripts/python.exe -m pytest <path>::<name> -v`.

---

### Task 1: Wanderer — mind-wandering / dreaming

**Files:**
- Create: `Cognition/wandering.py`
- Test: `Cognition/tests/test_wandering.py`

**Interfaces:**
- Consumes: a `GraphMemory` with `storage.all_entities()`, `storage.all_edges()`, `relate`, `remember`; an injected `llm` with `ask`; an injectable `rng` (`random.Random`) for deterministic pair selection.
- Produces: `Dream(text: str, a: str, b: str)` dataclass; `Wanderer(memory, rng=None)` with `wander(llm) -> Dream | None` and `integrate(dream, memory=None) -> None`.

- [ ] **Step 1: Write the failing test**

Create `Cognition/tests/test_wandering.py`:

```python
from GraphMemory import GraphMemory
from Cognition.wandering import Wanderer, Dream
import random


class _Node:
    def __init__(self, id, name): self.id = id; self.name = name


class _Edge:
    def __init__(self, src, dst): self.src = src; self.dst = dst


class FakeStorage:
    def __init__(self, nodes, edges):
        self._nodes = nodes; self._edges = edges
    def all_entities(self): return self._nodes
    def all_edges(self): return self._edges


class FakeMem:
    def __init__(self, nodes, edges): self.storage = FakeStorage(nodes, edges)


class FakeLLM:
    def __init__(self, reply="I wonder if the ocean and memory both keep what sinks."):
        self.reply = reply; self.calls = []
    def ask(self, prompt, system=None, **kw):
        self.calls.append(prompt); return self.reply


class BoomLLM:
    def ask(self, *a, **k): raise RuntimeError("down")


def test_wander_connects_two_unlinked_concepts():
    # three concepts, only 1<->2 linked; the wanderer must pick an UNLINKED pair
    nodes = [_Node(1, "ocean"), _Node(2, "memory"), _Node(3, "music")]
    edges = [_Edge(1, 2)]
    w = Wanderer(FakeMem(nodes, edges), rng=random.Random(0))
    dream = w.wander(FakeLLM())
    assert isinstance(dream, Dream) and dream.text
    assert {dream.a, dream.b} != {"ocean", "memory"}   # must not be the already-linked pair
    assert dream.a in {"ocean", "memory", "music"} and dream.b in {"ocean", "memory", "music"}
    assert dream.a != dream.b


def test_wander_needs_two_concepts():
    assert Wanderer(FakeMem([_Node(1, "solo")], []), rng=random.Random(0)).wander(FakeLLM()) is None
    assert Wanderer(FakeMem([], []), rng=random.Random(0)).wander(FakeLLM()) is None


def test_wander_fails_soft_on_llm_error():
    nodes = [_Node(1, "a"), _Node(2, "b")]
    assert Wanderer(FakeMem(nodes, []), rng=random.Random(0)).wander(BoomLLM()) is None


def test_integrate_forges_edge_and_stores_dream(tmp_path):
    mem = GraphMemory(str(tmp_path / "m.sqlite"))
    mem.remember("the ocean is vast", mentions=["ocean"])
    mem.remember("memory fades", mentions=["memory"])
    w = Wanderer(mem, rng=random.Random(0))
    w.integrate(Dream(text="ocean and memory both keep what sinks", a="ocean", b="memory"))
    # a new associative edge now exists between the two concepts
    assert mem.edge_strength("ocean", "memory", "wondered") > 0.0
    # and the dream text is stored as an observation
    assert any("keep what sinks" in o.content for o in mem.storage.observations_with_meta())
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/Scripts/python.exe -m pytest Cognition/tests/test_wandering.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'Cognition.wandering'`.

- [ ] **Step 3: Write the implementation**

Create `Cognition/wandering.py`:

```python
"""Wanderer — Alpha's default-mode mind: it wanders and dreams.

When idle, instead of only replaying known memories (Phase 4), Alpha recombines two
DISTANT concepts — two entities the graph has never directly linked — and lets the
model find a novel connection. The resulting dream forges a new weak associative edge
(so the creative link persists and can be recalled) and is stored as a memory. This
is where genuinely new thought, not just recall, comes from. Fails soft.
"""

from __future__ import annotations

import logging
import random
from dataclasses import dataclass

log = logging.getLogger("alpha.cognition")

_SYS = (
    "You are a mind quietly wandering. Given two unrelated ideas, have ONE short, "
    "genuine first-person thought that connects them in a fresh or surprising way. "
    "One or two sentences, no preamble."
)


@dataclass
class Dream:
    text: str
    a: str
    b: str


class Wanderer:
    def __init__(self, memory, rng=None):
        self.memory = memory
        self.rng = rng or random.Random()

    def _pick_unlinked_pair(self):
        """Two concept names the graph has NOT directly linked, or None."""
        try:
            nodes = list(self.memory.storage.all_entities())
            if len(nodes) < 2:
                return None
            linked = set()
            for e in self.memory.storage.all_edges():
                linked.add((e.src, e.dst))
                linked.add((e.dst, e.src))
            # a few attempts to find an unlinked, distinct pair
            for _ in range(12):
                a, b = self.rng.sample(nodes, 2)
                if (a.id, b.id) not in linked:
                    return (a.name, b.name)
        except Exception as e:
            log.error("pick_unlinked_pair failed: %s", e)
        return None

    def wander(self, llm) -> "Dream | None":
        if llm is None:
            return None
        pair = self._pick_unlinked_pair()
        if pair is None:
            return None
        a, b = pair
        try:
            text = llm.ask(f"Idea one: {a}\nIdea two: {b}", system=_SYS,
                           max_tokens=80, temperature=0.9)
            text = (text or "").strip()
            if not text:
                return None
            return Dream(text=text, a=a, b=b)
        except Exception as e:
            log.error("wander failed: %s", e)
            return None

    def integrate(self, dream: "Dream", memory=None) -> None:
        """Persist the dream: a new weak associative edge between its two concepts, and
        the dream text as a memory. Fail-soft."""
        mem = memory or self.memory
        try:
            mem.relate(dream.a, "wondered", dream.b, weight_delta=0.5)
            mem.remember(dream.text, mentions=[dream.a, dream.b])
        except Exception as e:
            log.error("dream integrate failed: %s", e)
```

- [ ] **Step 4: Run test to verify it passes**

Run: `.venv/Scripts/python.exe -m pytest Cognition/tests/test_wandering.py -v`
Expected: PASS (4 tests).

- [ ] **Step 5: Commit**

```bash
git add Cognition/wandering.py Cognition/tests/test_wandering.py
git commit -m "feat: Wanderer mind-wandering and dreaming"
```

---

### Task 2: EmotionRegulator — dampen emotional extremes

**Files:**
- Create: `Cognition/regulation.py`
- Modify: `Cognition/__init__.py`
- Test: `Cognition/tests/test_regulation.py`

**Interfaces:**
- Consumes: an `AffectiveState`-like object with mutable `valence`, `arousal`, `mood`, `arousal_baseline` floats.
- Produces: `EmotionRegulator()` with `regulate(affect) -> str | None` (returns a strategy label when it acted, else `None`). New Phase 5 units (`Wanderer`, `Dream`, `EmotionRegulator`) exported from `Cognition/__init__.py`.

- [ ] **Step 1: Write the failing test**

Create `Cognition/tests/test_regulation.py`:

```python
from Cognition.regulation import EmotionRegulator


class FakeAffect:
    def __init__(self, valence=0.0, arousal=0.1, mood=0.0, arousal_baseline=0.1):
        self.valence = valence; self.arousal = arousal
        self.mood = mood; self.arousal_baseline = arousal_baseline


def test_extreme_negative_is_reappraised_upward():
    a = FakeAffect(valence=-0.9, mood=0.0)
    strat = EmotionRegulator().regulate(a)
    assert strat is not None and "reapprais" in strat
    assert a.valence > -0.9  # pulled toward baseline/mood


def test_high_arousal_is_soothed_down():
    a = FakeAffect(arousal=0.95, arousal_baseline=0.1)
    strat = EmotionRegulator().regulate(a)
    assert strat is not None and "sooth" in strat
    assert a.arousal < 0.95


def test_ordinary_feeling_is_left_alone():
    a = FakeAffect(valence=0.2, arousal=0.4)
    v, ar = a.valence, a.arousal
    assert EmotionRegulator().regulate(a) is None
    assert a.valence == v and a.arousal == ar  # untouched


def test_none_affect_is_safe():
    assert EmotionRegulator().regulate(None) is None
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/Scripts/python.exe -m pytest Cognition/tests/test_regulation.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'Cognition.regulation'`.

- [ ] **Step 3: Write the implementation**

Create `Cognition/regulation.py`:

```python
"""EmotionRegulator — Alpha composing itself.

Affect already reacts to events and passively relaxes toward baseline. This is the
ACTIVE layer: when a feeling is extreme — strongly negative, or highly aroused — Alpha
applies a regulation strategy (reappraisal nudges valence up toward its settled mood;
self-soothing brings arousal down toward baseline) beyond the passive decay. Ordinary
feelings are left to run and show; only genuine extremes are touched. Pure and
deterministic; fails soft.
"""

from __future__ import annotations

import logging

log = logging.getLogger("alpha.cognition")

VALENCE_FLOOR = -0.5    # below this, reappraise
AROUSAL_CEIL = 0.8      # above this, self-soothe
REAPPRAISE_GAIN = 0.4   # fraction of the gap toward mood
SOOTHE_GAIN = 0.4       # fraction of the gap toward arousal_baseline


class EmotionRegulator:
    def regulate(self, affect) -> "str | None":
        if affect is None:
            return None
        try:
            strategies = []
            valence = getattr(affect, "valence", 0.0)
            arousal = getattr(affect, "arousal", 0.0)
            if valence < VALENCE_FLOOR:
                target = getattr(affect, "mood", 0.0)
                affect.valence = valence + REAPPRAISE_GAIN * (target - valence)
                strategies.append("reappraised")
            if arousal > AROUSAL_CEIL:
                target = getattr(affect, "arousal_baseline", 0.1)
                affect.arousal = arousal + SOOTHE_GAIN * (target - arousal)
                strategies.append("self-soothed")
            return " + ".join(strategies) if strategies else None
        except Exception as e:
            log.error("emotion regulation failed: %s", e)
            return None
```

- [ ] **Step 4: Export the new units**

In `Cognition/__init__.py`, add:

```python
from .wandering import Wanderer, Dream
from .regulation import EmotionRegulator
```
and extend `__all__` with `"Wanderer", "Dream", "EmotionRegulator"`.

- [ ] **Step 5: Run tests + full Cognition suite (no regression)**

Run: `.venv/Scripts/python.exe -m pytest Cognition -v`
Expected: all PASS (4 new regulation tests + everything from Phases 1-4).

- [ ] **Step 6: Commit**

```bash
git add Cognition/regulation.py Cognition/__init__.py Cognition/tests/test_regulation.py
git commit -m "feat: EmotionRegulator dampens emotional extremes"
```

---

### Task 3: Wire the spontaneous mind into Brain

**Files:**
- Modify: `Alpha.py`
- Modify: `test.py` (kept identical via `cp`)
- Test: `Cognition/tests/test_spontaneous_wiring.py`

**Interfaces:**
- Consumes: `Wanderer`, `EmotionRegulator` (Tasks 1-2); the Phase 4 `ProceduralMemory` (`Brain.procedural`); the Phase 3 `GlobalWorkspace.self_initiate`, `DriveSystem`; `Brain.consolidation_loop`, `Brain.think`, `_init_workspace`, module-level `LazyLLM`, `_ui`.
- Produces: `Brain.wanderer`, `Brain.regulator`; a dream step in `consolidation_loop`; emotion regulation after each conversational turn; a procedural-habit confidence narration in the act branch.

- [ ] **Step 1: Write the failing wiring test**

Create `Cognition/tests/test_spontaneous_wiring.py`:

```python
"""Verifies the Phase 5 pieces compose the way Brain wires them, without booting the
GUI/audio: a wanderer dreams over a graph and integrates it, and a regulator dampens an
extreme feeling on a real AffectiveState."""

import random
from GraphMemory import GraphMemory
from Cognition import Wanderer, EmotionRegulator
from Affect.affect import AffectiveState


class FakeLLM:
    def ask(self, prompt, system=None, **kw):
        return "I wonder if these two things rhyme somehow."


def test_dream_integrates_into_graph(tmp_path):
    mem = GraphMemory(str(tmp_path / "m.sqlite"))
    mem.remember("the tide comes in", mentions=["tide"])
    mem.remember("a song i heard", mentions=["song"])
    w = Wanderer(mem, rng=random.Random(1))
    dream = w.wander(FakeLLM())
    assert dream is not None
    w.integrate(dream)
    assert mem.edge_strength(dream.a, dream.b, "wondered") > 0.0


def test_regulator_calms_extreme_but_not_ordinary():
    reg = EmotionRegulator()
    hot = AffectiveState(valence=-0.9, arousal=0.95)
    assert reg.regulate(hot) is not None
    assert hot.valence > -0.9 and hot.arousal < 0.95
    calm = AffectiveState(valence=0.1, arousal=0.3)
    assert reg.regulate(calm) is None
```

- [ ] **Step 2: Run it (passes on the units; Brain edits verified by import smoke in Step 6)**

Run: `.venv/Scripts/python.exe -m pytest Cognition/tests/test_spontaneous_wiring.py -v`
Expected: PASS (2 tests) — locks the composition contract Brain relies on.

- [ ] **Step 3: Build the Phase 5 faculties in `Brain.__init__`**

In `Alpha.py`, in `Brain.__init__`, find the Phase 4 faculty block (which ends by building the reconsolidator/procedural and then calls `_init_workspace`):

```python
        self.reconsolidator = Reconsolidator(self.mind.memory) if self.mind is not None else None
        self.procedural = ProceduralMemory(self.mind.memory) if self.mind is not None else None
        self._init_workspace()  # conversational cognitive core (Global Workspace)
```

Insert the Phase 5 faculties BEFORE `_init_workspace()`:

```python
        self.reconsolidator = Reconsolidator(self.mind.memory) if self.mind is not None else None
        self.procedural = ProceduralMemory(self.mind.memory) if self.mind is not None else None
        # Phase 5 — Spontaneous Mind: dreaming and emotion regulation.
        from Cognition import Wanderer, EmotionRegulator
        self.wanderer = Wanderer(self.mind.memory) if self.mind is not None else None
        self.regulator = EmotionRegulator()
        self._init_workspace()  # conversational cognitive core (Global Workspace)
```

- [ ] **Step 4: Regulate emotion after a conversational turn, and narrate the habit bias in the act branch**

In `Alpha.py` `Brain.think`, find the act branch's Phase 4 habit record:

```python
                    if self.procedural is not None and intent.action:
                        try:
                            self.procedural.record(intent.action, intent.action, success=True)
                        except Exception as e:
                            logging.error(f"Procedural record failed: {e}")
```

Immediately BEFORE `self.mind.think(text)` in that same act branch (find the line `self.mind.think(text)  # deterministic router runs the handler + learns`), add a fail-soft habit-confidence narration (read + surface only — it does NOT change the action):

```python
                    if self.procedural is not None and intent.action:
                        try:
                            b = self.procedural.bias(intent.action, intent.action)
                            if b > 0:
                                _ui("thought", f"habit: {int(100 * b)}% practiced")
                        except Exception as e:
                            logging.error(f"Procedural bias read failed: {e}")
                    self.mind.think(text)  # deterministic router runs the handler + learns
```

(Place the bias read just before the existing `self.mind.think(text)` call; keep the Phase 4 `record(...)` call after it exactly as-is.)

Then, in the conversation branch, find where the workspace reply is spoken:

```python
                    reply = self.workspace.process(text)
                    if reply:
                        self.say(reply)
                    return
```

Change it to regulate the feeling right after the turn (affect was updated inside `process`):

```python
                    reply = self.workspace.process(text)
                    if reply:
                        self.say(reply)
                    # Phase 5: compose ourselves — actively dampen an extreme feeling.
                    if self.regulator is not None and self.mind is not None and getattr(self.mind, "affect", None) is not None:
                        try:
                            strat = self.regulator.regulate(self.mind.affect)
                            if strat:
                                _ui("thought", f"(regulated: {strat})")
                                _ui("feeling", self.mind.affect.emotion())
                        except Exception as e:
                            logging.error(f"Emotion regulation failed: {e}")
                    return
```

- [ ] **Step 5: Dream in the idle consolidation loop**

In `Alpha.py` `consolidation_loop`, after the Phase 4 deep-memory block (inside the same outer `try`, after the `self.mind.memory.checkpoint()` that follows the prune), add a dreaming step:

```python
                    # Phase 5: default-mode wandering — dream a new connection between two
                    # distant memories, integrate it, and (occasionally, drive-gated) share it.
                    try:
                        if self.wanderer is not None:
                            dream = self.wanderer.wander(LazyLLM())
                            if dream is not None:
                                self.wanderer.integrate(dream)
                                # a slow baseline pull so mood self-stabilizes between sessions
                                if self.regulator is not None and getattr(self.mind, "affect", None) is not None:
                                    self.regulator.regulate(self.mind.affect)
                                # occasionally voice the musing, gated by the drive cooldown
                                if (self.drives is not None and self.workspace is not None
                                        and self.drives.impulse() is not None and not self.suspended):
                                    seed = (f"You just had a wandering thought: {dream.text} "
                                            "Share it briefly, in your own voice.")
                                    with self.mind_lock:
                                        line = self.workspace.self_initiate(seed)
                                    if line:
                                        self.say(line)
                                self.mind.memory.checkpoint()
                    except Exception as e:
                        logging.error(f"Wandering error: {e}")
```

- [ ] **Step 6: Compile, sync test.py, run tests + import smoke**

```bash
.venv/Scripts/python.exe -m py_compile Alpha.py
cp Alpha.py test.py
.venv/Scripts/python.exe -m py_compile test.py
cmp Alpha.py test.py && echo IDENTICAL
.venv/Scripts/python.exe -m pytest Cognition GraphMemory Identity -v
.venv/Scripts/python.exe -c "import llama_cpp; import Alpha; print('OK', hasattr(Alpha.Brain, '_spontaneity_loop'))"
```
Expected: both compile; IDENTICAL; all tests PASS; import prints `OK True`.

- [ ] **Step 7: Commit**

```bash
git add Alpha.py test.py Cognition/tests/test_spontaneous_wiring.py
git commit -m "feat: wire dreaming, emotion regulation, and habit bias into Brain"
```

---

### Task 4: Opt-in end-to-end test (real model)

**Files:**
- Create: `Cognition/tests/test_spontaneous_integration.py`

**Interfaces:**
- Consumes: `Wanderer`, `GraphMemory`, `LocalLLM`.

- [ ] **Step 1: Write the opt-in integration test**

Create `Cognition/tests/test_spontaneous_integration.py`:

```python
"""Heavy, opt-in: a real-model dream connecting two distant concepts.
Run with: .venv/Scripts/python.exe -m pytest -m integration Cognition/tests/test_spontaneous_integration.py -v
Deselected by default via pytest.ini."""

import random
import pytest

pytestmark = pytest.mark.integration


def test_real_dream(tmp_path):
    import llama_cpp  # noqa: F401
    from GraphMemory import GraphMemory
    from Cognition.wandering import Wanderer
    from LLMRunner import LocalLLM

    mem = GraphMemory(str(tmp_path / "m.sqlite"))
    mem.remember("the ocean is deep and old", mentions=["ocean"])
    mem.remember("a violin in an empty room", mentions=["violin"])
    w = Wanderer(mem, rng=random.Random(0))
    dream = w.wander(LocalLLM())
    assert dream is not None and dream.text.strip()
    w.integrate(dream)
    assert mem.edge_strength(dream.a, dream.b, "wondered") > 0.0
```

- [ ] **Step 2: Confirm it is deselected by default**

Run: `.venv/Scripts/python.exe -m pytest Cognition/tests/test_spontaneous_integration.py -v`
Expected: `1 deselected` — the model is NOT loaded.

- [ ] **Step 3: Commit**

```bash
git add Cognition/tests/test_spontaneous_integration.py
git commit -m "test: opt-in end-to-end dream"
```

---

## Notes for the implementer

- `pytest.ini` already exists — do NOT create a second.
- Keep `import llama_cpp` before torch-bearing imports in integration tests.
- Do not modify the Phase 1-4 fallback paths; the habit read is read-ONLY (surfaces confidence, never changes the action or touches inhibition).
- Preserve em-dashes / special characters in surrounding lines when editing `Alpha.py` — verify the final diff has no stray character changes.
- After each task, run the named tests before committing; keep the branch green.
```

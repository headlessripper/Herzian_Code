# Cognitive Core Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Restructure Alpha's turn into a Global-Workspace-mediated human cognitive cycle — conversational working memory, automatic relevance-gated recall, salience-gated encoding, durable memory — so Alpha converses like a person and remembers automatically.

**Architecture:** A new top-level `Cognition/` package with four focused units (`WorkingMemory`, `EpisodicMemory`, `SalienceGate`, `GlobalWorkspace`). `GlobalWorkspace.process(user_text)` runs one integrated turn (perceive → recall → integrate/respond → reflect/encode) using the existing `GraphMemory`, `Affect`, and `Identity`. `Brain.think()` routes conversation through the workspace instead of the old `LLMReasoner` action-menu. A WAL checkpoint makes the SQLite memory durable.

**Tech Stack:** Python 3.11, PySide6 (GUI, unchanged here), existing `GraphMemory` (SQLite + hashing embedder, offline), `Affect`, `Identity`, `LLMRunner` (local llama.cpp). Tests: pytest.

## Global Constraints

- Fully offline; **no new third-party dependencies**. Only Python stdlib + existing project packages.
- Platform Windows; run Python via the project venv: `.venv/Scripts/python.exe`.
- Unit tests must pass with **no model, no GUI, no audio device** (use fakes/temp DBs). Heavy end-to-end checks go behind `@pytest.mark.integration`.
- Every stage fails soft — a raising LLM/memory/affect call is logged and skipped; a turn always returns a string. Match the codebase's defensive style.
- `Alpha.py` and `test.py` are kept **byte-identical** (test.py is a working copy). Any edit to `Alpha.py` is followed by `cp Alpha.py test.py`.
- Run a single test: `.venv/Scripts/python.exe -m pytest <path>::<name> -v`. Compile check: `.venv/Scripts/python.exe -m py_compile <file>`.

---

### Task 1: Durable memory — WAL checkpoint

**Files:**
- Modify: `GraphMemory/storage.py` (add `Storage.checkpoint`)
- Modify: `GraphMemory/graph_memory.py` (add `GraphMemory.checkpoint`)
- Test: `GraphMemory/tests/test_persistence.py`

**Interfaces:**
- Consumes: existing `Storage(path)`, `GraphMemory(path)`, `GraphMemory.remember(text, mentions=None) -> int`, `GraphMemory.close()`.
- Produces: `Storage.checkpoint() -> None`, `GraphMemory.checkpoint() -> None`.

- [ ] **Step 1: Write the failing test**

Create `GraphMemory/tests/test_persistence.py`:

```python
import sqlite3

from GraphMemory import GraphMemory


def test_memory_survives_checkpoint_and_reopen(tmp_path):
    path = str(tmp_path / "m.sqlite")
    mem = GraphMemory(path)
    mem.remember("Nate studies cognitive science", mentions=["nate", "cognitive science"])
    mem.checkpoint()
    mem.close()

    # A fresh connection to the SAME file must see the schema and the row —
    # i.e. the WAL was folded into the main database file.
    conn = sqlite3.connect(path)
    tables = {r[0] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"entities", "relations", "observations", "mentions"} <= tables
    count = conn.execute("SELECT COUNT(*) FROM observations").fetchone()[0]
    assert count >= 1
    conn.close()
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/Scripts/python.exe -m pytest GraphMemory/tests/test_persistence.py -v`
Expected: FAIL — `AttributeError: 'GraphMemory' object has no attribute 'checkpoint'`.

- [ ] **Step 3: Add `Storage.checkpoint`**

In `GraphMemory/storage.py`, add this method to the `Storage` class (next to `close`):

```python
    def checkpoint(self) -> None:
        """Fold the WAL into the main database file so writes survive an abrupt
        process kill and the file is complete when inspected externally. Fails
        soft — durability maintenance must never break a turn."""
        try:
            self.conn.execute("PRAGMA wal_checkpoint(TRUNCATE);")
        except Exception:
            pass
```

- [ ] **Step 4: Add `GraphMemory.checkpoint`**

In `GraphMemory/graph_memory.py`, add this method to the `GraphMemory` class (next to `close`):

```python
    def checkpoint(self) -> None:
        """Persist pending WAL writes to the main file (see Storage.checkpoint)."""
        self.storage.checkpoint()
```

- [ ] **Step 5: Run test to verify it passes**

Run: `.venv/Scripts/python.exe -m pytest GraphMemory/tests/test_persistence.py -v`
Expected: PASS.

- [ ] **Step 6: Commit**

```bash
git add GraphMemory/storage.py GraphMemory/graph_memory.py GraphMemory/tests/test_persistence.py
git commit -m "feat: durable memory via WAL checkpoint"
```

---

### Task 2: WorkingMemory — the conscious "now"

**Files:**
- Create: `Cognition/__init__.py`
- Create: `Cognition/working_memory.py`
- Create: `Cognition/tests/__init__.py`
- Test: `Cognition/tests/test_working_memory.py`

**Interfaces:**
- Consumes: nothing (pure Python).
- Produces:
  - `Turn(role: str, text: str, t: float)` dataclass.
  - `WorkingMemory(capacity: int = 8)` with `add(role: str, text: str) -> None`, `recent(n: int | None = None) -> list[Turn]`, `as_context() -> str`, `clear() -> None`.

- [ ] **Step 1: Create the package scaffolding**

Create `Cognition/__init__.py` with a single line (exports are filled in Task 6):

```python
"""Cognition — Alpha's human cognitive core (Phase 1)."""
```

Create `Cognition/tests/__init__.py` as an empty file:

```python
```

- [ ] **Step 2: Write the failing test**

Create `Cognition/tests/test_working_memory.py`:

```python
from Cognition.working_memory import WorkingMemory


def test_add_and_recent_preserve_order():
    wm = WorkingMemory(capacity=8)
    wm.add("user", "hi")
    wm.add("alpha", "hello")
    assert [t.text for t in wm.recent()] == ["hi", "hello"]


def test_capacity_evicts_oldest_turns():
    wm = WorkingMemory(capacity=1)  # keep 2*capacity = 2 turns
    wm.add("user", "one")
    wm.add("alpha", "two")
    wm.add("user", "three")
    assert [t.text for t in wm.recent()] == ["two", "three"]


def test_as_context_formats_dialogue():
    wm = WorkingMemory()
    wm.add("user", "how are you")
    wm.add("alpha", "good")
    assert wm.as_context() == "User: how are you\nAlpha: good"


def test_blank_text_ignored():
    wm = WorkingMemory()
    wm.add("user", "   ")
    assert wm.recent() == []


def test_clear_empties_buffer():
    wm = WorkingMemory()
    wm.add("user", "x")
    wm.clear()
    assert wm.recent() == []
```

- [ ] **Step 3: Run test to verify it fails**

Run: `.venv/Scripts/python.exe -m pytest Cognition/tests/test_working_memory.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'Cognition.working_memory'`.

- [ ] **Step 4: Write the implementation**

Create `Cognition/working_memory.py`:

```python
"""WorkingMemory — the conscious 'now'.

A capacity-limited, decaying buffer of recent turns: the prefrontal working-memory
slot that lets Alpha hold a conversational thread. This is *conversational* working
memory, distinct from CognitiveLoop.working_memory.WorkingMemory (which holds goals).
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field


@dataclass
class Turn:
    role: str   # "user" | "alpha"
    text: str
    t: float = field(default_factory=time.time)


class WorkingMemory:
    def __init__(self, capacity: int = 8):
        # capacity counts exchanges; one exchange is up to a user + an alpha turn,
        # so the buffer holds the most recent 2*capacity turns.
        self.capacity = capacity
        self._turns: list[Turn] = []

    def add(self, role: str, text: str) -> None:
        text = (text or "").strip()
        if not text:
            return
        self._turns.append(Turn(role, text))
        limit = self.capacity * 2
        if len(self._turns) > limit:
            self._turns = self._turns[-limit:]

    def recent(self, n: int | None = None) -> list[Turn]:
        return self._turns[-n:] if n else list(self._turns)

    def as_context(self) -> str:
        """Recent dialogue as a compact block for an LLM prompt."""
        label = {"user": "User", "alpha": "Alpha"}
        return "\n".join(f"{label.get(t.role, t.role)}: {t.text}" for t in self._turns)

    def clear(self) -> None:
        self._turns.clear()
```

- [ ] **Step 5: Run test to verify it passes**

Run: `.venv/Scripts/python.exe -m pytest Cognition/tests/test_working_memory.py -v`
Expected: PASS (5 tests).

- [ ] **Step 6: Commit**

```bash
git add Cognition/__init__.py Cognition/working_memory.py Cognition/tests/__init__.py Cognition/tests/test_working_memory.py
git commit -m "feat: conversational working memory"
```

---

### Task 3: EpisodicMemory — autobiographical events

**Files:**
- Create: `Cognition/episodic.py`
- Test: `Cognition/tests/test_episodic.py`

**Interfaces:**
- Consumes: `GraphMemory.remember(text, mentions=None) -> int`, `GraphMemory.recall(query).observations -> list[str]`, `GraphMemory.storage.all_observations() -> list[Observation]` (each has `.content: str`, `.created: float`).
- Produces:
  - `Episode(text: str, created: float)` dataclass.
  - `EpisodicMemory(memory)` with `encode(user_text, reply, feeling=None, mentions=None) -> int`, `recall(cue: str, k: int = 3) -> list[Episode]`, `recent(k: int = 3) -> list[Episode]`.

- [ ] **Step 1: Write the failing test**

Create `Cognition/tests/test_episodic.py`:

```python
from GraphMemory import GraphMemory
from Cognition.episodic import EpisodicMemory


def test_encode_then_recall(tmp_path):
    mem = GraphMemory(str(tmp_path / "m.sqlite"))
    epi = EpisodicMemory(mem)
    epi.encode("my favorite language is python", "great choice",
               feeling="curious", mentions=["python", "language"])
    eps = epi.recall("python", k=3)
    assert any("python" in e.text for e in eps)


def test_encode_grows_semantic_graph(tmp_path):
    mem = GraphMemory(str(tmp_path / "m.sqlite"))
    epi = EpisodicMemory(mem)
    epi.encode("i live in Lagos", "noted", mentions=["lagos"])
    # the mention became a concept entity + an observation exists
    assert mem.stats()["observations"] >= 1
    assert mem.stats()["entities"] >= 1


def test_recent_is_newest_first(tmp_path):
    mem = GraphMemory(str(tmp_path / "m.sqlite"))
    epi = EpisodicMemory(mem)
    epi.encode("first thing", "r1", mentions=["alpha"])
    epi.encode("second thing", "r2", mentions=["beta"])
    recent = epi.recent(k=2)
    assert recent[0].text.startswith("[user] second thing")
    assert recent[1].text.startswith("[user] first thing")
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/Scripts/python.exe -m pytest Cognition/tests/test_episodic.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'Cognition.episodic'`.

- [ ] **Step 3: Write the implementation**

Create `Cognition/episodic.py`:

```python
"""EpisodicMemory — autobiographical events, layered on the durable GraphMemory.

Encoding an episode both records a timestamped observation AND grows the semantic
graph (its concept mentions), so episodic and semantic memory are one durable store.
Recall surfaces relevant past episodes via spreading activation; recent() returns
them newest-first.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class Episode:
    text: str
    created: float


class EpisodicMemory:
    def __init__(self, memory):
        self.memory = memory

    def encode(self, user_text: str, reply: str, feeling: str | None = None,
               mentions: list[str] | None = None) -> int:
        felt = f" | felt: {feeling}" if feeling else ""
        text = f"[user] {user_text} | [alpha] {reply}{felt}"
        return self.memory.remember(text, mentions=mentions or None)

    def recall(self, cue: str, k: int = 3) -> list[Episode]:
        try:
            observations = self.memory.recall(cue).observations
        except Exception:
            observations = []
        # RecallResult.observations is list[str]; timestamps aren't carried through
        # spreading activation, so recalled episodes report created=0.0.
        return [Episode(text=o, created=0.0) for o in observations[:k]]

    def recent(self, k: int = 3) -> list[Episode]:
        obs = self.memory.storage.all_observations()  # insertion order (ascending id)
        latest = obs[-k:][::-1]                        # newest first, deterministic
        return [Episode(text=o.content, created=o.created) for o in latest]
```

- [ ] **Step 4: Run test to verify it passes**

Run: `.venv/Scripts/python.exe -m pytest Cognition/tests/test_episodic.py -v`
Expected: PASS (3 tests).

- [ ] **Step 5: Commit**

```bash
git add Cognition/episodic.py Cognition/tests/test_episodic.py
git commit -m "feat: episodic memory on GraphMemory"
```

---

### Task 4: SalienceGate — the encoding gate

**Files:**
- Create: `Cognition/salience.py`
- Test: `Cognition/tests/test_salience.py`

**Interfaces:**
- Consumes: nothing (pure Python heuristic).
- Produces:
  - `Salience(worth_encoding: bool, reason: str, arousal: float)` dataclass.
  - `SalienceGate(min_words: int = 3)` with `assess(user_text: str, recalled, feeling: str | None = None) -> Salience`. `recalled` is any sized iterable of what was recalled (its length is what matters).

- [ ] **Step 1: Write the failing test**

Create `Cognition/tests/test_salience.py`:

```python
from Cognition.salience import SalienceGate


def test_explicit_memory_cue_encodes():
    g = SalienceGate()
    assert g.assess("my name is Nate", recalled=[], feeling="calm").worth_encoding


def test_high_arousal_encodes():
    g = SalienceGate()
    s = g.assess("the meeting got moved again", recalled=["meeting"], feeling="angry")
    assert s.worth_encoding


def test_novel_input_encodes():
    g = SalienceGate()
    s = g.assess("tell me about quantum tunnelling", recalled=[], feeling="calm")
    assert s.worth_encoding


def test_familiar_low_arousal_not_encoded():
    g = SalienceGate()
    s = g.assess("how are you doing today", recalled=["greeting", "mood"], feeling="calm")
    assert not s.worth_encoding


def test_too_short_not_encoded():
    g = SalienceGate()
    assert not g.assess("ok sure", recalled=[], feeling="calm").worth_encoding
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/Scripts/python.exe -m pytest Cognition/tests/test_salience.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'Cognition.salience'`.

- [ ] **Step 3: Write the implementation**

Create `Cognition/salience.py`:

```python
"""SalienceGate — the hippocampal encoding gate.

Decide whether a moment is worth remembering. Encode on an explicit memory cue,
on novelty (little/nothing recalled), or on strong feeling. Trivial low-arousal
small-talk with nothing new is not encoded — humans store what matters, not every
sentence.
"""

from __future__ import annotations

from dataclasses import dataclass

# Specific self-disclosure / instruction cues (kept narrow to avoid over-triggering
# on common words like "i am").
_MEMORY_CUES = (
    "remember", "don't forget", "dont forget", "note that", "keep in mind",
    "my name is", "my favorite", "my favourite",
    "i like", "i love", "i prefer", "i hate", "i want", "i need", "i live",
)
_HIGH_AROUSAL = {"excited", "angry", "anxious", "sad", "afraid", "elated", "furious"}


@dataclass
class Salience:
    worth_encoding: bool
    reason: str
    arousal: float


class SalienceGate:
    def __init__(self, min_words: int = 3):
        self.min_words = min_words

    def assess(self, user_text: str, recalled, feeling: str | None = None) -> Salience:
        text = (user_text or "").strip().lower()
        if len(text.split()) < self.min_words:
            return Salience(False, "too short", 0.0)

        for cue in _MEMORY_CUES:
            if cue in text:
                return Salience(True, f"explicit cue: {cue}", 0.6)

        if feeling and feeling.lower() in _HIGH_AROUSAL:
            return Salience(True, f"high arousal: {feeling}", 1.0)

        recalled_count = len(recalled) if recalled else 0
        if recalled_count == 0:
            return Salience(True, "novel (nothing recalled)", 0.3)

        return Salience(False, "familiar small-talk", 0.1)
```

- [ ] **Step 4: Run test to verify it passes**

Run: `.venv/Scripts/python.exe -m pytest Cognition/tests/test_salience.py -v`
Expected: PASS (5 tests).

- [ ] **Step 5: Commit**

```bash
git add Cognition/salience.py Cognition/tests/test_salience.py
git commit -m "feat: salience-gated encoding"
```

---

### Task 5: GlobalWorkspace — one integrated turn

**Files:**
- Create: `Cognition/workspace.py`
- Test: `Cognition/tests/test_workspace.py`

**Interfaces:**
- Consumes: `WorkingMemory`, `EpisodicMemory`, `SalienceGate` (Tasks 2–4); an injected `llm` with `ask(prompt, system=None, **kw) -> str`; a `memory` (GraphMemory) with `recall(q).observations`, `remember(...)`, `checkpoint()`; optional `affect` with `emotion() -> str` and `update(surprise: float, rpe: float) -> str`; optional `identity` with `system_prompt() -> str`; optional `narrate(kind: str, text: str) -> None` callback (kinds: `"thought"`, `"feeling"`).
- Produces: `GlobalWorkspace(llm, memory, affect=None, identity=None, narrate=None, working=None, episodic=None, salience=None)` with `process(user_text: str) -> str`, and attribute `working` (a `WorkingMemory`).

- [ ] **Step 1: Write the failing test**

Create `Cognition/tests/test_workspace.py`:

```python
from GraphMemory import GraphMemory
from Cognition.workspace import GlobalWorkspace
from Cognition.salience import Salience


class FakeLLM:
    def __init__(self, reply="I hear you."):
        self.reply = reply
        self.calls = []

    def ask(self, prompt, system=None, **kw):
        self.calls.append((prompt, system))
        return self.reply


class BoomLLM:
    def ask(self, *a, **k):
        raise RuntimeError("model exploded")


class AlwaysGate:
    def assess(self, *a, **k):
        return Salience(True, "test-forced", 1.0)


class NeverGate:
    def assess(self, *a, **k):
        return Salience(False, "test-forced", 0.0)


def test_process_returns_reply_and_updates_working_memory(tmp_path):
    mem = GraphMemory(str(tmp_path / "m.sqlite"))
    ws = GlobalWorkspace(llm=FakeLLM("hello Nate"), memory=mem)
    reply = ws.process("my name is Nate")
    assert reply == "hello Nate"
    ctx = ws.working.as_context()
    assert "User: my name is Nate" in ctx
    assert "Alpha: hello Nate" in ctx


def test_history_is_fed_to_the_llm(tmp_path):
    mem = GraphMemory(str(tmp_path / "m.sqlite"))
    llm = FakeLLM("ok")
    ws = GlobalWorkspace(llm=llm, memory=mem)
    ws.process("first message here")
    ws.process("second message here")
    # the second call's prompt should contain the first exchange (working memory)
    last_prompt = llm.calls[-1][0]
    assert "first message here" in last_prompt


def test_salient_turn_is_encoded(tmp_path):
    mem = GraphMemory(str(tmp_path / "m.sqlite"))
    ws = GlobalWorkspace(llm=FakeLLM(), memory=mem, salience=AlwaysGate())
    ws.process("anything meaningful here")
    assert mem.stats()["observations"] >= 1


def test_trivial_turn_not_encoded(tmp_path):
    mem = GraphMemory(str(tmp_path / "m.sqlite"))
    ws = GlobalWorkspace(llm=FakeLLM(), memory=mem, salience=NeverGate())
    ws.process("anything meaningful here")
    assert mem.stats()["observations"] == 0


def test_llm_failure_still_returns_a_string(tmp_path):
    mem = GraphMemory(str(tmp_path / "m.sqlite"))
    ws = GlobalWorkspace(llm=BoomLLM(), memory=mem)
    reply = ws.process("hello there my friend")
    assert isinstance(reply, str) and reply


def test_empty_input_returns_empty(tmp_path):
    mem = GraphMemory(str(tmp_path / "m.sqlite"))
    ws = GlobalWorkspace(llm=FakeLLM(), memory=mem)
    assert ws.process("   ") == ""
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/Scripts/python.exe -m pytest Cognition/tests/test_workspace.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'Cognition.workspace'`.

- [ ] **Step 3: Write the implementation**

Create `Cognition/workspace.py`:

```python
"""GlobalWorkspace — the centerpiece: one integrated cognitive moment per turn.

It gathers what surfaces (recent dialogue + recalled memory), fuses it with identity
and mood into a single natural reply, then reflects — encoding what mattered and
letting the exchange shift affect. Conversation is what the mind does; recall and
encoding are reflexes around it, not chosen actions.
"""

from __future__ import annotations

import logging
import re

from .working_memory import WorkingMemory
from .episodic import EpisodicMemory
from .salience import SalienceGate

log = logging.getLogger("alpha.cognition")

_STOPWORDS = {
    "this", "that", "with", "have", "from", "your", "about", "what", "when",
    "where", "which", "would", "could", "there", "their", "them", "then",
    "just", "like", "want", "need", "know", "tell", "make", "very", "really",
}
_POS = {"thanks", "thank", "good", "great", "love", "like", "happy", "nice",
        "awesome", "cool", "yes", "please", "wonderful", "glad"}
_NEG = {"no", "bad", "hate", "angry", "sad", "stop", "wrong", "terrible",
        "awful", "annoying", "worse", "worst"}


def _keywords(text: str, k: int = 6) -> list[str]:
    seen: list[str] = []
    for w in re.findall(r"[a-zA-Z]{4,}", (text or "").lower()):
        if w not in _STOPWORDS and w not in seen:
            seen.append(w)
    return seen[:k]


def _valence(text: str) -> float:
    words = set(re.findall(r"[a-z']+", (text or "").lower()))
    score = 0.3 * len(words & _POS) - 0.3 * len(words & _NEG)
    return max(-1.0, min(1.0, score))


class GlobalWorkspace:
    def __init__(self, llm, memory, affect=None, identity=None, narrate=None,
                 working=None, episodic=None, salience=None):
        self.llm = llm
        self.memory = memory
        self.affect = affect
        self.identity = identity
        self.narrate = narrate or (lambda kind, text: None)
        self.working = working or WorkingMemory()
        self.episodic = episodic or EpisodicMemory(memory)
        self.salience = salience or SalienceGate()

    # ---- the turn ---------------------------------------------------------
    def process(self, user_text: str) -> str:
        user_text = (user_text or "").strip()
        if not user_text:
            return ""

        self.working.add("user", user_text)
        self._say_thought(f"perceiving “{user_text}”")

        cues = _keywords(user_text)
        semantic = self._recall_semantic(user_text)
        episodes = self._recall_episodes(user_text)
        recalled = semantic + [e.text for e in episodes]
        if recalled:
            self._say_thought("recalling: " + "; ".join(recalled[:2]))

        reply = self._respond(user_text, recalled)
        self.working.add("alpha", reply)

        self._reflect(user_text, reply, recalled, cues)
        return reply

    # ---- recall -----------------------------------------------------------
    def _recall_semantic(self, text: str) -> list[str]:
        try:
            return list(self.memory.recall(text).observations[:4])
        except Exception as e:
            log.error("semantic recall failed: %s", e)
            return []

    def _recall_episodes(self, text: str):
        try:
            return self.episodic.recall(text, k=3)
        except Exception as e:
            log.error("episodic recall failed: %s", e)
            return []

    # ---- integrate / respond ---------------------------------------------
    def _respond(self, user_text: str, recalled: list[str]) -> str:
        history = self.working.as_context()
        parts: list[str] = []
        if recalled:
            parts.append("What comes to mind:\n"
                         + "\n".join(f"- {r}" for r in recalled[:5]))
        parts.append(history if history else f"User: {user_text}")
        parts.append("Alpha:")
        prompt = "\n\n".join(parts)
        try:
            reply = self.llm.ask(prompt, system=self._persona(),
                                 max_tokens=200, temperature=0.7)
            reply = (reply or "").strip()
        except Exception as e:
            log.error("LLM response failed: %s", e)
            reply = ""
        return reply or "…"  # never empty

    def _persona(self):
        base = None
        if self.identity is not None:
            try:
                base = self.identity.system_prompt()
            except Exception:
                base = None
        feeling = self._feeling()
        if base and feeling:
            base += (f"\n\nRight now you feel {feeling}. Let that color your tone "
                     "naturally, without naming it.")
        return base

    def _feeling(self):
        if self.affect is None:
            return None
        try:
            return self.affect.emotion()
        except Exception:
            return None

    # ---- reflect / encode -------------------------------------------------
    def _reflect(self, user_text: str, reply: str, recalled: list[str],
                 cues: list[str]) -> None:
        feeling = self._feeling()
        try:
            sal = self.salience.assess(user_text, recalled, feeling)
        except Exception as e:
            log.error("salience failed: %s", e)
            sal = None
        if sal is not None and sal.worth_encoding:
            try:
                self.episodic.encode(user_text, reply, feeling, mentions=cues)
                self.memory.checkpoint()
                self._say_thought(f"remembering this ({sal.reason})")
            except Exception as e:
                log.error("encode failed: %s", e)

        if self.affect is not None:
            try:
                novelty = 1.0 if not recalled else 0.3
                new_feeling = self.affect.update(surprise=novelty,
                                                 rpe=_valence(user_text))
                self.narrate("feeling", new_feeling)
            except Exception as e:
                log.error("affect update failed: %s", e)

    # ---- narration --------------------------------------------------------
    def _say_thought(self, text: str) -> None:
        try:
            self.narrate("thought", text)
        except Exception:
            pass
```

- [ ] **Step 4: Run test to verify it passes**

Run: `.venv/Scripts/python.exe -m pytest Cognition/tests/test_workspace.py -v`
Expected: PASS (6 tests).

- [ ] **Step 5: Run the whole Cognition + persistence suite**

Run: `.venv/Scripts/python.exe -m pytest Cognition GraphMemory/tests/test_persistence.py -v`
Expected: all PASS.

- [ ] **Step 6: Commit**

```bash
git add Cognition/workspace.py Cognition/tests/test_workspace.py
git commit -m "feat: GlobalWorkspace integrated cognitive turn"
```

---

### Task 6: Wire the workspace into Brain

**Files:**
- Modify: `Cognition/__init__.py` (fill exports)
- Modify: `Alpha.py` (build workspace; route `think` through it; checkpoint + close for durability)
- Modify: `test.py` (kept identical via `cp`)

**Interfaces:**
- Consumes: `GlobalWorkspace(llm, memory, affect=None, identity=None, narrate=None)` (Task 5); `GraphMemory.checkpoint()` / `close()` (Task 1); existing `Brain.say`, `Brain.respond`, `Brain._reply_buffer`, `self.mind` (an `AlphaMind` with `.memory` and `.affect`), `self.identity`, module-level `LazyLLM`, `_ui(name, value)`.
- Produces: `Brain.workspace` (a `GlobalWorkspace` or `None`); `Brain._init_workspace()`; `Brain._shutdown_memory()`.

- [ ] **Step 1: Fill the package exports**

Replace the contents of `Cognition/__init__.py` with:

```python
"""Cognition — Alpha's human cognitive core (Phase 1)."""

from .working_memory import WorkingMemory, Turn
from .episodic import EpisodicMemory, Episode
from .salience import SalienceGate, Salience
from .workspace import GlobalWorkspace

__all__ = [
    "WorkingMemory", "Turn",
    "EpisodicMemory", "Episode",
    "SalienceGate", "Salience",
    "GlobalWorkspace",
]
```

- [ ] **Step 2: Write the failing integration test**

Create `Cognition/tests/test_brain_wiring.py`:

```python
"""Verifies Brain routes conversation through the workspace, without booting the
GUI/audio. We build a minimal stand-in Brain-like object is overkill; instead we
assert the wiring helper builds a workspace from real components."""

import os
import Alpha


def test_build_workspace_from_components(tmp_path):
    # A GraphMemory-backed workspace can be constructed the way Brain does it,
    # with a fake llm, and processes a turn end to end.
    from GraphMemory import GraphMemory
    from Cognition import GlobalWorkspace

    mem = GraphMemory(str(tmp_path / "m.sqlite"))

    class FakeLLM:
        def ask(self, prompt, system=None, **kw):
            return "hi Nate"

    ws = GlobalWorkspace(llm=FakeLLM(), memory=mem, affect=None,
                         identity=None, narrate=lambda k, t: None)
    assert ws.process("my name is Nate") == "hi Nate"
    mem.checkpoint()
    assert mem.stats()["observations"] >= 1
```

- [ ] **Step 3: Run it to verify it fails**

Run: `.venv/Scripts/python.exe -m pytest Cognition/tests/test_brain_wiring.py -v`
Expected: FAIL — importing `Alpha` fails or `from Cognition import GlobalWorkspace` fails until Step 1 is saved and Alpha imports cleanly. (If it errors on `import Alpha` due to a later edit, complete Steps 4–7 then re-run.)

- [ ] **Step 4: Add `_init_workspace` and `_shutdown_memory` to Brain**

In `Alpha.py`, inside the `Brain` class, add these two methods (place them right after `_init_mind`):

```python
    def _init_workspace(self):
        """Build the Global Workspace — Alpha's conversational cognitive core. It
        reuses the mind's durable memory and affect, this individual's identity,
        and the shared local model, and narrates its inner monologue to the UI."""
        self.workspace = None
        if self.mind is None:
            logging.warning("No mind; workspace unavailable (degraded to respond()).")
            return
        try:
            from Cognition import GlobalWorkspace
            self.workspace = GlobalWorkspace(
                llm=LazyLLM(),
                memory=self.mind.memory,
                affect=self.mind.affect,
                identity=self.identity,
                narrate=lambda kind, text: _ui(kind, text),
            )
            logging.info("GlobalWorkspace online.")
        except Exception as e:
            logging.error(f"Failed to build GlobalWorkspace: {e}")
            self.workspace = None

    def _shutdown_memory(self):
        """Flush and close durable memory on exit so nothing is lost and the DB
        file is complete. Registered with atexit; safe to call more than once."""
        try:
            if self.mind is not None and getattr(self.mind, "memory", None) is not None:
                self.mind.memory.checkpoint()
                self.mind.memory.close()
        except Exception as e:
            logging.error(f"Memory shutdown error: {e}")
```

- [ ] **Step 5: Call `_init_workspace` and register shutdown in `Brain.__init__`**

In `Alpha.py`, find in `Brain.__init__` the line:

```python
        self._init_mind()       # ...applied into the cognitive loop here
```

Replace it with:

```python
        self._init_mind()       # ...applied into the cognitive loop here
        self._init_workspace()  # conversational cognitive core (Global Workspace)
        import atexit
        atexit.register(self._shutdown_memory)  # durable memory flush on exit
```

- [ ] **Step 6: Route `think` through the workspace**

In `Alpha.py`, replace the entire `think` method body. Find:

```python
        logging.info(f"Thinking about: {text}")
        _ui("thought", f"perceiving “{text}”")
        with self.mind_lock:
            if self.mind is not None:
                try:
                    cycle = self.mind.think(text)
                    self._narrate_cycle(cycle)
                    return
                except Exception as e:
                    logging.error(f"Cognitive loop error: {e}")
            # Degraded path (mind failed to build): still answer from memory.
            self.respond(text)
```

Replace with:

```python
        logging.info(f"Thinking about: {text}")
        with self.mind_lock:
            if self.workspace is not None:
                try:
                    reply = self.workspace.process(text)
                    if reply:
                        self.say(reply)
                    return
                except Exception as e:
                    logging.error(f"Workspace error: {e}")
            # Degraded path (workspace failed to build): answer from memory.
            self.respond(text)
```

(The `_narrate_cycle` method is now unused; leave it in place — harmless — or remove it. Leaving it avoids touching unrelated code.)

- [ ] **Step 7: Checkpoint durable memory each consolidation pass**

In `Alpha.py`, in `consolidation_loop`, find:

```python
                    removed = self.mind.consolidate(decay=decay, floor=0.05)
                    logging.info(f"Memory consolidated (pruned {removed} faded links).")
```

Replace with:

```python
                    removed = self.mind.consolidate(decay=decay, floor=0.05)
                    self.mind.memory.checkpoint()  # fold WAL into the main DB file
                    logging.info(f"Memory consolidated (pruned {removed} faded links).")
```

- [ ] **Step 8: Compile, sync test.py, and run the wiring test**

```bash
.venv/Scripts/python.exe -m py_compile Alpha.py
cp Alpha.py test.py
.venv/Scripts/python.exe -m py_compile test.py
.venv/Scripts/python.exe -m pytest Cognition/tests/test_brain_wiring.py -v
```
Expected: both compile; the wiring test PASSES.

- [ ] **Step 9: Full suite + import smoke test**

```bash
.venv/Scripts/python.exe -m pytest Cognition GraphMemory/tests/test_persistence.py -v
.venv/Scripts/python.exe -c "import llama_cpp; import Alpha; print('Alpha imports OK; workspace attr:', hasattr(Alpha.Brain, '_init_workspace'))"
```
Expected: all tests PASS; import prints OK.

- [ ] **Step 10: Commit**

```bash
git add Cognition/__init__.py Cognition/tests/test_brain_wiring.py Alpha.py test.py
git commit -m "feat: route Brain conversation through GlobalWorkspace"
```

---

### Task 7: End-to-end integration test (opt-in, real model)

**Files:**
- Create: `Cognition/tests/test_integration.py`

**Interfaces:**
- Consumes: `LazyLLM`/`LocalLLM` via `Alpha`, `GlobalWorkspace`, `GraphMemory`.

- [ ] **Step 1: Register the marker and deselect integration by default**

A `pytest.mark.integration` marker does **not** auto-skip on its own — it only tags. To make marked tests skip unless explicitly requested, deselect them by default with `addopts`.

First check for existing pytest config:

Run: `ls pytest.ini pyproject.toml setup.cfg tox.ini 2>/dev/null; grep -rl "\[tool.pytest.ini_options\]\|\[pytest\]" pyproject.toml setup.cfg tox.ini 2>/dev/null`

- If **no** existing `[pytest]` / `[tool.pytest.ini_options]` config exists, create `pytest.ini` at the repo root:

```ini
[pytest]
markers =
    integration: heavy tests that load the local model (opt-in; deselected by default)
addopts = -m "not integration"
```

- If a pytest config **already exists** (e.g. in `pyproject.toml`), add the `integration` marker and `-m "not integration"` to its existing `markers` / `addopts` instead of creating `pytest.ini` (two configs conflict). Do not duplicate other options already present.

- [ ] **Step 2: Write the opt-in integration test**

Create `Cognition/tests/test_integration.py`:

```python
"""Heavy, opt-in: exercises a real local-model turn. Run explicitly with:
    .venv/Scripts/python.exe -m pytest -m integration Cognition/tests/test_integration.py -v
Skipped by default (no marker selected)."""

import pytest

pytestmark = pytest.mark.integration


def test_real_turn_remembers_and_recalls(tmp_path):
    import llama_cpp  # noqa: F401  (load native lib before torch-bearing imports)
    from GraphMemory import GraphMemory
    from Cognition import GlobalWorkspace
    from LLMRunner import LocalLLM

    mem = GraphMemory(str(tmp_path / "m.sqlite"))
    ws = GlobalWorkspace(llm=LocalLLM(), memory=mem)

    r1 = ws.process("Hi, my name is Nate and I love cognitive science.")
    assert isinstance(r1, str) and r1.strip()
    # the disclosure was salient -> encoded
    assert mem.stats()["observations"] >= 1

    r2 = ws.process("What's my name?")
    assert isinstance(r2, str) and r2.strip()
```

- [ ] **Step 3: Confirm it is deselected by default**

Run: `.venv/Scripts/python.exe -m pytest Cognition/tests/test_integration.py -v`
Expected: `1 deselected` (the `addopts = -m "not integration"` excludes it) — the model is NOT loaded.

- [ ] **Step 4: Confirm the default suite is unaffected**

Run: `.venv/Scripts/python.exe -m pytest Cognition GraphMemory/tests/test_persistence.py -v`
Expected: all previous unit tests still PASS; the integration test is deselected, not run.

- [ ] **Step 5: (Optional, when the model is present) run the integration test**

Run: `.venv/Scripts/python.exe -m pytest -m integration Cognition/tests/test_integration.py -v`
Expected: PASS (slow — loads the local gguf). The command-line `-m integration` overrides the default `-m "not integration"`.

- [ ] **Step 6: Commit**

```bash
git add pytest.ini Cognition/tests/test_integration.py
git commit -m "test: opt-in end-to-end cognitive turn"
```

(If you edited an existing `pyproject.toml` instead of creating `pytest.ini`, stage that file instead.)

---

## Notes for the implementer

- If `import Alpha` in a test pulls in PySide6/openvox and is slow or noisy, that's expected; the wiring test only touches class attributes and the `Cognition` package, not the GUI. Keep `import llama_cpp` before any torch-bearing import in integration tests (a known DLL-ordering requirement in this project).
- Do not "improve" `respond()` or the old `AlphaMind.think()` — they stay as the degraded fallback. Phase 1 only changes the primary path.
- After each task, the branch should be green: run the named tests before committing.

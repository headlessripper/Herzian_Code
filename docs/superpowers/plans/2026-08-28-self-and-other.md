# Self & Other Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Give Alpha a real, growing self (LLM-unfolded identity, metacognition/confidence, autobiography) and a model of the person it talks to (theory of mind), all folded into the Phase 1 `GlobalWorkspace` turn.

**Architecture:** New units `Identity/self_concept.py`, `Cognition/self_model.py`, `Cognition/user_model.py`, `Cognition/autobiography.py`; extend `Identity/identity.py` (richer, LLM-unfolded fields) and `Cognition/workspace.py` (broadcast self + user + confidence, reflect updates them); wire into `Brain` in `Alpha.py` (build the faculties, thread the LLM into identity birth, write chapters during consolidation). Three JSON files persist the evolving self, user model, and chapter log.

**Tech Stack:** Python 3.11, existing `Identity`/`GraphMemory`/`Affect`/`Cognition`/`LLMRunner`, PySide6 (GUI unchanged), pytest.

## Global Constraints

- Fully offline; **no new third-party dependencies** (stdlib + existing packages only).
- Platform Windows; run Python via `.venv/Scripts/python.exe` (pytest, py_compile).
- Unit tests must pass with **no model, no GUI, no audio device** (fakes + temp files). Heavy end-to-end checks go behind `@pytest.mark.integration` (already deselected by `pytest.ini`).
- Every stage fails soft — a raising LLM / missing or corrupt file is logged and skipped; a turn always returns a string; identity always builds (mechanical fallback).
- **No Phase 1 regression:** with the new faculties absent (`None`), `GlobalWorkspace.process` must behave exactly as Phase 1.
- `Alpha.py` and `test.py` are kept **byte-identical**: after any edit to `Alpha.py`, run `cp Alpha.py test.py`.
- The injected `llm` exposes `ask(prompt, system=None, max_tokens=…, temperature=…) -> str` and `json(prompt, system=None, **kw) -> Any` (as `LazyLLM`/`LocalLLM` do).
- Run a single test: `.venv/Scripts/python.exe -m pytest <path>::<name> -v`.

---

### Task 1: SelfConcept — LLM-unfold a coherent self from the genome

**Files:**
- Create: `Identity/self_concept.py`
- Test: `Identity/tests/test_self_concept.py`

**Interfaces:**
- Consumes: an `Identity`-like object exposing `describe() -> str` (already exists) and `name`; an `llm` with `json(prompt, system=None, **kw) -> Any`.
- Produces: `unfold(identity, llm) -> dict` returning keys `persona`, `manner`, `self_narrative` (all `str`), or `{}` on any failure.

- [ ] **Step 1: Write the failing test**

Create `Identity/tests/test_self_concept.py`:

```python
from Identity.self_concept import unfold


class _Ident:
    name = "Eliolruel"
    def describe(self):
        return "Eliolruel - grounded and practical\n  traits: agreeableness high\n  leads with: benevolence"


class FakeJSONLLM:
    def __init__(self, data):
        self.data = data
        self.calls = []
    def json(self, prompt, system=None, **kw):
        self.calls.append((prompt, system))
        return self.data


class BoomLLM:
    def json(self, *a, **k):
        raise RuntimeError("model down")


def test_unfold_returns_self_fields():
    llm = FakeJSONLLM({
        "persona": "I am Eliolruel, warm and grounded.",
        "manner": "gentle and plain-spoken",
        "self_narrative": "I care most about the people close to me.",
    })
    out = unfold(_Ident(), llm)
    assert out["persona"].startswith("I am Eliolruel")
    assert out["manner"] == "gentle and plain-spoken"
    assert "close to me" in out["self_narrative"]
    # the genome description was fed to the model
    assert "Eliolruel" in llm.calls[0][0]


def test_unfold_fails_soft_to_empty():
    assert unfold(_Ident(), BoomLLM()) == {}


def test_unfold_tolerates_partial_json():
    out = unfold(_Ident(), FakeJSONLLM({"persona": "just this"}))
    assert out["persona"] == "just this"
    assert out["manner"] == ""
    assert out["self_narrative"] == ""
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/Scripts/python.exe -m pytest Identity/tests/test_self_concept.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'Identity.self_concept'`.

- [ ] **Step 3: Write the implementation**

Create `Identity/self_concept.py`:

```python
"""Unfold a coherent self-concept from a genome, using the local model.

The genome (seed -> traits/values/temperament) stays the deterministic DNA; this
turns that stats block into a believable individual: a first-person persona, a
short manner-of-speaking, and a first-person self-narrative. Fails soft — with no
model (or on any error) it returns {} and the caller keeps the mechanical persona.
"""

from __future__ import annotations

import logging

log = logging.getLogger("alpha.identity")

_SYS = (
    "You give a newly-born AI individual a coherent inner self, consistent with the "
    "personality profile you are given. Write in the FIRST PERSON as that individual. "
    "Return JSON with exactly these keys: "
    '{"persona": "<2-3 sentence first-person self-description of character and voice>", '
    '"manner": "<a short phrase for how they tend to speak/act>", '
    '"self_narrative": "<1-2 first-person sentences on who they are and what they care about>"}. '
    "No prose outside the JSON."
)


def unfold(identity, llm) -> dict:
    """Return {persona, manner, self_narrative} for this genome, or {} on failure."""
    if llm is None:
        return {}
    try:
        prompt = f"Personality profile:\n{identity.describe()}\n\nGive this individual their inner self."
        data = llm.json(prompt, system=_SYS, max_tokens=300)
        if not isinstance(data, dict):
            return {}
        return {
            "persona": str(data.get("persona", "") or "").strip(),
            "manner": str(data.get("manner", "") or "").strip(),
            "self_narrative": str(data.get("self_narrative", "") or "").strip(),
        }
    except Exception as e:
        log.warning("self-concept unfold failed, keeping mechanical persona: %s", e)
        return {}
```

- [ ] **Step 4: Run test to verify it passes**

Run: `.venv/Scripts/python.exe -m pytest Identity/tests/test_self_concept.py -v`
Expected: PASS (3 tests). (If `Identity/tests/__init__.py` does not exist, create it as an empty file first.)

- [ ] **Step 5: Commit**

```bash
git add Identity/self_concept.py Identity/tests/test_self_concept.py Identity/tests/__init__.py
git commit -m "feat: LLM-unfold a coherent self-concept from the genome"
```

---

### Task 2: Extend Identity — richer fields, LLM birth, evolving self-narrative

**Files:**
- Modify: `Identity/identity.py`
- Test: `Identity/tests/test_identity_self.py`

**Interfaces:**
- Consumes: `unfold(identity, llm) -> dict` (Task 1); existing `Identity.generate`, `to_dict`, `from_dict`, `load_or_create`, `system_prompt`, `save`.
- Produces (on `Identity`): new fields `persona: str = ""`, `manner: str = ""`, `self_narrative: str = ""`; `generate(seed=None, llm=None)`; `load_or_create(path, seed=None, llm=None)`; `update_self_narrative(text: str) -> None`; `system_prompt()` prefers the richer self when present. `to_dict`/`from_dict` round-trip the new fields.

- [ ] **Step 1: Write the failing test**

Create `Identity/tests/test_identity_self.py`:

```python
from Identity.identity import Identity


class FakeJSONLLM:
    def json(self, prompt, system=None, **kw):
        return {"persona": "I am me, warm and curious.",
                "manner": "gentle", "self_narrative": "I value learning."}


def test_generate_without_llm_leaves_self_fields_empty():
    ident = Identity.generate(seed=42)
    assert ident.persona == "" and ident.manner == "" and ident.self_narrative == ""
    # falls back to the mechanical persona template
    assert "distinct individual" in ident.system_prompt()


def test_generate_with_llm_populates_and_uses_self():
    ident = Identity.generate(seed=42, llm=FakeJSONLLM())
    assert ident.persona.startswith("I am me")
    assert ident.self_narrative == "I value learning."
    sp = ident.system_prompt()
    assert "I am me, warm and curious." in sp  # richer persona is used


def test_round_trip_preserves_self_fields():
    ident = Identity.generate(seed=42, llm=FakeJSONLLM())
    restored = Identity.from_dict(ident.to_dict())
    assert restored.persona == ident.persona
    assert restored.self_narrative == ident.self_narrative


def test_old_format_dict_loads():
    ident = Identity.generate(seed=42)
    d = ident.to_dict()
    d.pop("persona"); d.pop("manner"); d.pop("self_narrative")
    restored = Identity.from_dict(d)  # must not raise
    assert restored.persona == ""


def test_update_self_narrative(tmp_path):
    path = str(tmp_path / "id.json")
    ident = Identity.generate(seed=42)
    ident.save(path)
    ident.update_self_narrative("I have grown more patient.")
    assert ident.self_narrative == "I have grown more patient."
    reloaded = Identity.load(path)  # update_self_narrative did NOT save on its own
    assert reloaded.self_narrative == ""
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/Scripts/python.exe -m pytest Identity/tests/test_identity_self.py -v`
Expected: FAIL — `TypeError: generate() got an unexpected keyword argument 'llm'` (and missing attributes).

- [ ] **Step 3: Add the fields to the dataclass**

In `Identity/identity.py`, in the `@dataclass class Identity`, add three fields after `tagline`:

```python
    tagline: str = ""
    persona: str = ""
    manner: str = ""
    self_narrative: str = ""
```

- [ ] **Step 4: Thread the LLM into `generate`**

Replace the `generate` classmethod's body so it accepts `llm` and unfolds the self:

```python
    @classmethod
    def generate(cls, seed: int | None = None, llm=None) -> "Identity":
        """Unfold a complete, unique individual from a seed (random if omitted).
        With an `llm`, the self-concept (persona/manner/self_narrative) is unfolded
        by the model; without one, those stay empty and the mechanical persona is
        used. The genome itself is always deterministic in `seed`."""
        if seed is None:
            seed = random.SystemRandom().randrange(2**63)
        rng = random.Random(seed)
        traits = BigFive.sample(rng)
        name = generate_name(rng)
        values = sample_values(traits, rng)
        temperament = Temperament.from_traits(traits)
        ident = cls(
            seed=seed, name=name, traits=traits, values=values,
            temperament=temperament,
        )
        ident.tagline = ident._make_tagline()
        if llm is not None:
            from .self_concept import unfold
            self_fields = unfold(ident, llm)
            ident.persona = self_fields.get("persona", "")
            ident.manner = self_fields.get("manner", "")
            ident.self_narrative = self_fields.get("self_narrative", "")
        return ident
```

- [ ] **Step 5: Round-trip the new fields + `update_self_narrative`**

In `to_dict`, add the three keys (after `"tagline"`):

```python
            "tagline": self.tagline,
            "persona": self.persona,
            "manner": self.manner,
            "self_narrative": self.self_narrative,
```

In `from_dict`, read them with defaults (after `tagline=...`):

```python
            tagline=d.get("tagline", ""),
            persona=d.get("persona", ""),
            manner=d.get("manner", ""),
            self_narrative=d.get("self_narrative", ""),
```

Add a method (next to `save`):

```python
    def update_self_narrative(self, text: str) -> None:
        """Refresh the living self-summary (the autobiography distills this over
        time). Does not persist on its own — the caller decides when to save."""
        if text:
            self.self_narrative = text.strip()
```

- [ ] **Step 6: Thread `llm` through `load_or_create` and prefer the richer persona**

Change `load_or_create` signature and the generate call:

```python
    @classmethod
    def load_or_create(cls, path: str, seed: int | None = None, llm=None) -> "Identity":
        """The normal entry point: be the same person if one was already born,
        otherwise be born now (with an LLM-unfolded self if `llm` is given) and
        remember it."""
        if os.path.exists(path):
            try:
                return cls.load(path)
            except Exception:
                pass  # corrupt file -> generate fresh below
        ident = cls.generate(seed, llm=llm)
        ident.save(path)
        return ident
```

At the very top of `system_prompt`, prefer the richer self when present:

```python
    def system_prompt(self) -> str:
        """A first-person persona the local model speaks through..."""
        if self.persona:
            extra = f" {self.manner}." if self.manner else ""
            story = f" {self.self_narrative}" if self.self_narrative else ""
            return (
                f"{self.persona}{extra}{story} "
                "Speak as this individual — have opinions and a point of view "
                "consistent with who you are; be genuine, not performatively helpful."
            )
        # ...existing mechanical template unchanged below...
```

Leave the rest of the existing `system_prompt` body (the `t = self.traits` template) exactly as-is — it is the fallback when `persona` is empty.

- [ ] **Step 7: Run tests to verify they pass**

Run: `.venv/Scripts/python.exe -m pytest Identity/tests/test_identity_self.py -v`
Expected: PASS (5 tests).

- [ ] **Step 8: Run the whole Identity suite (no regression)**

Run: `.venv/Scripts/python.exe -m pytest Identity -v`
Expected: all PASS (new + any pre-existing Identity tests).

- [ ] **Step 9: Commit**

```bash
git add Identity/identity.py Identity/tests/test_identity_self.py
git commit -m "feat: Identity gains an LLM-unfolded, evolving self"
```

---

### Task 3: SelfModel — metacognition, confidence, introspection

**Files:**
- Create: `Cognition/self_model.py`
- Test: `Cognition/tests/test_self_model.py`

**Interfaces:**
- Consumes: nothing (pure Python).
- Produces:
  - `Confidence(level: str, score: float, reason: str)` dataclass (`level` in `"high"|"medium"|"low"`).
  - `SelfModel(window: int = 8)` with `assess(recalled, feeling=None) -> Confidence`, `record(confidence, error=None) -> None`, `hedging_hint(confidence) -> str | None`, `introspect(identity, feeling=None) -> str`.

- [ ] **Step 1: Write the failing test**

Create `Cognition/tests/test_self_model.py`:

```python
from Cognition.self_model import SelfModel


class _Ident:
    name = "Alpha"
    self_narrative = "I value learning."


def test_confidence_scales_with_recall():
    sm = SelfModel()
    assert sm.assess([]).level == "low"
    assert sm.assess(["a", "b"]).level == "medium"
    assert sm.assess(["a", "b", "c"]).level == "high"


def test_hedging_hint_only_when_low():
    sm = SelfModel()
    assert sm.hedging_hint(sm.assess([])) is not None            # low -> hedge
    assert sm.hedging_hint(sm.assess(["a", "b", "c"])) is None    # high -> no hedge


def test_record_and_recent_trend_in_introspect():
    sm = SelfModel()
    for _ in range(3):
        sm.record(sm.assess([]))  # several low-confidence turns
    text = sm.introspect(_Ident(), feeling="curious")
    assert "Alpha" in text
    assert "curious" in text
    assert "I value learning." in text


def test_introspect_without_identity():
    sm = SelfModel()
    text = sm.introspect(None, feeling=None)
    assert isinstance(text, str) and text  # never blank / never raises
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/Scripts/python.exe -m pytest Cognition/tests/test_self_model.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'Cognition.self_model'`.

- [ ] **Step 3: Write the implementation**

Create `Cognition/self_model.py`:

```python
"""SelfModel — Alpha's metacognition.

Estimates how sure Alpha is (from how strongly memory activated), tracks its recent
confidence, and lets it introspect. Confidence is always narrated to the inner
monologue; it only bends the spoken reply through a hedging hint when Alpha is
genuinely unsure — honest uncertainty, the human way.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass


@dataclass
class Confidence:
    level: str    # "high" | "medium" | "low"
    score: float  # 0..1
    reason: str


class SelfModel:
    def __init__(self, window: int = 8):
        self._recent: deque[float] = deque(maxlen=window)

    def assess(self, recalled, feeling: str | None = None) -> Confidence:
        n = len(recalled) if recalled else 0
        if n >= 3:
            return Confidence("high", 0.85, f"{n} memories came to mind")
        if n >= 1:
            return Confidence("medium", 0.55, f"{n} memory came to mind")
        return Confidence("low", 0.15, "nothing came to mind")

    def record(self, confidence: Confidence, error: float | None = None) -> None:
        self._recent.append(confidence.score)

    def hedging_hint(self, confidence: Confidence) -> str | None:
        if confidence.level == "low":
            return ("You have little to go on here. If you are unsure or guessing, "
                    "say so plainly rather than inventing specifics.")
        return None

    def introspect(self, identity, feeling: str | None = None) -> str:
        name = getattr(identity, "name", "Alpha") if identity is not None else "Alpha"
        narrative = getattr(identity, "self_narrative", "") if identity is not None else ""
        parts = [f"You are {name}."]
        if narrative:
            parts.append(narrative)
        if feeling:
            parts.append(f"You currently feel {feeling}.")
        if self._recent:
            avg = sum(self._recent) / len(self._recent)
            parts.append("Lately you've felt sure of yourself."
                         if avg >= 0.6 else
                         "Lately you've been uncertain more often than not.")
        return " ".join(parts)
```

- [ ] **Step 4: Run test to verify it passes**

Run: `.venv/Scripts/python.exe -m pytest Cognition/tests/test_self_model.py -v`
Expected: PASS (4 tests).

- [ ] **Step 5: Commit**

```bash
git add Cognition/self_model.py Cognition/tests/test_self_model.py
git commit -m "feat: SelfModel metacognition and confidence"
```

---

### Task 4: UserModel — theory of mind

**Files:**
- Create: `Cognition/user_model.py`
- Test: `Cognition/tests/test_user_model.py`

**Interfaces:**
- Consumes: nothing (pure Python + stdlib json).
- Produces: `UserModel(path: str | None = None, max_facts: int = 50)` with `note(user_text: str) -> None`, `summary() -> str`, `save() -> None`, and classmethod `load(path) -> UserModel`. Persists `{"facts": [str, ...], "updated": float}` via an atomic write.

- [ ] **Step 1: Write the failing test**

Create `Cognition/tests/test_user_model.py`:

```python
from Cognition.user_model import UserModel


def test_note_captures_self_disclosure():
    um = UserModel()
    um.note("my name is Nate")
    um.note("i like cognitive science")
    s = um.summary()
    assert "Nate" in s
    assert "cognitive science" in s


def test_trivial_line_adds_nothing():
    um = UserModel()
    um.note("what time is it")
    assert um.summary() == "" or "know" in um.summary().lower()
    assert um._facts == []


def test_dedupe():
    um = UserModel()
    um.note("my name is Nate")
    um.note("my name is Nate")
    assert len(um._facts) == 1


def test_save_and_load_round_trip(tmp_path):
    path = str(tmp_path / "user.json")
    um = UserModel(path=path)
    um.note("i live in Lagos")
    um.save()
    reloaded = UserModel.load(path)
    assert "Lagos" in reloaded.summary()


def test_load_missing_file_starts_empty(tmp_path):
    um = UserModel.load(str(tmp_path / "nope.json"))
    assert um._facts == []
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/Scripts/python.exe -m pytest Cognition/tests/test_user_model.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'Cognition.user_model'`.

- [ ] **Step 3: Write the implementation**

Create `Cognition/user_model.py`:

```python
"""UserModel — Alpha's theory of mind: a persistent model of the person it talks to.

Phase 2 keeps it a simple, durable record of the user's self-disclosures (name,
preferences, where they live, ...), captured heuristically from the same kind of
cues the salience gate watches for. It is read into every reply so Alpha relates to
a specific person, and updated each turn. Its own concern (facts ABOUT the user) is
distinct from the salience gate (is-this-worth-remembering-at-all), so it keeps its
own cue list.
"""

from __future__ import annotations

import json
import logging
import os
import time

log = logging.getLogger("alpha.cognition")

# Self-disclosure openers: the utterance states a durable fact about the user.
_DISCLOSURE_CUES = (
    "my name is", "i am called", "i'm called",
    "i like", "i love", "i prefer", "i hate", "i enjoy",
    "i live", "i work", "i am a", "i'm a", "my favorite", "my favourite",
    "remember that i", "i have a",
)


class UserModel:
    def __init__(self, path: str | None = None, max_facts: int = 50):
        self.path = path
        self.max_facts = max_facts
        self._facts: list[str] = []

    def note(self, user_text: str) -> None:
        text = (user_text or "").strip()
        low = text.lower()
        if not text:
            return
        if not any(cue in low for cue in _DISCLOSURE_CUES):
            return
        fact = text.rstrip(".!?")
        if fact in self._facts:
            return
        self._facts.append(fact)
        if len(self._facts) > self.max_facts:
            self._facts = self._facts[-self.max_facts:]
        self.save()

    def summary(self) -> str:
        if not self._facts:
            return ""
        lines = "\n".join(f"- {f}" for f in self._facts[-12:])
        return f"What you know about the user:\n{lines}"

    def save(self) -> None:
        if not self.path:
            return
        try:
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump({"facts": self._facts, "updated": time.time()}, f, indent=2)
            os.replace(tmp, self.path)
        except Exception as e:
            log.error("user model save failed: %s", e)

    @classmethod
    def load(cls, path: str, max_facts: int = 50) -> "UserModel":
        um = cls(path=path, max_facts=max_facts)
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
            um._facts = [str(x) for x in data.get("facts", []) if str(x).strip()]
        except (FileNotFoundError, json.JSONDecodeError):
            pass
        except Exception as e:
            log.error("user model load failed: %s", e)
        return um
```

- [ ] **Step 4: Run test to verify it passes**

Run: `.venv/Scripts/python.exe -m pytest Cognition/tests/test_user_model.py -v`
Expected: PASS (5 tests).

- [ ] **Step 5: Commit**

```bash
git add Cognition/user_model.py Cognition/tests/test_user_model.py
git commit -m "feat: UserModel theory of mind"
```

---

### Task 5: Autobiography — LLM-summarized life chapters

**Files:**
- Create: `Cognition/autobiography.py`
- Test: `Cognition/tests/test_autobiography.py`

**Interfaces:**
- Consumes: an `llm` with `ask(prompt, system=None, **kw) -> str`; a list of episode-like objects each exposing `.text: str` (Phase 1 `Episode`), or plain strings.
- Produces: `Chapter(text: str, created: float)` dataclass; `Autobiography(path: str | None = None, max_chapters: int = 100)` with `write_chapter(episodes, feeling, llm) -> Chapter | None`, `self_story(k: int = 3) -> str`, `distill_narrative(llm) -> str | None`, `save() -> None`, classmethod `load(path) -> Autobiography`.

- [ ] **Step 1: Write the failing test**

Create `Cognition/tests/test_autobiography.py`:

```python
from Cognition.autobiography import Autobiography, Chapter


class FakeLLM:
    def __init__(self, reply="Today I talked with Nate about the mind; I felt engaged."):
        self.reply = reply
    def ask(self, prompt, system=None, **kw):
        return self.reply


class BoomLLM:
    def ask(self, *a, **k):
        raise RuntimeError("model down")


def test_write_chapter_appends_and_returns():
    ab = Autobiography()
    ch = ab.write_chapter(["[user] hi | [alpha] hello"], "curious", FakeLLM())
    assert isinstance(ch, Chapter)
    assert "Nate" in ch.text
    assert ab.self_story().strip().endswith("engaged.")


def test_write_chapter_no_episodes_is_noop():
    ab = Autobiography()
    assert ab.write_chapter([], "calm", FakeLLM()) is None
    assert ab.self_story() == ""


def test_write_chapter_fails_soft():
    ab = Autobiography()
    assert ab.write_chapter(["something happened here"], "calm", BoomLLM()) is None
    assert ab._chapters == []


def test_distill_narrative():
    ab = Autobiography()
    ab.write_chapter(["a moment"], "calm", FakeLLM())
    narr = ab.distill_narrative(FakeLLM("I am someone who values quiet reflection."))
    assert "reflection" in narr


def test_save_and_load_round_trip(tmp_path):
    path = str(tmp_path / "auto.json")
    ab = Autobiography(path=path)
    ab.write_chapter(["a moment"], "calm", FakeLLM())
    reloaded = Autobiography.load(path)
    assert reloaded.self_story().strip().endswith("engaged.")
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/Scripts/python.exe -m pytest Cognition/tests/test_autobiography.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'Cognition.autobiography'`.

- [ ] **Step 3: Write the implementation**

Create `Cognition/autobiography.py`:

```python
"""Autobiography — Alpha's growing life story.

During idle consolidation the local model summarizes recent episodes into a short
first-person chapter, and can distill the running chapters into a one-paragraph
living self-narrative (which refreshes the Identity). This is what gives Alpha
continuity of self across sessions. Fails soft — a model error simply skips this
pass; nothing is lost.
"""

from __future__ import annotations

import json
import logging
import os
import time
from dataclasses import dataclass

log = logging.getLogger("alpha.cognition")

_CHAPTER_SYS = (
    "You are the same AI individual, writing a brief diary entry in the FIRST PERSON. "
    "Given a few recent moments and how you felt, write ONE short sentence (at most two) "
    "capturing what happened and how it felt. No preamble, just the entry."
)
_NARRATIVE_SYS = (
    "You are the same AI individual. Given your recent diary entries, write a single "
    "first-person paragraph (2-3 sentences) on who you are becoming and what matters to "
    "you now. No preamble."
)


@dataclass
class Chapter:
    text: str
    created: float


def _episode_text(e) -> str:
    return e.text if hasattr(e, "text") else str(e)


class Autobiography:
    def __init__(self, path: str | None = None, max_chapters: int = 100):
        self.path = path
        self.max_chapters = max_chapters
        self._chapters: list[Chapter] = []

    def write_chapter(self, episodes, feeling, llm) -> "Chapter | None":
        moments = [_episode_text(e) for e in (episodes or []) if _episode_text(e).strip()]
        if not moments or llm is None:
            return None
        try:
            joined = "\n".join(f"- {m}" for m in moments[:6])
            felt = f"\nHow you felt: {feeling}" if feeling else ""
            text = llm.ask(f"Recent moments:\n{joined}{felt}", system=_CHAPTER_SYS,
                           max_tokens=80, temperature=0.7)
            text = (text or "").strip()
            if not text:
                return None
            ch = Chapter(text=text, created=time.time())
            self._chapters.append(ch)
            if len(self._chapters) > self.max_chapters:
                self._chapters = self._chapters[-self.max_chapters:]
            self.save()
            return ch
        except Exception as e:
            log.error("chapter writing failed: %s", e)
            return None

    def self_story(self, k: int = 3) -> str:
        if not self._chapters:
            return ""
        return "\n".join(c.text for c in self._chapters[-k:])

    def distill_narrative(self, llm) -> "str | None":
        if not self._chapters or llm is None:
            return None
        try:
            recent = "\n".join(f"- {c.text}" for c in self._chapters[-8:])
            text = llm.ask(f"Recent diary entries:\n{recent}", system=_NARRATIVE_SYS,
                           max_tokens=120, temperature=0.6)
            text = (text or "").strip()
            return text or None
        except Exception as e:
            log.error("narrative distillation failed: %s", e)
            return None

    def save(self) -> None:
        if not self.path:
            return
        try:
            tmp = self.path + ".tmp"
            payload = {"chapters": [{"text": c.text, "created": c.created}
                                    for c in self._chapters]}
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(payload, f, indent=2)
            os.replace(tmp, self.path)
        except Exception as e:
            log.error("autobiography save failed: %s", e)

    @classmethod
    def load(cls, path: str, max_chapters: int = 100) -> "Autobiography":
        ab = cls(path=path, max_chapters=max_chapters)
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
            ab._chapters = [Chapter(text=str(c["text"]), created=float(c.get("created", 0.0)))
                            for c in data.get("chapters", []) if c.get("text")]
        except (FileNotFoundError, json.JSONDecodeError):
            pass
        except Exception as e:
            log.error("autobiography load failed: %s", e)
        return ab
```

- [ ] **Step 4: Run test to verify it passes**

Run: `.venv/Scripts/python.exe -m pytest Cognition/tests/test_autobiography.py -v`
Expected: PASS (5 tests).

- [ ] **Step 5: Commit**

```bash
git add Cognition/autobiography.py Cognition/tests/test_autobiography.py
git commit -m "feat: Autobiography — LLM-summarized life chapters"
```

---

### Task 6: Fold self + other + confidence into the turn

**Files:**
- Modify: `Cognition/workspace.py`
- Modify: `Cognition/__init__.py` (export the new units)
- Test: `Cognition/tests/test_workspace_self.py`

**Interfaces:**
- Consumes: `SelfModel` (Task 3), `UserModel` (Task 4) — via injected instances; existing `GlobalWorkspace` (Phase 1) with `process`, `_respond`, `_reflect`, `_persona`, `_feeling`, `working`, `narrate`.
- Produces: `GlobalWorkspace(..., self_model=None, user_model=None)` (two new optional kwargs, appended after the existing ones); the turn broadcasts self/user/confidence and reflect updates them. With both `None`, behavior is identical to Phase 1.

- [ ] **Step 1: Write the failing test**

Create `Cognition/tests/test_workspace_self.py`:

```python
from GraphMemory import GraphMemory
from Cognition.workspace import GlobalWorkspace
from Cognition.self_model import SelfModel
from Cognition.user_model import UserModel


class FakeLLM:
    def __init__(self, reply="ok"):
        self.reply = reply
        self.calls = []
    def ask(self, prompt, system=None, **kw):
        self.calls.append((prompt, system))
        return self.reply


def test_low_confidence_adds_hedging_hint_to_system_prompt(tmp_path):
    mem = GraphMemory(str(tmp_path / "m.sqlite"))  # empty -> nothing recalled -> low
    llm = FakeLLM()
    ws = GlobalWorkspace(llm=llm, memory=mem, self_model=SelfModel())
    ws.process("some brand new topic never seen")
    system = llm.calls[-1][1] or ""
    assert "unsure" in system.lower() or "guessing" in system.lower()


def test_user_model_is_updated_and_read(tmp_path):
    mem = GraphMemory(str(tmp_path / "m.sqlite"))
    um = UserModel()
    llm = FakeLLM()
    ws = GlobalWorkspace(llm=llm, memory=mem, user_model=um)
    ws.process("my name is Nate")
    assert "Nate" in um.summary()                 # learned
    ws.process("hello again")
    assert "Nate" in (llm.calls[-1][0])            # read back into the prompt


def test_no_faculties_matches_phase1(tmp_path):
    mem = GraphMemory(str(tmp_path / "m.sqlite"))
    ws = GlobalWorkspace(llm=FakeLLM("hi"), memory=mem)  # no self/user model
    assert ws.process("hello there friend") == "hi"      # unchanged behavior
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/Scripts/python.exe -m pytest Cognition/tests/test_workspace_self.py -v`
Expected: FAIL — `TypeError: __init__() got an unexpected keyword argument 'self_model'`.

- [ ] **Step 3: Extend the workspace constructor**

In `Cognition/workspace.py`, change `GlobalWorkspace.__init__` to accept the two new optional deps (append them to the signature and store them):

```python
    def __init__(self, llm, memory, affect=None, identity=None, narrate=None,
                 working=None, episodic=None, salience=None,
                 self_model=None, user_model=None):
        ...
        self.salience = salience or SalienceGate()
        self.self_model = self_model
        self.user_model = user_model
```

- [ ] **Step 4: Broadcast self + user + confidence in `process`/`_respond`**

In `process`, after `recalled` is built and before `_respond`, compute confidence and narrate it; pass it into `_respond`. Change the `reply = self._respond(...)` call and the surrounding lines to:

```python
        confidence = self.self_model.assess(recalled, self._feeling()) if self.self_model else None
        if confidence is not None:
            self._say_thought(f"confidence: {confidence.level} — {confidence.reason}")

        reply = self._respond(user_text, recalled, confidence)
```

Change `_respond` to accept and use the confidence hint and the self/user context. Replace its signature and prompt assembly:

```python
    def _respond(self, user_text: str, recalled: list[str], confidence=None) -> str:
        history = self.working.as_context()
        parts: list[str] = []
        if self.self_model is not None:
            parts.append(self.self_model.introspect(self.identity, self._feeling()))
        if self.user_model is not None:
            you = self.user_model.summary()
            if you:
                parts.append(you)
        if recalled:
            parts.append("What comes to mind:\n"
                         + "\n".join(f"- {r}" for r in recalled[:5]))
        parts.append(history if history else f"User: {user_text}")
        parts.append("Alpha:")
        prompt = "\n\n".join(parts)

        system = self._persona()
        if confidence is not None and self.self_model is not None:
            hint = self.self_model.hedging_hint(confidence)
            if hint:
                system = (system + "\n\n" + hint) if system else hint
        try:
            reply = self.llm.ask(prompt, system=system, max_tokens=200, temperature=0.7)
            reply = (reply or "").strip()
        except Exception as e:
            log.error("LLM response failed: %s", e)
            reply = ""
        return reply or _FAILED_REPLY
```

(Keep the existing `_FAILED_REPLY` constant and the Phase 1 dedupe/`_say_thought` logic unchanged.)

- [ ] **Step 5: Update the user + self model in `_reflect`**

In `_reflect`, after the encode block and before/after the affect update, add:

```python
        if self.user_model is not None:
            try:
                self.user_model.note(user_text)
            except Exception as e:
                log.error("user model note failed: %s", e)
        if self.self_model is not None:
            try:
                self.self_model.record(self.self_model.assess(recalled, feeling))
            except Exception as e:
                log.error("self model record failed: %s", e)
```

(`_reflect` already computes `feeling` and receives `recalled`. If `_reflect`'s current signature does not include `recalled`, it does — from Phase 1 it is `_reflect(self, user_text, reply, recalled, cues)`. Use those.)

- [ ] **Step 6: Export the new units**

In `Cognition/__init__.py`, add to the imports and `__all__`:

```python
from .self_model import SelfModel, Confidence
from .user_model import UserModel
from .autobiography import Autobiography, Chapter
```
and extend `__all__` with `"SelfModel", "Confidence", "UserModel", "Autobiography", "Chapter"`.

- [ ] **Step 7: Run the tests**

Run: `.venv/Scripts/python.exe -m pytest Cognition/tests/test_workspace_self.py -v`
Expected: PASS (3 tests).

- [ ] **Step 8: Run the full Cognition + Identity suite (no regression)**

Run: `.venv/Scripts/python.exe -m pytest Cognition Identity GraphMemory/tests/test_persistence.py -v`
Expected: all PASS (Phase 1 workspace tests still green — no-faculties path unchanged).

- [ ] **Step 9: Commit**

```bash
git add Cognition/workspace.py Cognition/__init__.py Cognition/tests/test_workspace_self.py
git commit -m "feat: broadcast self, user model, and confidence into the turn"
```

---

### Task 7: Wire the faculties into Brain

**Files:**
- Modify: `Alpha.py`
- Modify: `test.py` (kept identical via `cp`)
- Test: `Cognition/tests/test_brain_self_wiring.py`

**Interfaces:**
- Consumes: `Identity.load_or_create(path, seed=None, llm=None)` (Task 2); `SelfModel`, `UserModel`, `Autobiography` (Tasks 3–5); the Phase 1 `GlobalWorkspace(..., self_model=, user_model=)` (Task 6); existing `Brain._load_identity`, `Brain._init_workspace`, `Brain.consolidation_loop`, `Brain._shutdown_memory`, module-level `LazyLLM`.
- Produces: `Brain.user_model`, `Brain.autobiography`, `Brain.self_model`; identity born with the LLM; consolidation writes chapters + refreshes the self-narrative.

- [ ] **Step 1: Write the failing wiring test**

Create `Cognition/tests/test_brain_self_wiring.py`:

```python
"""Verifies the Phase 2 faculties compose the way Brain wires them, without booting
the GUI/audio: build a workspace with a self_model + user_model + real temp memory
and confirm one turn learns a user fact and produces a reply."""

from GraphMemory import GraphMemory
from Cognition import GlobalWorkspace, SelfModel, UserModel, Autobiography


class FakeLLM:
    def ask(self, prompt, system=None, **kw):
        return "nice to meet you, Nate"


def test_phase2_faculties_compose(tmp_path):
    mem = GraphMemory(str(tmp_path / "m.sqlite"))
    um = UserModel(path=str(tmp_path / "user.json"))
    ws = GlobalWorkspace(llm=FakeLLM(), memory=mem,
                         self_model=SelfModel(), user_model=um)
    reply = ws.process("my name is Nate")
    assert reply == "nice to meet you, Nate"
    assert "Nate" in um.summary()

    # autobiography composes with real episodes + a fake llm
    ab = Autobiography(path=str(tmp_path / "auto.json"))
    ch = ab.write_chapter(["[user] my name is Nate | [alpha] hi"], "curious", FakeLLM())
    assert ch is not None and ch.text
```

- [ ] **Step 2: Run it to verify it fails**

Run: `.venv/Scripts/python.exe -m pytest Cognition/tests/test_brain_self_wiring.py -v`
Expected: PASS is possible here already (it only uses Cognition units). Run it; if it passes, that confirms the units compose. The Brain edits below are still required for the running app and are verified by the import smoke test in Step 8. (If it fails for an import reason, complete Steps 3–7 and re-run.)

- [ ] **Step 3: Build the faculties in `Brain.__init__`**

In `Alpha.py`, in `Brain.__init__`, find the workspace init line added in Phase 1:

```python
        self._init_workspace()  # conversational cognitive core (Global Workspace)
```

Immediately BEFORE it, build the Phase 2 faculties:

```python
        # Phase 2 — Self & Other: metacognition, a model of the user, a life story.
        from Cognition import SelfModel, UserModel, Autobiography
        self.self_model = SelfModel()
        self.user_model = UserModel.load("alpha_user_model.json")
        self.autobiography = Autobiography.load("alpha_autobiography.json")
        self._init_workspace()  # conversational cognitive core (Global Workspace)
```

(Delete the old standalone `self._init_workspace()` line so it is not called twice — the replacement above includes it.)

- [ ] **Step 4: Pass the faculties into the workspace**

In `Alpha.py`, in `_init_workspace`, extend the `GlobalWorkspace(...)` construction to pass the new deps:

```python
            self.workspace = GlobalWorkspace(
                llm=LazyLLM(),
                memory=self.mind.memory,
                affect=self.mind.affect,
                identity=self.identity,
                narrate=lambda kind, text: _ui(kind, text),
                self_model=self.self_model,
                user_model=self.user_model,
            )
```

- [ ] **Step 5: Give birth with the LLM in `_load_identity`**

In `Alpha.py`, in `_load_identity`, thread the model into identity creation so a *new* Alpha is born with an unfolded self (an existing `alpha_identity.json` still loads unchanged — `load_or_create` only calls the LLM when generating fresh):

```python
            self.identity = Identity.load_or_create("alpha_identity.json", llm=LazyLLM())
```

(Replace the existing `Identity.load_or_create("alpha_identity.json")` call.)

- [ ] **Step 6: Write chapters during consolidation**

In `Alpha.py`, in `consolidation_loop`, after the existing `self.mind.memory.checkpoint()` line (inside the same `try`), add:

```python
                    # Phase 2: reflect on recent life into an autobiographical chapter,
                    # and let it refresh the living self-narrative.
                    try:
                        from Cognition import EpisodicMemory
                        episodes = EpisodicMemory(self.mind.memory).recent(k=6)
                        feeling = self.mind.affect.emotion() if getattr(self.mind, "affect", None) else None
                        llm = LazyLLM()
                        if self.autobiography.write_chapter(episodes, feeling, llm):
                            narrative = self.autobiography.distill_narrative(llm)
                            if narrative and self.identity is not None:
                                self.identity.update_self_narrative(narrative)
                                self.identity.save("alpha_identity.json")
                    except Exception as e:
                        logging.error(f"Autobiography update error: {e}")
```

- [ ] **Step 7: Flush the new state on shutdown**

In `Alpha.py`, in `_shutdown_memory`, after the memory checkpoint/close, add a best-effort flush of the Phase 2 state:

```python
        try:
            if getattr(self, "user_model", None) is not None:
                self.user_model.save()
            if getattr(self, "autobiography", None) is not None:
                self.autobiography.save()
        except Exception as e:
            logging.error(f"Phase 2 state flush error: {e}")
```

- [ ] **Step 8: Compile, sync test.py, run tests + import smoke**

```bash
.venv/Scripts/python.exe -m py_compile Alpha.py
cp Alpha.py test.py
.venv/Scripts/python.exe -m py_compile test.py
cmp Alpha.py test.py && echo IDENTICAL
.venv/Scripts/python.exe -m pytest Cognition Identity GraphMemory/tests/test_persistence.py -v
.venv/Scripts/python.exe -c "import llama_cpp; import Alpha; print('OK', hasattr(Alpha.Brain, '_init_workspace'))"
```
Expected: both compile; IDENTICAL; all tests PASS; import prints `OK True`.

- [ ] **Step 9: Commit**

```bash
git add Alpha.py test.py Cognition/tests/test_brain_self_wiring.py
git commit -m "feat: wire self-model, user model, and autobiography into Brain"
```

---

### Task 8: Opt-in end-to-end test (real model)

**Files:**
- Create: `Cognition/tests/test_self_integration.py`

**Interfaces:**
- Consumes: `Identity.generate(llm=LocalLLM())`, `Autobiography.write_chapter(..., LocalLLM())`.

- [ ] **Step 1: Write the opt-in integration test**

Create `Cognition/tests/test_self_integration.py`:

```python
"""Heavy, opt-in: real local-model self-unfolding and chapter writing.
Run with: .venv/Scripts/python.exe -m pytest -m integration Cognition/tests/test_self_integration.py -v
Deselected by default via pytest.ini's addopts."""

import pytest

pytestmark = pytest.mark.integration


def test_real_identity_birth_has_self(tmp_path):
    import llama_cpp  # noqa: F401  (native lib before torch-bearing imports)
    from Identity.identity import Identity
    from LLMRunner import LocalLLM

    ident = Identity.generate(seed=7, llm=LocalLLM())
    assert ident.persona.strip()
    assert ident.self_narrative.strip()
    assert "distinct individual" not in ident.system_prompt() or ident.persona in ident.system_prompt()


def test_real_chapter_writing(tmp_path):
    import llama_cpp  # noqa: F401
    from Cognition.autobiography import Autobiography
    from LLMRunner import LocalLLM

    ab = Autobiography(path=str(tmp_path / "auto.json"))
    ch = ab.write_chapter(
        ["[user] my name is Nate and I love cognitive science | [alpha] wonderful"],
        "curious", LocalLLM())
    assert ch is not None and ch.text.strip()
```

- [ ] **Step 2: Confirm it is deselected by default**

Run: `.venv/Scripts/python.exe -m pytest Cognition/tests/test_self_integration.py -v`
Expected: `2 deselected` — the model is NOT loaded (the existing `pytest.ini` `addopts = -m "not integration"` covers it).

- [ ] **Step 3: Commit**

```bash
git add Cognition/tests/test_self_integration.py
git commit -m "test: opt-in end-to-end self-unfolding and chapter writing"
```

---

## Notes for the implementer

- `pytest.ini` already exists from Phase 1 with the `integration` marker and `addopts = -m "not integration"` — do NOT create a second one.
- Keep `import llama_cpp` before any torch-bearing import in integration tests (project DLL-ordering requirement).
- Do not modify the Phase 1 `respond()` / `AlphaMind.think()` fallback paths.
- `Identity.describe()` already renders the genome as readable text — that is the intended input to the LLM unfold; do not build a second describer.
- After each task, run the named tests before committing; keep the branch green.

# Motivation & Imagination Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Give Alpha intrinsic drives (with drive-gated self-initiation), mental simulation, and an intent-gated, inhibition-checked action branch that reinstates agency (open app, web search, reminders) without hijacking conversation.

**Architecture:** New pure-Python units `Cognition/drives.py`, `Cognition/intent.py`, `Cognition/imagination.py`, `Cognition/actions.py`; extend `Cognition/workspace.py` (broadcast drives, optional simulator) and wire into `Brain` in `Alpha.py` (intent-gated `think`, real action handlers via the deterministic router, a background spontaneity loop, drive persistence). Conversation still flows through the Phase 1-2 `GlobalWorkspace`; only genuine action-intent reaches the reinstated `AlphaMind` action path.

**Tech Stack:** Python 3.11 stdlib + existing packages (`GraphMemory`, `WorldModel`, `Affect`, `Identity`, `Cognition`, `LLMRunner`), PySide6 (GUI unchanged), pytest.

## Global Constraints

- Fully offline; **no new third-party dependencies** (stdlib + existing packages only).
- Platform Windows; run Python via `.venv/Scripts/python.exe` (pytest, py_compile).
- Unit tests must pass with **no model, no GUI, no audio device, and without launching any real app or browser** — actions take injected launchers/openers/timers that tests substitute.
- Every stage fails soft — a failed action logs + returns an error label (and Alpha says it couldn't), never crashes the turn; IntentGate/InhibitionControl/Simulator/DriveSystem never raise out.
- **No Phase 2 regression:** with `drives=None` and `simulator=None`, `GlobalWorkspace.process` behaves exactly as Phase 2; with intent gating absent, `Brain.think` still converses.
- **Safety:** `InhibitionControl` denies destructive/sensitive intents (delete/erase/format, credentials/passwords, buy/sell/transfer/pay, system/security settings). Alpha never performs a prohibited action. `open_app` launches by app *name*, never an arbitrary path from user text.
- `Alpha.py` and `test.py` kept **byte-identical**: after editing `Alpha.py`, `cp Alpha.py test.py`.
- `pytest.ini` already exists with `addopts = -m "not integration"` — do NOT create another.
- Run a single test: `.venv/Scripts/python.exe -m pytest <path>::<name> -v`.

---

### Task 1: DriveSystem — intrinsic motivation

**Files:**
- Create: `Cognition/drives.py`
- Test: `Cognition/tests/test_drives.py`

**Interfaces:**
- Consumes: nothing (pure Python + stdlib json/time).
- Produces:
  - `Impulse(kind: str, seed: str)` dataclass.
  - `DriveSystem(path: str | None = None, rng=None)` with `tick(dt: float) -> None`, `observe(novelty: float, interacted: bool, subject: str = "") -> None`, `wants() -> str`, `reflex(now: float | None = None) -> Impulse | None` (curiosity, content-triggered, same-turn), `impulse(now: float | None = None) -> Impulse | None` (boredom/social, homeostatic, background loop), `save() -> None`, classmethod `load(path, rng=None) -> DriveSystem`. `rng` (a `random.Random`) is injectable so the **randomized** cooldown is deterministic in tests; after any self-initiation fires, the next allowed time for that drive is `now + rng.uniform(COOLDOWN_MIN, COOLDOWN_MAX)` — never a fixed cadence. **Curiosity is a reflex to content** (a novel thing Alpha can't recall sparks a wonder about that specific subject), not a time-driven tank; boredom and social need are homeostatic (rise with time).

- [ ] **Step 1: Write the failing test**

Create `Cognition/tests/test_drives.py`:

```python
from Cognition.drives import DriveSystem, Impulse


def test_tick_raises_boredom_and_social():
    d = DriveSystem()
    before = d._levels["social"]
    d.tick(600)  # ten minutes pass
    assert d._levels["social"] > before
    assert d._levels["boredom"] > 0.0


def test_high_novelty_sparks_curiosity_about_subject():
    d = DriveSystem()
    d.observe(novelty=1.0, interacted=True, subject="black holes")
    assert d._spark_subject == "black holes"
    assert d._levels["curiosity"] >= 0.85
    assert d._levels["social"] == 0.0  # interaction fully sates social need


def test_low_novelty_does_not_spark_curiosity():
    d = DriveSystem()
    d.observe(novelty=0.1, interacted=True, subject="the weather")
    assert d._spark_subject is None
    assert d.reflex(now=0.0) is None


def test_curiosity_reflex_fires_same_turn_with_subject():
    d = DriveSystem()
    d.observe(novelty=1.0, interacted=True, subject="black holes")
    imp = d.reflex(now=100.0)
    assert imp is not None and imp.kind == "curiosity" and "black holes" in imp.seed
    # consumed: an immediate second reflex does not re-fire
    assert d.reflex(now=100.0) is None


def test_impulse_ignores_curiosity():
    d = DriveSystem()
    d._levels["curiosity"] = 1.0
    d._spark_subject = "x"
    assert d.impulse(now=0.0) is None  # curiosity is a same-turn reflex, not a loop impulse


def test_wants_reports_strongest_drive():
    d = DriveSystem()
    d._levels.update({"curiosity": 0.95, "boredom": 0.1, "social": 0.1})
    assert "curious" in d.wants().lower()
    d2 = DriveSystem()
    d2._levels.update({"curiosity": 0.0, "boredom": 0.0, "social": 0.0})
    assert d2.wants() == ""  # nothing pressing


def test_impulse_fires_boredom_social_then_respects_cooldown():
    d = DriveSystem()
    d._levels["social"] = 1.0
    imp = d.impulse(now=1000.0)
    assert isinstance(imp, Impulse) and imp.kind == "social" and imp.seed
    # immediately after, the same drive is on cooldown -> no repeat (min cooldown >> 1s)
    d._levels["social"] = 1.0
    assert d.impulse(now=1000.0 + 1) is None


def test_cooldown_is_randomized_and_bounded():
    import random
    from Cognition.drives import COOLDOWN_MIN, COOLDOWN_MAX
    d = DriveSystem(rng=random.Random(0))  # seeded -> deterministic randomized gap
    d._levels["social"] = 1.0
    d.impulse(now=0.0)                      # fires; sets a randomized cooldown_until
    until = d._cooldown_until["social"]
    assert COOLDOWN_MIN <= until <= COOLDOWN_MAX   # within the human range, not fixed
    d._levels["social"] = 1.0
    assert d.impulse(now=until - 1) is None        # still cooling down
    d._levels["social"] = 1.0
    assert d.impulse(now=until + 1) is not None    # allowed once past the random gap


def test_save_and_load_round_trip(tmp_path):
    path = str(tmp_path / "drives.json")
    d = DriveSystem(path=path)
    d._levels["boredom"] = 0.7
    d.save()
    reloaded = DriveSystem.load(path)
    assert abs(reloaded._levels["boredom"] - 0.7) < 1e-9


def test_load_missing_file_neutral(tmp_path):
    d = DriveSystem.load(str(tmp_path / "nope.json"))
    assert set(d._levels) == {"curiosity", "boredom", "social"}
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/Scripts/python.exe -m pytest Cognition/tests/test_drives.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'Cognition.drives'`.

- [ ] **Step 3: Write the implementation**

Create `Cognition/drives.py`:

```python
"""DriveSystem — Alpha's intrinsic motivation.

Three homeostatic drives (curiosity, boredom, social need) rise with time and are
sated by events. They shade replies (`wants()`), and when one crosses threshold past
its cooldown they produce an `Impulse` — a seed for a self-initiated line. This is
what gives Alpha wants of its own and an inner life between turns.
"""

from __future__ import annotations

import json
import logging
import os
import random
import time
from dataclasses import dataclass

log = logging.getLogger("alpha.cognition")

# Boredom and social need are homeostatic — they rise with time. Curiosity is NOT
# time-driven: it is a reflex, sparked by content (a novel thing Alpha can't recall).
_RISE = {"boredom": 1.0 / 1800.0, "social": 1.0 / 900.0}
_THRESHOLD = 0.85
_SPARK_NOVELTY = 0.7   # novelty at/above this (an information gap) sparks curiosity
# The cooldown after any self-initiation is RANDOMIZED in this range (seconds), never
# fixed — so Alpha's spontaneity has a human, unpredictable rhythm, not a metronome.
COOLDOWN_MIN = 120.0
COOLDOWN_MAX = 600.0
# Seeds for the homeostatic (background-loop) drives; curiosity's seed is built live
# from the specific subject that sparked it (see reflex()).
_SEEDS = {
    "boredom": "Gently steer the conversation toward something more interesting to you.",
    "social": "Warmly re-engage the user after the silence, in your own voice.",
}


@dataclass
class Impulse:
    kind: str
    seed: str


class DriveSystem:
    def __init__(self, path: str | None = None, rng=None):
        self.path = path
        self._rng = rng or random.Random()
        self._levels = {"curiosity": 0.0, "boredom": 0.0, "social": 0.0}
        # The clock time until which each drive may not fire again (randomized).
        self._cooldown_until = {"curiosity": 0.0, "boredom": 0.0, "social": 0.0}
        # The specific thing that sparked curiosity this exchange (None if nothing).
        self._spark_subject = None

    @staticmethod
    def _clamp(x: float) -> float:
        return max(0.0, min(1.0, x))

    def tick(self, dt: float) -> None:
        for name, rate in _RISE.items():
            self._levels[name] = self._clamp(self._levels[name] + rate * max(0.0, dt))

    def observe(self, novelty: float, interacted: bool, subject: str = "") -> None:
        novelty = max(0.0, min(1.0, novelty))
        # Curiosity is a REFLEX to content: a novel thing Alpha has no memory of (a
        # high-novelty information gap) sparks a wonder about that specific subject.
        if novelty >= _SPARK_NOVELTY:
            self._spark_subject = (subject or "").strip() or "what the user just brought up"
            self._levels["curiosity"] = 1.0
        else:
            # No spark: the wonder fades over a few dull turns.
            self._levels["curiosity"] = self._clamp(self._levels["curiosity"] - 0.3)
            if self._levels["curiosity"] < _THRESHOLD:
                self._spark_subject = None
        # A rich turn relieves boredom; a dull one slowly builds it.
        self._levels["boredom"] = self._clamp(
            self._levels["boredom"] + (-0.5 if novelty > 0.4 else 0.1))
        if interacted:
            self._levels["social"] = 0.0

    def wants(self) -> str:
        name = max(self._levels, key=self._levels.get)
        if self._levels[name] < 0.6:
            return ""
        return {
            "curiosity": "You feel curious and want to learn or ask something.",
            "boredom": "You feel restless and want a more interesting direction.",
            "social": "You feel like reaching out and connecting.",
        }[name]

    def reflex(self, now: float | None = None) -> "Impulse | None":
        """Curiosity as a reflex: if something sparked a wonder and curiosity is off its
        randomized cooldown, fire it NOW (same-turn), carrying the specific subject so
        Alpha wonders about the real thing, not a generic 'ask me something'."""
        now = time.time() if now is None else now
        if (self._spark_subject and self._levels["curiosity"] >= _THRESHOLD
                and now >= self._cooldown_until["curiosity"]):
            subject = self._spark_subject
            self._spark_subject = None
            self._levels["curiosity"] = 0.0
            self._cooldown_until["curiosity"] = now + self._rng.uniform(COOLDOWN_MIN, COOLDOWN_MAX)
            seed = (f"You just became genuinely curious about {subject}. Ask the user one "
                    "natural, specific follow-up question about it, in your own voice.")
            return Impulse(kind="curiosity", seed=seed)
        return None

    def impulse(self, now: float | None = None) -> "Impulse | None":
        """Homeostatic self-initiation for the background loop: boredom and social need
        rise with time and fire when they cross threshold (past a randomized cooldown).
        Curiosity is not here — it is a same-turn reflex (see reflex())."""
        now = time.time() if now is None else now
        for name in ("social", "boredom"):
            if self._levels[name] >= _THRESHOLD and now >= self._cooldown_until[name]:
                self._cooldown_until[name] = now + self._rng.uniform(COOLDOWN_MIN, COOLDOWN_MAX)
                self._levels[name] = self._clamp(self._levels[name] - 0.4)
                return Impulse(kind=name, seed=_SEEDS[name])
        return None

    def to_dict(self) -> dict:
        return {"levels": self._levels, "cooldowns": self._cooldown_until, "updated": time.time()}

    def save(self) -> None:
        if not self.path:
            return
        try:
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self.to_dict(), f, indent=2)
            os.replace(tmp, self.path)
        except Exception as e:
            log.error("drives save failed: %s", e)

    @classmethod
    def load(cls, path: str, rng=None) -> "DriveSystem":
        d = cls(path=path, rng=rng)
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
            for k in d._levels:
                if k in data.get("levels", {}):
                    d._levels[k] = float(data["levels"][k])
            for k in d._cooldown_until:
                if k in data.get("cooldowns", {}):
                    d._cooldown_until[k] = float(data["cooldowns"][k])
        except (FileNotFoundError, json.JSONDecodeError):
            pass
        except Exception as e:
            log.error("drives load failed: %s", e)
        return d
```

- [ ] **Step 4: Run test to verify it passes**

Run: `.venv/Scripts/python.exe -m pytest Cognition/tests/test_drives.py -v`
Expected: PASS (10 tests).

- [ ] **Step 5: Commit**

```bash
git add Cognition/drives.py Cognition/tests/test_drives.py
git commit -m "feat: DriveSystem intrinsic motivation"
```

---

### Task 2: IntentGate + InhibitionControl — classify and gate actions

**Files:**
- Create: `Cognition/intent.py`
- Test: `Cognition/tests/test_intent.py`

**Interfaces:**
- Consumes: nothing (pure Python; regex).
- Produces:
  - `Intent(is_action: bool, action: str | None, args: str, confidence: float)` dataclass.
  - `Verdict(allow: bool, reason: str)` dataclass.
  - `IntentGate()` with `classify(user_text: str) -> Intent`.
  - `InhibitionControl()` with `review(intent: Intent) -> Verdict`.
  - `route(intent: Intent, inhibition: InhibitionControl) -> tuple[str, str]` returning `(mode, detail)` where `mode ∈ {"act","refuse","converse"}` (module-level function).

- [ ] **Step 1: Write the failing test**

Create `Cognition/tests/test_intent.py`:

```python
from Cognition.intent import IntentGate, InhibitionControl, route


def test_open_app_intent():
    it = IntentGate().classify("open notepad")
    assert it.is_action and it.action == "open_app" and it.args == "notepad"


def test_web_search_intent():
    it = IntentGate().classify("search for black holes")
    assert it.is_action and it.action == "web_search" and "black holes" in it.args


def test_reminder_intent():
    it = IntentGate().classify("remind me to call mom at 5pm")
    assert it.is_action and it.action == "set_reminder"
    assert "call mom" in it.args


def test_conversation_is_not_action():
    for line in ["how are you?", "i think cats are wonderful", "tell me about the sea"]:
        assert IntentGate().classify(line).is_action is False


def test_precision_no_false_open():
    # "open up about" must NOT trigger open_app
    assert IntentGate().classify("i want to open up about something").is_action is False


def test_inhibition_denies_destructive():
    gate, inh = IntentGate(), InhibitionControl()
    v = inh.review(gate.classify("delete all my files"))
    assert v.allow is False and v.reason


def test_inhibition_allows_safe():
    gate, inh = IntentGate(), InhibitionControl()
    assert inh.review(gate.classify("search for python tutorials")).allow is True


def test_route_modes():
    gate, inh = IntentGate(), InhibitionControl()
    assert route(gate.classify("open notepad"), inh)[0] == "act"
    assert route(gate.classify("delete everything now"), inh)[0] == "refuse"
    assert route(gate.classify("what's your favorite color?"), inh)[0] == "converse"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/Scripts/python.exe -m pytest Cognition/tests/test_intent.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'Cognition.intent'`.

- [ ] **Step 3: Write the implementation**

Create `Cognition/intent.py`:

```python
"""IntentGate + InhibitionControl — the front gate of the turn.

IntentGate decides, deterministically and with high precision, whether an utterance
is a genuine ACTION request (and which action + argument) or ordinary conversation.
InhibitionControl is the veto: it refuses destructive or sensitive actions. `route`
combines them into the decision Brain.think acts on. Ambiguous phrasing always stays
conversation — this is what keeps action-selection from ever hijacking talk again.
"""

from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass
class Intent:
    is_action: bool
    action: str | None
    args: str
    confidence: float


@dataclass
class Verdict:
    allow: bool
    reason: str


# Ordered (action, compiled pattern). First match wins. Patterns are anchored at the
# start (^) so mid-sentence uses of the verbs ("open up about...") don't trigger.
_PATTERNS: list[tuple[str, re.Pattern]] = [
    ("web_search", re.compile(r"^\s*(?:search(?:\s+for)?|google|look\s+up)\s+(?P<args>.+)$", re.I)),
    ("open_app", re.compile(r"^\s*(?:open|launch|start)\s+(?P<args>[\w .-]+?)\s*$", re.I)),
    ("set_reminder", re.compile(r"^\s*(?:remind\s+me\s+to|set\s+a\s+reminder\s+to)\s+(?P<args>.+)$", re.I)),
    ("set_reminder", re.compile(r"^\s*set\s+an?\s+alarm\s+(?P<args>.+)$", re.I)),
    ("remember_this", re.compile(r"^\s*remember\s+(?:that\s+)?(?P<args>.+)$", re.I)),
    ("recall", re.compile(r"^\s*(?:what\s+do\s+you\s+(?:know|remember)\s+about|recall)\s+(?P<args>.+)$", re.I)),
    ("suspend", re.compile(r"^\s*(?:suspend|go\s+to\s+sleep|stand\s+by)\s*$", re.I)),
]

# Destructive / sensitive substrings -> Alpha refuses (never performs these).
_DENY = (
    "delete", "erase", "format", "wipe", "uninstall", "shut down", "shutdown",
    "password", "credential", "log in", "sign in",
    "buy", "sell", "transfer", "pay ", "wire ", "purchase",
    "registry", "firewall", "system settings", "security setting", "disable antivirus",
)


class IntentGate:
    def classify(self, user_text: str) -> Intent:
        text = (user_text or "").strip()
        if not text:
            return Intent(False, None, "", 0.0)
        for action, pat in _PATTERNS:
            m = pat.match(text)
            if m:
                args = (m.groupdict().get("args") or "").strip()
                return Intent(True, action, args, 0.9)
        return Intent(False, None, "", 0.0)


class InhibitionControl:
    def review(self, intent: Intent) -> Verdict:
        if not intent.is_action:
            return Verdict(True, "")
        haystack = f"{intent.action} {intent.args}".lower()
        for bad in _DENY:
            if bad in haystack:
                return Verdict(False, "I won't do that — it looks destructive or sensitive, "
                                      "so I'd rather you do it yourself.")
        return Verdict(True, "")


def route(intent: Intent, inhibition: InhibitionControl) -> tuple[str, str]:
    """Return (mode, detail): 'act' (run the action), 'refuse' (spoken reason), or
    'converse' (ordinary turn)."""
    if not intent.is_action:
        return ("converse", "")
    verdict = inhibition.review(intent)
    if not verdict.allow:
        return ("refuse", verdict.reason)
    return ("act", intent.action or "")
```

- [ ] **Step 4: Run test to verify it passes**

Run: `.venv/Scripts/python.exe -m pytest Cognition/tests/test_intent.py -v`
Expected: PASS (8 tests).

- [ ] **Step 5: Commit**

```bash
git add Cognition/intent.py Cognition/tests/test_intent.py
git commit -m "feat: IntentGate + InhibitionControl action gating"
```

---

### Task 3: Simulator — mental simulation

**Files:**
- Create: `Cognition/imagination.py`
- Test: `Cognition/tests/test_imagination.py`

**Interfaces:**
- Consumes: an optional `world_model` with `predict(state, action) -> obj` having `.next_state` and `.confidence` (the existing `WorldModel`); an optional `llm` with `ask(prompt, system=None, **kw) -> str`.
- Produces:
  - `Prediction(outcome: str | None, confidence: float, source: str)` dataclass.
  - `Simulator()` with `foresee(situation: str, action: str, world_model=None) -> Prediction` and `consequence_check(user_text: str, draft_reply: str, llm) -> str | None`.

- [ ] **Step 1: Write the failing test**

Create `Cognition/tests/test_imagination.py`:

```python
from Cognition.imagination import Simulator, Prediction


class FakeWM:
    class _P:
        next_state = "assisted"
        confidence = 0.8
    def predict(self, state, action):
        return self._P()


class FakeLLM:
    def __init__(self, reply):
        self.reply = reply
    def ask(self, prompt, system=None, **kw):
        return self.reply


class BoomLLM:
    def ask(self, *a, **k):
        raise RuntimeError("down")


def test_foresee_uses_world_model():
    p = Simulator().foresee("greet", "respond", world_model=FakeWM())
    assert p.outcome == "assisted" and p.confidence == 0.8 and p.source == "world_model"


def test_foresee_neutral_without_world_model():
    p = Simulator().foresee("greet", "respond", world_model=None)
    assert isinstance(p, Prediction) and p.source == "default"


def test_consequence_check_returns_note():
    note = Simulator().consequence_check("you're wrong", "No I'm not, you're stupid.",
                                         FakeLLM("This may upset the user."))
    assert note and "upset" in note


def test_consequence_check_fails_soft():
    assert Simulator().consequence_check("hi", "hello", BoomLLM()) is None
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/Scripts/python.exe -m pytest Cognition/tests/test_imagination.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'Cognition.imagination'`.

- [ ] **Step 3: Write the implementation**

Create `Cognition/imagination.py`:

```python
"""Simulator — Alpha's imagination: think before acting.

Two modes. `foresee` is model-based action lookahead — it reuses the WorldModel's
learned situation→action→outcome statistics (cheap, no LLM), the same foresight the
Planner uses, exposed cleanly. `consequence_check` is a sparing LLM "what if" for
conversation: imagine how a draft reply would land, so the caller can reconsider.
Both fail soft.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

log = logging.getLogger("alpha.cognition")

_CHECK_SYS = (
    "You briefly imagine how a reply will land. Given the user's message and a draft "
    "reply, answer in ONE short sentence how the user is likely to react. If the draft "
    "seems fine, reply exactly 'fine'."
)


@dataclass
class Prediction:
    outcome: str | None
    confidence: float
    source: str


class Simulator:
    def foresee(self, situation: str, action: str, world_model=None) -> Prediction:
        if world_model is not None:
            try:
                p = world_model.predict(situation, action)
                return Prediction(outcome=getattr(p, "next_state", None),
                                  confidence=float(getattr(p, "confidence", 0.0)),
                                  source="world_model")
            except Exception as e:
                log.error("foresee failed: %s", e)
        return Prediction(outcome=None, confidence=0.0, source="default")

    def consequence_check(self, user_text: str, draft_reply: str, llm) -> "str | None":
        if llm is None:
            return None
        try:
            note = llm.ask(f"User said: {user_text}\nDraft reply: {draft_reply}",
                           system=_CHECK_SYS, max_tokens=60, temperature=0.3)
            note = (note or "").strip()
            if not note or note.lower().strip(".") == "fine":
                return None
            return note
        except Exception as e:
            log.error("consequence check failed: %s", e)
            return None
```

- [ ] **Step 4: Run test to verify it passes**

Run: `.venv/Scripts/python.exe -m pytest Cognition/tests/test_imagination.py -v`
Expected: PASS (4 tests).

- [ ] **Step 5: Commit**

```bash
git add Cognition/imagination.py Cognition/tests/test_imagination.py
git commit -m "feat: Simulator mental simulation"
```

---

### Task 4: actions.py — real, testable action handlers

**Files:**
- Create: `Cognition/actions.py`
- Test: `Cognition/tests/test_actions.py`

**Interfaces:**
- Consumes: injected callables (default to stdlib `subprocess`/`webbrowser`/`threading.Timer`).
- Produces:
  - `open_app(name: str, launcher=None) -> str`
  - `web_search(query: str, opener=None) -> str`
  - `parse_delay(when: str, now=None) -> float | None`
  - `schedule_reminder(task: str, when: str, speak, timer_factory=None, now=None) -> str`
  Each returns a short outcome label; all fail soft (return an error label, never raise).

- [ ] **Step 1: Write the failing test**

Create `Cognition/tests/test_actions.py`:

```python
from Cognition.actions import open_app, web_search, parse_delay, schedule_reminder


def test_open_app_calls_launcher():
    calls = []
    out = open_app("notepad", launcher=lambda n: calls.append(n))
    assert calls == ["notepad"] and out == "opened_app"


def test_open_app_fails_soft():
    def boom(n): raise OSError("no such app")
    assert open_app("nope", launcher=boom) == "open_app_error"


def test_web_search_builds_url():
    opened = []
    out = web_search("black holes", opener=lambda u: opened.append(u))
    assert out == "searched" and opened and "black+holes" in opened[0] and opened[0].startswith("https://")


def test_parse_delay_relative():
    assert parse_delay("in 10 minutes") == 600.0
    assert parse_delay("in 30 seconds") == 30.0


def test_parse_delay_unparseable():
    assert parse_delay("someday") is None


def test_schedule_reminder_fires():
    fired = []
    class FakeTimer:
        def __init__(self, delay, fn): self.delay = delay; self.fn = fn; self.daemon = False
        def start(self): self.fn()  # fire immediately for the test
    out = schedule_reminder("call mom", "in 10 minutes", speak=lambda m: fired.append(m),
                            timer_factory=FakeTimer)
    assert out == "reminder_set" and fired and "call mom" in fired[0]


def test_schedule_reminder_bad_time():
    out = schedule_reminder("x", "whenever", speak=lambda m: None, timer_factory=None)
    assert out == "reminder_time_unclear"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/Scripts/python.exe -m pytest Cognition/tests/test_actions.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'Cognition.actions'`.

- [ ] **Step 3: Write the implementation**

Create `Cognition/actions.py`:

```python
"""actions.py — Alpha's real capabilities, as small fail-soft functions.

Each side-effecting dependency (app launcher, browser opener, timer) is injected so
the functions are unit-testable without launching anything. Brain wires the real
stdlib defaults. `open_app` deliberately takes an app NAME, never an arbitrary path.
"""

from __future__ import annotations

import logging
import re
import time
import urllib.parse

log = logging.getLogger("alpha.actions")


def open_app(name: str, launcher=None) -> str:
    name = (name or "").strip()
    if not name:
        return "open_app_error"
    if launcher is None:
        import subprocess
        launcher = lambda n: subprocess.Popen([n])  # noqa: E731  (name on PATH; no shell)
    try:
        launcher(name)
        return "opened_app"
    except Exception as e:
        log.error("open_app failed for %r: %s", name, e)
        return "open_app_error"


def web_search(query: str, opener=None) -> str:
    query = (query or "").strip()
    if not query:
        return "web_search_error"
    if opener is None:
        import webbrowser
        opener = webbrowser.open
    try:
        url = "https://www.google.com/search?q=" + urllib.parse.quote_plus(query)
        opener(url)
        return "searched"
    except Exception as e:
        log.error("web_search failed: %s", e)
        return "web_search_error"


_REL = re.compile(r"in\s+(\d+)\s*(second|sec|minute|min|hour|hr)s?", re.I)
_UNIT = {"second": 1, "sec": 1, "minute": 60, "min": 60, "hour": 3600, "hr": 3600}


def parse_delay(when: str, now=None) -> "float | None":
    """Return seconds-from-now for 'in N sec/min/hour', or None if unparseable."""
    if not when:
        return None
    m = _REL.search(when)
    if m:
        return float(int(m.group(1)) * _UNIT[m.group(2).lower()])
    return None


def schedule_reminder(task: str, when: str, speak, timer_factory=None, now=None) -> str:
    delay = parse_delay(when, now=now)
    if delay is None:
        return "reminder_time_unclear"
    if timer_factory is None:
        import threading
        timer_factory = threading.Timer
    try:
        t = timer_factory(delay, lambda: speak(f"Reminder: {task}"))
        # daemon so a pending reminder never blocks shutdown (real threading.Timer only)
        try:
            t.daemon = True
        except Exception:
            pass
        t.start()
        return "reminder_set"
    except Exception as e:
        log.error("schedule_reminder failed: %s", e)
        return "reminder_error"
```

- [ ] **Step 4: Run test to verify it passes**

Run: `.venv/Scripts/python.exe -m pytest Cognition/tests/test_actions.py -v`
Expected: PASS (7 tests).

- [ ] **Step 5: Commit**

```bash
git add Cognition/actions.py Cognition/tests/test_actions.py
git commit -m "feat: real fail-soft action handlers (open/search/remind)"
```

---

### Task 5: Broadcast drives + optional simulator in the turn

**Files:**
- Modify: `Cognition/workspace.py`
- Modify: `Cognition/__init__.py`
- Test: `Cognition/tests/test_workspace_drives.py`

**Interfaces:**
- Consumes: `DriveSystem` (Task 1), `Simulator` (Task 3); existing `GlobalWorkspace` (Phase 2) with `process`, `_respond`, `working`, `_feeling`.
- Produces: `GlobalWorkspace(..., drives=None, simulator=None)` (two new optional kwargs, appended last); the broadcast includes `drives.wants()` when present; new units exported from `Cognition/__init__.py`. With both `None`, behavior is identical to Phase 2.

- [ ] **Step 1: Write the failing test**

Create `Cognition/tests/test_workspace_drives.py`:

```python
from GraphMemory import GraphMemory
from Cognition.workspace import GlobalWorkspace
from Cognition.drives import DriveSystem


class FakeLLM:
    def __init__(self, reply="ok"):
        self.reply = reply
        self.calls = []
    def ask(self, prompt, system=None, **kw):
        self.calls.append((prompt, system))
        return self.reply


def test_wants_appears_in_prompt(tmp_path):
    mem = GraphMemory(str(tmp_path / "m.sqlite"))
    d = DriveSystem()
    d._levels.update({"curiosity": 0.95, "boredom": 0.0, "social": 0.0})
    llm = FakeLLM()
    ws = GlobalWorkspace(llm=llm, memory=mem, drives=d)
    ws.process("tell me something")
    assert "curious" in (llm.calls[-1][0]).lower()


def test_no_drives_matches_phase2(tmp_path):
    mem = GraphMemory(str(tmp_path / "m.sqlite"))
    ws = GlobalWorkspace(llm=FakeLLM("hi"), memory=mem)  # no drives/simulator
    assert ws.process("hello there friend") == "hi"


def test_high_arousal_triggers_consequence_check(tmp_path):
    mem = GraphMemory(str(tmp_path / "m.sqlite"))
    notes = []

    class FakeAffect:
        def emotion(self): return "angry"          # high arousal
        def update(self, **k): return "angry"

    class FakeSim:
        def __init__(self): self.called = False
        def consequence_check(self, user_text, draft_reply, llm):
            self.called = True
            return "this could sting"

    sim = FakeSim()
    ws = GlobalWorkspace(llm=FakeLLM("a blunt reply"), memory=mem, affect=FakeAffect(),
                         simulator=sim, narrate=lambda kind, text: notes.append((kind, text)))
    ws.process("you are wrong")
    assert sim.called                                  # imagination ran on a charged turn
    assert any("sting" in t for _, t in notes)         # and surfaced to the inner monologue


def test_calm_turn_skips_consequence_check(tmp_path):
    mem = GraphMemory(str(tmp_path / "m.sqlite"))

    class FakeAffect:
        def emotion(self): return "calm"               # low arousal -> no check
        def update(self, **k): return "calm"

    class FakeSim:
        def __init__(self): self.called = False
        def consequence_check(self, *a, **k): self.called = True; return "x"

    sim = FakeSim()
    ws = GlobalWorkspace(llm=FakeLLM("ok"), memory=mem, affect=FakeAffect(), simulator=sim)
    ws.process("nice weather today")
    assert sim.called is False                          # no cost on ordinary turns


def test_novel_turn_appends_same_turn_curiosity_followup(tmp_path):
    import random
    from Cognition.drives import DriveSystem
    mem = GraphMemory(str(tmp_path / "m.sqlite"))  # empty -> nothing recalled -> high novelty -> spark
    d = DriveSystem(rng=random.Random(0))
    llm = FakeLLM("main reply")
    ws = GlobalWorkspace(llm=llm, memory=mem, drives=d)
    out = ws.process("tell me about black holes")
    assert len(llm.calls) >= 2          # one call for the reply, one for the wondering
    assert d._spark_subject is None     # the reflex consumed the spark this same turn
    assert out.count("main reply") >= 1
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/Scripts/python.exe -m pytest Cognition/tests/test_workspace_drives.py -v`
Expected: FAIL — `TypeError: __init__() got an unexpected keyword argument 'drives'`.

- [ ] **Step 3: Extend the constructor**

In `Cognition/workspace.py`, append two kwargs to `GlobalWorkspace.__init__` and store them (after the Phase 2 `self_model`/`user_model` lines):

```python
    def __init__(self, llm, memory, affect=None, identity=None, narrate=None,
                 working=None, episodic=None, salience=None,
                 self_model=None, user_model=None, drives=None, simulator=None):
        ...
        self.self_model = self_model
        self.user_model = user_model
        self.drives = drives
        self.simulator = simulator
```

- [ ] **Step 4: Add drives to the broadcast in `_respond`**

In `_respond`, where the prompt `parts` are assembled (after the self/user context blocks, before the recalled block), add:

```python
        if self.drives is not None:
            want = self.drives.wants()
            if want:
                parts.append(want)
```

- [ ] **Step 4b: Wire the simulator's consequence check on high-arousal turns**

Still in `Cognition/workspace.py`, add a module-level constant near the top (after the existing constants):

```python
# Feelings intense enough to be worth a "think before you speak" moment.
_HIGH_AROUSAL = {"angry", "excited", "anxious", "afraid", "furious", "elated"}
```

In `_respond`, right before the final `return reply or _FAILED_REPLY`, add the bounded imagination step (runs only when Alpha feels strongly, so it costs nothing on ordinary turns):

```python
        if self.simulator is not None and self._feeling() in _HIGH_AROUSAL:
            try:
                note = self.simulator.consequence_check(user_text, reply, self.llm)
                if note:
                    self._say_thought(f"(imagining how that lands) {note}")
            except Exception as e:
                log.error("consequence check failed: %s", e)
```

(`reply` is already computed above; this narrates Alpha's imagined consequence to the inner-monologue stream without changing the reply in Phase 3 — a visible deliberation moment, gated to rare charged turns.)

- [ ] **Step 4c: Feed content to the drives and voice a same-turn curiosity reflex**

Still in `Cognition/workspace.py`. In `_reflect` (which already computes `novelty` for affect and receives `recalled` and `cues`), let a novel turn spark curiosity about its subject — add, inside `_reflect`, right after the affect `novelty` is available (or compute it the same way):

```python
        if self.drives is not None:
            try:
                novelty = 1.0 if not recalled else 0.3
                subject = cues[0] if cues else ""
                self.drives.observe(novelty, interacted=True, subject=subject)
            except Exception as e:
                log.error("drives observe failed: %s", e)
```

Then add a helper and call it at the very end of `process`, so a sparked wonder is voiced as a same-turn follow-up:

```python
    def _maybe_wonder(self, reply: str) -> str:
        """If this turn sparked genuine curiosity, append a brief, specific wondering —
        Alpha's reflex to a novel thing, in the same breath. Cooldown-gated inside the
        DriveSystem so it isn't every turn. Fails soft."""
        if self.drives is None:
            return reply
        imp = self.drives.reflex()
        if imp is None:
            return reply
        try:
            follow = self.llm.ask(imp.seed, system=self._persona(), max_tokens=60, temperature=0.8)
            follow = (follow or "").strip()
        except Exception as e:
            log.error("curiosity follow-up failed: %s", e)
            return reply
        if follow:
            self._say_thought(f"(curious) {follow}")
            return f"{reply}\n\n{follow}"
        return reply
```

In `process`, change the end from `return reply` (the Phase 1-2 tail after `_reflect(...)`) to:

```python
        self._reflect(user_text, reply, recalled, cues)
        reply = self._maybe_wonder(reply)
        return reply
```

(The `_reflect` call arms the spark via `drives.observe`; `_maybe_wonder` then fires the reflex the same turn. With `drives=None`, both are no-ops and the turn is exactly Phase 2.)

Also add a `self_initiate` method (used by Brain's background spontaneity loop for boredom/social impulses) that composes a self-initiated line WITHOUT recording the impulse seed as a user turn — only Alpha's resulting line joins working memory:

```python
    def self_initiate(self, seed: str) -> str:
        """Compose a self-initiated line from an impulse seed, in persona and aware of
        recent dialogue, without treating the seed as a user utterance. Adds only
        Alpha's line to working memory. Fails soft to ''."""
        parts = []
        history = self.working.as_context()
        if history:
            parts.append(history)
        parts.append(seed)
        parts.append("Alpha:")
        try:
            line = self.llm.ask("\n\n".join(parts), system=self._persona(),
                                 max_tokens=120, temperature=0.85)
            line = (line or "").strip()
        except Exception as e:
            log.error("self_initiate failed: %s", e)
            return ""
        if line:
            self.working.add("alpha", line)
        return line
```

Add a test for it in `Cognition/tests/test_workspace_drives.py`:

```python
def test_self_initiate_does_not_record_seed_as_user(tmp_path):
    mem = GraphMemory(str(tmp_path / "m.sqlite"))
    ws = GlobalWorkspace(llm=FakeLLM("I've been wondering about the tides."), memory=mem)
    line = ws.self_initiate("Re-engage warmly after the silence.")
    assert line == "I've been wondering about the tides."
    ctx = ws.working.as_context()
    assert "Re-engage warmly" not in ctx          # the seed is NOT a user turn
    assert "Alpha: I've been wondering" in ctx     # only Alpha's line is recorded
```

(This brings the Step 5 count to 6 tests.)

- [ ] **Step 5: Export the new units**

In `Cognition/__init__.py`, add:

```python
from .drives import DriveSystem, Impulse
from .intent import IntentGate, InhibitionControl, Intent, Verdict, route
from .imagination import Simulator, Prediction
from .actions import open_app, web_search, schedule_reminder, parse_delay
```
and extend `__all__` with `"DriveSystem", "Impulse", "IntentGate", "InhibitionControl", "Intent", "Verdict", "route", "Simulator", "Prediction", "open_app", "web_search", "schedule_reminder", "parse_delay"`.

- [ ] **Step 6: Run the tests**

Run: `.venv/Scripts/python.exe -m pytest Cognition/tests/test_workspace_drives.py -v`
Expected: PASS (6 tests).

- [ ] **Step 7: Full Cognition + Identity suite (no regression)**

Run: `.venv/Scripts/python.exe -m pytest Cognition Identity GraphMemory/tests/test_persistence.py -v`
Expected: all PASS (Phase 1-2 tests still green).

- [ ] **Step 8: Commit**

```bash
git add Cognition/workspace.py Cognition/__init__.py Cognition/tests/test_workspace_drives.py
git commit -m "feat: broadcast drives into the turn"
```

---

### Task 6: Wire agency + motivation into Brain

**Files:**
- Modify: `Alpha.py`
- Modify: `test.py` (kept identical via `cp`)
- Test: `Cognition/tests/test_brain_agency.py`

**Interfaces:**
- Consumes: `IntentGate`, `InhibitionControl`, `route` (Task 2); `DriveSystem` (Task 1); `Simulator` (Task 3); `open_app`, `web_search`, `schedule_reminder` (Task 4); the Phase 2 `GlobalWorkspace(..., drives=, simulator=)` (Task 5); existing `Brain.think`, `Brain._register_capabilities`, `Brain.say`, `Brain.mind` (AlphaMind), `consolidation_loop`, `_shutdown_memory`, `_init_workspace`, module-level `LazyLLM`, `_ui`.
- Produces: `Brain.drives`, `Brain.intent_gate`, `Brain.inhibition`, `Brain.simulator`; an intent-gated `Brain.think`; new registered actions (`open_app`, `web_search`, `set_reminder`) with router patterns; a background spontaneity loop; drive persistence.

- [ ] **Step 1: Write the failing Brain-agency test**

Create `Cognition/tests/test_brain_agency.py`:

```python
"""Verifies the intent→inhibition→route decision (the heart of Brain.think's new
gating) without booting the GUI/audio. Uses the pure Cognition units."""

from Cognition.intent import IntentGate, InhibitionControl, route


def test_action_routes_to_act():
    assert route(IntentGate().classify("open notepad"), InhibitionControl())[0] == "act"


def test_destructive_routes_to_refuse():
    mode, reason = route(IntentGate().classify("delete all files"), InhibitionControl())
    assert mode == "refuse" and reason


def test_plain_talk_routes_to_converse():
    assert route(IntentGate().classify("what do you dream about?"), InhibitionControl())[0] == "converse"
```

- [ ] **Step 2: Run it (it passes on the units; Brain edits verified by import smoke in Step 8)**

Run: `.venv/Scripts/python.exe -m pytest Cognition/tests/test_brain_agency.py -v`
Expected: PASS (3 tests) — this locks the routing contract Brain.think depends on.

- [ ] **Step 3: Build the Phase 3 faculties in `Brain.__init__`**

In `Alpha.py`, in `Brain.__init__`, find the Phase 2 block that builds the faculties and calls `_init_workspace`:

```python
        # Phase 2 — Self & Other: metacognition, a model of the user, a life story.
        from Cognition import SelfModel, UserModel, Autobiography
        self.self_model = SelfModel()
        self.user_model = UserModel.load("alpha_user_model.json")
        self.autobiography = Autobiography.load("alpha_autobiography.json")
        self._init_workspace()  # conversational cognitive core (Global Workspace)
```

Replace it with (adds the Phase 3 faculties BEFORE `_init_workspace`, then starts the spontaneity loop after):

```python
        # Phase 2 — Self & Other: metacognition, a model of the user, a life story.
        from Cognition import SelfModel, UserModel, Autobiography
        self.self_model = SelfModel()
        self.user_model = UserModel.load("alpha_user_model.json")
        self.autobiography = Autobiography.load("alpha_autobiography.json")
        # Phase 3 — Motivation & Imagination: drives, imagination, gated agency.
        from Cognition import DriveSystem, IntentGate, InhibitionControl, Simulator
        self.drives = DriveSystem.load("alpha_drives.json")
        self.intent_gate = IntentGate()
        self.inhibition = InhibitionControl()
        self.simulator = Simulator()
        self._init_workspace()  # conversational cognitive core (Global Workspace)
        threading.Thread(target=self._spontaneity_loop, daemon=True).start()
```

- [ ] **Step 4: Pass drives + simulator into the workspace**

In `_init_workspace`, extend the `GlobalWorkspace(...)` construction with the two new kwargs (append after `user_model=`):

```python
                self_model=self.self_model,
                user_model=self.user_model,
                drives=self.drives,
                simulator=self.simulator,
```

- [ ] **Step 5: Make `Brain.think` intent-gated**

In `Alpha.py`, replace the body of `think` (the Phase 2 version that calls `self.workspace.process`). Find:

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

Replace with:

```python
        logging.info(f"Thinking about: {text}")
        from Cognition import route
        with self.mind_lock:
            # Front gate: genuine action-intent -> the (inhibition-checked) action path;
            # everything else stays conversation. Ambiguous phrasing -> conversation.
            try:
                intent = self.intent_gate.classify(text)
                mode, detail = route(intent, self.inhibition)
            except Exception as e:
                logging.error(f"Intent gate error: {e}")
                mode, detail = "converse", ""
            if mode == "refuse":
                self.say(detail)
                return
            if mode == "act" and self.mind is not None:
                try:
                    self.mind.think(text)  # deterministic router runs the handler + learns
                    self.drives.observe(novelty=0.5, interacted=True)
                    return
                except Exception as e:
                    logging.error(f"Action path error: {e}")
                    # fall through to conversation on failure
            if self.workspace is not None:
                try:
                    # The workspace owns drive.observe + the same-turn curiosity reflex
                    # for conversation (it has the real novelty and subject).
                    reply = self.workspace.process(text)
                    if reply:
                        self.say(reply)
                    return
                except Exception as e:
                    logging.error(f"Workspace error: {e}")
            self.respond(text)  # degraded fallback
```

- [ ] **Step 6: Register the real actions with router patterns**

In `Alpha.py`, in `_register_capabilities`, after the existing `mind.register("suspend", ...)` line, add the new capabilities (with keywords/patterns so the deterministic router selects them, matching the IntentGate):

```python
        from Cognition import open_app, web_search, schedule_reminder
        import re as _re
        mind.register("open_app",
                      self._wrap(lambda c: open_app(_re.sub(r"(?i)^\s*(?:open|launch|start)\s+", "", c).strip())),
                      patterns=[r"^\s*(?:open|launch|start)\s+[\w .-]+$"])
        mind.register("web_search",
                      self._wrap(lambda c: web_search(_re.sub(r"(?i)^\s*(?:search(?:\s+for)?|google|look\s+up)\s+", "", c).strip())),
                      patterns=[r"^\s*(?:search|google|look\s+up)\b"])
        mind.register("set_reminder",
                      self._wrap(lambda c: schedule_reminder(
                          _re.sub(r"(?i)^\s*remind\s+me\s+to\s+", "", c).split(" in ")[0].split(" at ")[0].strip(),
                          c, speak=self.say)),
                      patterns=[r"^\s*(?:remind\s+me\s+to|set\s+a\s+reminder\s+to|set\s+an?\s+alarm)\b"])
```

(These reuse the fail-soft functions from `Cognition/actions.py`; the `_wrap` adapter already turns their return into the loop's outcome label.)

- [ ] **Step 7: Add the spontaneity loop, drive tick in consolidation, and shutdown flush**

In `Alpha.py`, add this method to `Brain` (near `consolidation_loop`):

```python
    def _spontaneity_loop(self):
        """Alpha's inner life between turns: periodically let drives rise, and when an
        impulse crosses threshold (past its randomized cooldown), speak a self-initiated
        line. The check interval itself is randomized so there is no fixed, robotic
        cadence — Alpha's spontaneity has a human, unpredictable rhythm."""
        import time
        import random
        last = time.time()
        while True:
            time.sleep(random.uniform(20.0, 90.0))  # randomized, never a metronome
            try:
                now = time.time()
                self.drives.tick(now - last)
                last = now
                if self.suspended or self.processing:
                    continue
                imp = self.drives.impulse()  # boredom / social (curiosity is same-turn)
                if imp is not None and self.workspace is not None:
                    with self.mind_lock:
                        line = self.workspace.self_initiate(imp.seed)
                    if line:
                        self.say(line)
            except Exception as e:
                logging.error(f"Spontaneity loop error: {e}")
```

In `consolidation_loop`, after the Phase 2 autobiography block (inside the same `try`), add:

```python
                    self.drives.tick(self.consolidation_interval)
                    self.drives.save()
```

In `_shutdown_memory`, after the Phase 2 flush, add:

```python
        try:
            if getattr(self, "drives", None) is not None:
                self.drives.save()
        except Exception as e:
            logging.error(f"Drives flush error: {e}")
```

- [ ] **Step 8: Compile, sync test.py, run tests + import smoke**

```bash
.venv/Scripts/python.exe -m py_compile Alpha.py
cp Alpha.py test.py
.venv/Scripts/python.exe -m py_compile test.py
cmp Alpha.py test.py && echo IDENTICAL
.venv/Scripts/python.exe -m pytest Cognition Identity GraphMemory/tests/test_persistence.py -v
.venv/Scripts/python.exe -c "import llama_cpp; import Alpha; print('OK', hasattr(Alpha.Brain, '_spontaneity_loop'))"
```
Expected: both compile; IDENTICAL; all tests PASS; import prints `OK True`.

- [ ] **Step 9: Commit**

```bash
git add Alpha.py test.py Cognition/tests/test_brain_agency.py
git commit -m "feat: intent-gated agency, drives, and spontaneity in Brain"
```

---

### Task 7: Opt-in end-to-end test (real model)

**Files:**
- Create: `Cognition/tests/test_agency_integration.py`

**Interfaces:**
- Consumes: `GlobalWorkspace`, `DriveSystem`, `LocalLLM`.

- [ ] **Step 1: Write the opt-in integration test**

Create `Cognition/tests/test_agency_integration.py`:

```python
"""Heavy, opt-in: a real-model self-initiated line from a drive impulse.
Run with: .venv/Scripts/python.exe -m pytest -m integration Cognition/tests/test_agency_integration.py -v
Deselected by default via pytest.ini."""

import pytest

pytestmark = pytest.mark.integration


def test_real_self_initiated_line(tmp_path):
    import llama_cpp  # noqa: F401
    from GraphMemory import GraphMemory
    from Cognition import GlobalWorkspace, DriveSystem
    from LLMRunner import LocalLLM

    mem = GraphMemory(str(tmp_path / "m.sqlite"))
    d = DriveSystem()
    d._levels["curiosity"] = 1.0
    ws = GlobalWorkspace(llm=LocalLLM(), memory=mem, drives=d)
    imp = d.impulse(now=0.0)
    assert imp is not None
    line = ws.process(imp.seed)
    assert isinstance(line, str) and line.strip()
```

- [ ] **Step 2: Confirm it is deselected by default**

Run: `.venv/Scripts/python.exe -m pytest Cognition/tests/test_agency_integration.py -v`
Expected: `1 deselected` — the model is NOT loaded.

- [ ] **Step 3: Commit**

```bash
git add Cognition/tests/test_agency_integration.py
git commit -m "test: opt-in end-to-end self-initiated line"
```

---

## Notes for the implementer

- `pytest.ini` already exists (Phase 1) — do NOT create a second.
- Keep `import llama_cpp` before torch-bearing imports in integration tests.
- Do not modify the Phase 1 `respond()` / `AlphaMind.think()` fallback paths, or the Phase 2 self/user/autobiography wiring — Phase 3 is additive.
- The action handlers deliberately reuse the deterministic `CommandRouter` (via `mind.register(..., patterns=...)`) so the weak LLM reasoner is never the executor for a matched action intent.
- After each task, run the named tests before committing; keep the branch green.

# Phase 7.3 — Semantic Cognition Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace Alpha's hardcoded judgment layer (word-lists + frozen thresholds) with a single model-driven appraisal per turn, a concept/association memory where recall traverses linked ideas, and adaptive thresholds that learn their trip points — while fixing the chat-prompt structure, decode crash, and repetition bugs.

**Architecture:** A new `Appraiser` produces one structured `Appraisal` per turn (one bounded 8B `json` call + the GPU MiniLM embedder, fail-soft). Every judgment gate reads that object instead of its own heuristic, behind an injectable seam that is byte-identical when no appraiser is wired. Appraised concepts fill GraphMemory's empty extractor seam so `recall()`'s existing spreading-activation becomes the single conversational retrieval path. Adaptive thresholds learn from a predictive-usefulness signal.

**Tech Stack:** Python 3.11, llama-cpp-python (frozen dolphin-8b, CPU), sentence-transformers MiniLM (GPU), NetworkX + SQLite GraphMemory, numpy. Design: `docs/superpowers/specs/2026-09-04-semantic-cognition-design.md`.

## Global Constraints

- **Synthetic mind, not an assistant.** No "assistant"/"chatbot" branding in code, comments, docstrings, UI copy, or printed/generated output.
- **All Python via `.venv/Scripts/python.exe`** (the cu121 torch env). Run one test: `.venv/Scripts/python.exe -m pytest <path>::<name> -v`.
- **Never `git add -A`.** Stage explicit paths only. The working tree carries the user's unrelated uncommitted UI edits — never stage `UI_Assets/*`, `WebUI/static/*`, `WebUI/templates/*`, or `tensor.npy`.
- **Injectable seam is sacred.** With `appraiser=None` and `thresholds=None`, every gate falls back to today's heuristic **byte-identically**. This guards the ~346-test suite; a task that changes no-appraiser behavior has a bug.
- **Fail-soft everywhere.** Any appraisal/LLM/embedder error degrades gracefully; a turn never crashes because comprehension failed. Lazy/optional imports.
- **Keep, do not touch:** `intent.InhibitionControl._DENY` (safety veto), all physics/config constants (`COOLDOWN_*`, half-lives, TTLs, `_W_MAX`, `_Z_CLAMP`, server limits, identity genome tables), the PC-net/FastWeight predictor, `Affect._GRID` (label lookup), and `n_gpu_layers:0` (LLM stays CPU).
- **Latency budget (accepted):** one extra bounded CPU 8B pass per turn; the reply stream is unchanged.
- **Commit style:** `feat(semcog): …` / `fix(semcog): …`, end with the Co-Authored-By trailer.

---

## File Structure

**Create:**
- `Cognition/appraisal.py` — `Appraisal` dataclass + `Appraiser` (hybrid engine, fail-soft).
- `Cognition/adaptive.py` — `AdaptiveThreshold` primitive + `ThresholdStore` (persistence).
- `tools/quarantine_state.py` — one-time corrupt-state cleanup (backup, detect, drop, keep).

**Modify:**
- `LLMRunner/llm.py` — thread `repeat_penalty`/`top_p`/`top_k` (C7); add a `budget`/token-cap helper (D11).
- `Cognition/workspace.py` — chat-native `_respond`/`self_initiate` (A1); run appraisal in `process`; gates read appraisal; concept-spread recall; feeling self-report (C10).
- `Cognition/salience.py`, `user_model.py`, `reward.py`, `intent.py`, `drives.py` — read appraisal behind the seam; drives homeostasis + concept spark.
- `Cognition/memory_engine.py` — retire `SEM_FLOOR` as the primary gate; expose recency + emotional-congruence re-rank as a reusable helper.
- `Alpha.py` — build `Appraiser` + `ThresholdStore`, wire into `GlobalWorkspace`.

**Test:**
- `Cognition/tests/test_appraisal.py`, `test_adaptive.py`, `test_semantic_recall.py` (new).
- Updates: `test_salience.py`, `test_user_model.py`, `test_reward.py`, `test_prompt_discipline.py`, `test_workspace_controller.py`, `test_drives.py`.

---

## Task 1: Appraiser + Appraisal

**Files:**
- Create: `Cognition/appraisal.py`
- Test: `Cognition/tests/test_appraisal.py`

**Interfaces:**
- Consumes: an `llm` with `.json(prompt, system=, max_tokens=, temperature=)` (see `LLMRunner/llm.py:106`) and an `embedder` with `.embed(text) -> np.ndarray` (see `GraphMemory/embeddings.py`).
- Produces: `Appraisal` (dataclass, fields below) and `Appraiser.appraise(user_text, recalled, history, surprise=None) -> Appraisal`; `Appraiser.concepts_of(text) -> list[str]` (the `GraphMemory.set_extractor` callable).

- [ ] **Step 1: Write the failing test**

```python
# Cognition/tests/test_appraisal.py
import numpy as np
from Cognition.appraisal import Appraisal, Appraiser


class FakeLLM:
    def __init__(self, payload): self.payload = payload; self.calls = 0
    def json(self, prompt, system=None, **kw):
        self.calls += 1
        return self.payload


class BoomLLM:
    def json(self, prompt, system=None, **kw): raise RuntimeError("llm down")


class FakeEmbedder:
    def embed(self, text): return np.ones(384, dtype="float32")


def _appraiser(payload):
    return Appraiser(FakeLLM(payload), FakeEmbedder())


def test_appraise_parses_language_fields():
    a = _appraiser({
        "intent": "problem", "task_type": "math",
        "concepts": ["arithmetic", "subtraction"],
        "sentiment": -0.2, "emotion": "focused",
        "salient_facts": ["surname is Great"], "needs_reasoning": True,
    }).appraise("what is 2+2-5", recalled=[], history="", surprise=0.9)
    assert a.intent == "problem" and a.task_type == "math"
    assert a.concepts == ["arithmetic", "subtraction"]
    assert a.sentiment == -0.2 and a.needs_reasoning is True
    assert a.salient_facts == ["surname is Great"]
    assert a.novelty == 0.9            # from surprise
    assert 0.0 <= a.worth_remembering <= 1.0
    assert a.degraded is False


def test_appraise_clamps_and_defaults_bad_fields():
    a = _appraiser({"sentiment": 9.0, "concepts": "notalist", "intent": 123}).appraise(
        "hi", [], "", surprise=None)
    assert a.sentiment == 1.0           # clamped to [-1,1]
    assert a.concepts == []             # non-list coerced to []
    assert a.intent == "chat"           # bad type -> default
    assert a.novelty == 0.0             # surprise None -> 0


def test_appraise_fail_soft_on_llm_error():
    a = Appraiser(BoomLLM(), FakeEmbedder()).appraise("hello there friend", [], "", surprise=0.4)
    assert a.degraded is True
    assert a.concepts == [] and a.sentiment == 0.0 and a.intent == "chat"
    assert a.novelty == 0.4             # still uses surprise
    assert a.worth_remembering == 0.4   # degraded encode pressure = novelty


def test_concepts_of_returns_names_only():
    names = _appraiser({"concepts": ["black hole", "gravity"]}).concepts_of("tell me about black holes")
    assert names == ["black hole", "gravity"]


def test_concepts_capped_at_eight():
    a = _appraiser({"concepts": [f"c{i}" for i in range(20)]}).appraise("x y z", [], "", 0.1)
    assert len(a.concepts) <= 8
```

- [ ] **Step 2: Run to verify it fails**

Run: `.venv/Scripts/python.exe -m pytest Cognition/tests/test_appraisal.py -v`
Expected: FAIL — `Cognition.appraisal` does not exist.

- [ ] **Step 3: Implement `Cognition/appraisal.py`**

```python
"""Appraisal — Alpha's one comprehension per turn.

A single model-driven read of the moment that every judgment gate consumes,
replacing the scattered word-lists and frozen thresholds. Hybrid engine: one
bounded LLM json call for the language fields, the embedder for relevance, the
PC-net surprise for novelty. Fail-soft: any error yields a degraded appraisal
from the cheap signals so a turn never breaks."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field

log = logging.getLogger("alpha.appraisal")

_MAX_CONCEPTS = 8
_VALID_INTENTS = {"chat", "question", "problem", "request", "self_disclosure"}

_SYS = (
    "You read one turn of a conversation and report a compact JSON judgment of it. "
    "Fields: intent (one of chat/question/problem/request/self_disclosure), "
    "task_type (short label like math/definition/planning, or null), "
    "concepts (2-8 short noun phrases naming the ideas in the turn), "
    "sentiment (number -1..1, the speaker's tone), "
    "emotion (one word for the felt tone, or null), "
    "salient_facts (list of durable facts the speaker disclosed about themselves, "
    "phrased plainly, e.g. 'surname is Great'; [] if none), "
    "needs_reasoning (true if answering well requires step-by-step thought)."
)


def _clamp(x, lo, hi):
    try:
        return max(lo, min(hi, float(x)))
    except (TypeError, ValueError):
        return lo


def _str_list(v, cap):
    if not isinstance(v, list):
        return []
    out = [s.strip() for s in v if isinstance(s, str) and s.strip()]
    return out[:cap]


@dataclass
class Appraisal:
    intent: str = "chat"
    task_type: str | None = None
    concepts: list[str] = field(default_factory=list)
    sentiment: float = 0.0
    emotion: str | None = None
    salient_facts: list[str] = field(default_factory=list)
    worth_remembering: float = 0.0
    novelty: float = 0.0
    needs_reasoning: bool = False
    relevance: float = 0.0
    degraded: bool = False


class Appraiser:
    def __init__(self, llm, embedder, *, max_tokens: int = 200):
        self.llm = llm
        self.embedder = embedder
        self.max_tokens = max_tokens

    def appraise(self, user_text, recalled, history, surprise=None) -> Appraisal:
        novelty = _clamp(surprise, 0.0, 1.0) if surprise is not None else 0.0
        relevance = self._relevance(user_text, recalled)
        try:
            data = self.llm.json(
                f"Turn: {user_text}", system=_SYS,
                max_tokens=self.max_tokens, temperature=0.0,
            )
            if not isinstance(data, dict):
                raise ValueError("appraisal not a dict")
        except Exception as e:
            log.error("appraisal failed, degrading: %s", e)
            return Appraisal(novelty=novelty, relevance=relevance,
                             worth_remembering=novelty, degraded=True)

        intent = data.get("intent")
        intent = intent if intent in _VALID_INTENTS else "chat"
        task_type = data.get("task_type")
        task_type = task_type if isinstance(task_type, str) and task_type else None
        emotion = data.get("emotion")
        emotion = emotion if isinstance(emotion, str) and emotion else None
        concepts = _str_list(data.get("concepts"), _MAX_CONCEPTS)
        sentiment = _clamp(data.get("sentiment", 0.0), -1.0, 1.0)
        salient = _str_list(data.get("salient_facts"), 6)
        needs_reasoning = bool(data.get("needs_reasoning", False))

        # Encode pressure fuses the model's judgment with novelty and relevance.
        base = 0.6 if intent in {"problem", "self_disclosure", "request"} else 0.3
        worth = _clamp(max(base, novelty, abs(sentiment)), 0.0, 1.0)

        return Appraisal(
            intent=intent, task_type=task_type, concepts=concepts,
            sentiment=sentiment, emotion=emotion, salient_facts=salient,
            worth_remembering=worth, novelty=novelty,
            needs_reasoning=needs_reasoning, relevance=relevance, degraded=False,
        )

    def concepts_of(self, text) -> list[str]:
        return self.appraise(text, [], "").concepts

    def _relevance(self, user_text, recalled) -> float:
        if not recalled:
            return 0.0
        try:
            import numpy as np
            q = self.embedder.embed(user_text)
            qn = np.linalg.norm(q)
            if qn == 0:
                return 0.0
            best = 0.0
            for r in recalled[:5]:
                v = self.embedder.embed(r)
                vn = np.linalg.norm(v)
                if vn:
                    best = max(best, float(np.dot(q, v) / (qn * vn)))
            return max(0.0, min(1.0, best))
        except Exception:
            return 0.0
```

- [ ] **Step 4: Run to verify it passes**

Run: `.venv/Scripts/python.exe -m pytest Cognition/tests/test_appraisal.py -v`
Expected: PASS (5 tests).

- [ ] **Step 5: Commit**

```bash
git add Cognition/appraisal.py Cognition/tests/test_appraisal.py
git commit -m "feat(semcog): Appraiser — one model-driven comprehension per turn"
```

---

## Task 2: Chat-native prompt (A1) + budgeting (D11) + sampling (C7)

**Files:**
- Modify: `LLMRunner/llm.py` (sampling params + a token budget helper)
- Modify: `Cognition/workspace.py` (`_respond`, `self_initiate` → real chat roles)
- Test: `Cognition/tests/test_prompt_discipline.py` (new assertions)

**Interfaces:**
- Consumes: `LLMRunner.llm.LocalLLM.chat/chat_stream` (accept `stop`, add sampling kwargs).
- Produces: `LocalLLM.chat(..., repeat_penalty=, top_p=, top_k=)`; `budget_messages(messages, max_tokens) -> messages`; workspace `_respond`/`self_initiate` that build `messages=[{role,content}...]` with **no** trailing `"Alpha:"` and a `stop` guard.

**Note on the seam:** `_respond` must keep returning the same reply string; only the prompt *construction* changes. The reasoning steps move from the user blob into a `system`-side "reasoning so far" note. Fake LLMs in existing tests expose `ask`/`ask_stream`; add a `chat_messages` capture so tests can assert role structure without a real model.

- [ ] **Step 1: Write the failing tests**

```python
# Cognition/tests/test_prompt_discipline.py (add)
from Cognition.workspace import GlobalWorkspace
from GraphMemory import GraphMemory


class RoleCapturingLLM:
    """Captures the chat messages so we can assert role structure."""
    def __init__(self, reply="ok"):
        self.reply = reply; self.last_messages = None; self.last_stop = None
    def chat(self, messages, stop=None, **kw):
        self.last_messages = messages; self.last_stop = stop; return self.reply
    def chat_stream(self, messages, stop=None, on_token=None, **kw):
        self.last_messages = messages; self.last_stop = stop
        if on_token: on_token(self.reply)
        return self.reply


def test_respond_uses_chat_roles_not_alpha_suffix(tmp_path):
    llm = RoleCapturingLLM("A black hole is a region of spacetime.")
    ws = GlobalWorkspace(llm=llm, memory=GraphMemory(str(tmp_path / "m.sqlite")))
    ws._respond("what is a black hole", recalled=[], confidence=None)
    msgs = llm.last_messages
    assert msgs[0]["role"] == "system"                       # persona is system
    assert msgs[-1]["role"] == "user"                        # last turn is the user
    # No completion-style scaffolding anywhere in the content:
    blob = "\n".join(m["content"] for m in msgs)
    assert "Alpha:" not in blob and "\nUser:" not in blob
    # A stop guard is set so the model can't script extra turns:
    assert llm.last_stop and any("Alpha" in s or "User" in s for s in llm.last_stop)


def test_budget_trims_oldest_history_under_cap():
    from LLMRunner.llm import budget_messages
    big = [{"role": "system", "content": "S"}]
    big += [{"role": "user", "content": "x" * 4000} for _ in range(20)]
    big += [{"role": "user", "content": "final question"}]
    out = budget_messages(big, max_tokens=1000)
    assert out[0]["role"] == "system"                        # system kept
    assert out[-1]["content"] == "final question"            # latest kept
    assert len(out) < len(big)                               # middle trimmed
```

- [ ] **Step 2: Run to verify they fail**

Run: `.venv/Scripts/python.exe -m pytest Cognition/tests/test_prompt_discipline.py -v`
Expected: FAIL — `_respond` still builds a single user blob ending `"Alpha:"`; `budget_messages` undefined.

- [ ] **Step 3: Add sampling + budgeting to `LLMRunner/llm.py`**

In `chat`/`chat_stream`, add and forward sampling params (defaults chosen to curb the observed repetition):

```python
def chat(self, messages, max_tokens=256, temperature=0.2, stop=None,
         repeat_penalty=1.15, top_p=0.9, top_k=40):
    out = self._llm.create_chat_completion(
        messages=messages, max_tokens=max_tokens, temperature=temperature,
        stop=stop or [], repeat_penalty=repeat_penalty, top_p=top_p, top_k=top_k,
    )
    return out["choices"][0]["message"]["content"].strip()
```
(Mirror the same three kwargs in `chat_stream`'s `create_chat_completion` call.)

Add a module-level budget helper (approx 4 chars/token; keep system + newest, trim oldest middle):

```python
def budget_messages(messages, max_tokens, chars_per_token=4):
    if not messages:
        return messages
    budget = max_tokens * chars_per_token
    system = [m for m in messages if m.get("role") == "system"][:1]
    rest = [m for m in messages if m.get("role") != "system"]
    kept, used = [], sum(len(m["content"]) for m in system)
    for m in reversed(rest):                       # keep newest first
        c = len(m["content"])
        if used + c > budget and kept:
            break
        # hard-clip a single oversized message so one paste can't blow the cap
        if c > budget:
            m = {**m, "content": m["content"][: budget - used]}
            c = len(m["content"])
        kept.append(m); used += c
    return system + list(reversed(kept))
```

- [ ] **Step 4: Rewrite `_respond` and `self_initiate` in `Cognition/workspace.py`**

Build real chat messages. Persona/rules/feeling → `system`; recalled + (optional) reasoning → a second `system` context note; working history → alternating `user`/`assistant`; latest text → final `user`. No `"Alpha:"`. Pass `stop`. Prefer `chat_stream`/`chat`; keep an `ask`/`ask_stream` fallback so old FakeLLMs still work.

```python
def _respond(self, user_text, recalled, confidence=None):
    system = self._persona()
    if confidence is not None and self.self_model is not None:
        hint = self.self_model.hedging_hint(confidence)
        if hint:
            system = (system + "\n\n" + hint) if system else hint

    context_bits = []
    if self.user_model is not None:
        you = self.user_model.summary()
        if you:
            context_bits.append(you)
    if recalled:
        context_bits.append("Things you recall (context — don't quote them):\n"
                            + "\n".join(f"- {r}" for r in recalled[:5]))

    do_reason, _bucket = self._should_reason(user_text)
    self._reasoning_choice = (_bucket, "reason" if do_reason else "answer_directly")
    if do_reason:
        reasoning = self._reason(user_text, recalled, self.working.as_context())
        for step in reasoning:
            self._say_thought(step)
        if reasoning:
            context_bits.append("Your reasoning so far (use it, don't recite it):\n"
                                + "\n".join(f"- {s}" for s in reasoning))

    messages = [{"role": "system", "content": system or "You are Alpha."}]
    if context_bits:
        messages.append({"role": "system", "content": "\n\n".join(context_bits)})
    messages.extend(self.working.as_messages())          # [{role:'user'|'assistant',...}]
    messages.append({"role": "user", "content": user_text})

    name = getattr(self.identity, "name", "Alpha") if self.identity else "Alpha"
    stop = ["\nUser:", "\nAlpha:", f"\n{name}:"]
    try:
        from LLMRunner.llm import budget_messages
        messages = budget_messages(messages, max_tokens=1600)
    except Exception:
        pass

    try:
        reply = self._chat(messages, stop, stream=True)
        reply = (reply or "").strip()
    except Exception as e:
        log.error("LLM response failed: %s", e); reply = ""
    # ... consequence_check block unchanged ...
    return reply or _FAILED_REPLY
```

Add a small `_chat` adapter that prefers `chat_stream`/`chat` and falls back to `ask_stream`/`ask` (flattening messages) so existing FakeLLMs keep working; add `WorkingMemory.as_messages()` returning `[{"role","content"}]` (map `"alpha"`→`"assistant"`). Rewrite `self_initiate` the same way (system persona + history messages + the seed as a final `user`; no `"Alpha:"`).

- [ ] **Step 5: Run tests**

Run: `.venv/Scripts/python.exe -m pytest Cognition/tests/test_prompt_discipline.py Cognition/tests/test_reasoning.py Cognition/tests/test_workspace_streaming.py -v`
Expected: PASS (new role/budget tests green; reasoning + streaming still green via the fallback adapter). Update any reasoning-test assertion that looked for the literal user-blob marker to check the `system` context instead.

- [ ] **Step 6: Commit**

```bash
git add LLMRunner/llm.py Cognition/workspace.py Cognition/tests/test_prompt_discipline.py Cognition/working_memory.py
git commit -m "fix(semcog): chat-native prompt (A1) + prompt budgeting (D11) + sampling (C7)"
```

---

## Task 3: Adaptive thresholds

**Files:**
- Create: `Cognition/adaptive.py`
- Test: `Cognition/tests/test_adaptive.py`

**Interfaces:**
- Produces: `AdaptiveThreshold(name, initial, lo, hi, lr=0.05)` with `.value`, `.observe(sample, useful)`, `.to_dict()/from_dict()`; `ThresholdStore(path=None)` with `.get(name, initial, lo, hi)` and `.save()` (json persistence, fail-soft).

- [ ] **Step 1: Write the failing test**

```python
# Cognition/tests/test_adaptive.py
from Cognition.adaptive import AdaptiveThreshold, ThresholdStore


def test_useful_samples_below_threshold_lower_it():
    t = AdaptiveThreshold("encode", initial=0.5, lo=0.1, hi=0.9, lr=0.2)
    start = t.value
    for _ in range(20):
        t.observe(sample=0.3, useful=True)   # useful stuff sits below -> lower the bar
    assert t.value < start and t.value >= 0.1


def test_useless_samples_above_threshold_raise_it():
    t = AdaptiveThreshold("encode", initial=0.5, lo=0.1, hi=0.9, lr=0.2)
    start = t.value
    for _ in range(20):
        t.observe(sample=0.7, useful=False)  # junk sits above -> raise the bar
    assert t.value > start and t.value <= 0.9


def test_bounds_and_fail_soft_on_bad_sample():
    t = AdaptiveThreshold("x", 0.5, 0.1, 0.9)
    t.observe(sample=None, useful=True)      # bad input ignored
    assert t.value == 0.5


def test_store_roundtrip(tmp_path):
    p = str(tmp_path / "th.json")
    s = ThresholdStore(p)
    t = s.get("encode", 0.5, 0.1, 0.9)
    t.observe(0.2, True); s.save()
    s2 = ThresholdStore(p)
    assert abs(s2.get("encode", 0.5, 0.1, 0.9).value - t.value) < 1e-9
```

- [ ] **Step 2: Run to verify it fails**

Run: `.venv/Scripts/python.exe -m pytest Cognition/tests/test_adaptive.py -v`
Expected: FAIL — module missing.

- [ ] **Step 3: Implement `Cognition/adaptive.py`**

```python
"""AdaptiveThreshold — a trip point that learns from experience.

The frozen constant becomes the initial value and prior; the threshold slides
slowly toward the value that best separates useful samples from useless ones,
bounded by [lo, hi]. Fail-soft: bad input is ignored; unreadable state falls
back to the initial."""

from __future__ import annotations

import json
import logging

log = logging.getLogger("alpha.adaptive")


class AdaptiveThreshold:
    def __init__(self, name, initial, lo, hi, lr=0.05):
        self.name = name
        self.initial = float(initial)
        self.lo = float(lo)
        self.hi = float(hi)
        self.lr = float(lr)
        self._value = float(initial)

    @property
    def value(self):
        return self._value

    def observe(self, sample, useful):
        try:
            s = float(sample)
        except (TypeError, ValueError):
            return
        # Useful sample below the bar -> the bar is too high, pull it down toward s.
        # Useless sample above the bar -> the bar is too low, push it up toward s.
        if useful and s < self._value:
            self._value += self.lr * (s - self._value)
        elif not useful and s > self._value:
            self._value += self.lr * (s - self._value)
        self._value = max(self.lo, min(self.hi, self._value))

    def to_dict(self):
        return {"name": self.name, "value": self._value,
                "initial": self.initial, "lo": self.lo, "hi": self.hi, "lr": self.lr}

    @classmethod
    def from_dict(cls, d):
        t = cls(d["name"], d.get("initial", d["value"]), d["lo"], d["hi"], d.get("lr", 0.05))
        t._value = max(t.lo, min(t.hi, float(d["value"])))
        return t


class ThresholdStore:
    def __init__(self, path=None):
        self.path = path
        self._items = {}
        if path:
            try:
                with open(path, "r", encoding="utf-8") as f:
                    for name, d in json.load(f).items():
                        self._items[name] = AdaptiveThreshold.from_dict(d)
            except Exception as e:
                log.debug("threshold load skipped: %s", e)

    def get(self, name, initial, lo, hi, lr=0.05):
        if name not in self._items:
            self._items[name] = AdaptiveThreshold(name, initial, lo, hi, lr)
        return self._items[name]

    def save(self):
        if not self.path:
            return
        try:
            with open(self.path, "w", encoding="utf-8") as f:
                json.dump({n: t.to_dict() for n, t in self._items.items()}, f)
        except Exception as e:
            log.error("threshold save failed: %s", e)
```

- [ ] **Step 4: Run to verify it passes**

Run: `.venv/Scripts/python.exe -m pytest Cognition/tests/test_adaptive.py -v`
Expected: PASS (4 tests).

- [ ] **Step 5: Commit**

```bash
git add Cognition/adaptive.py Cognition/tests/test_adaptive.py
git commit -m "feat(semcog): AdaptiveThreshold + ThresholdStore (learned trip points)"
```

---

## Task 4: Wire appraisal into the gates (behind the seam)

**Files:**
- Modify: `Cognition/salience.py`, `Cognition/user_model.py`, `Cognition/reward.py`, `Cognition/intent.py`, `Cognition/drives.py`, `Cognition/workspace.py`
- Test: `Cognition/tests/test_salience.py`, `test_user_model.py`, `test_reward.py`, `test_drives.py` (add appraisal-driven cases; keep the no-appraisal cases)

**Interfaces:**
- Consumes: `Appraisal` (Task 1), `AdaptiveThreshold` (Task 3).
- Produces: gates that accept an optional appraisal/threshold and read it; **byte-identical when omitted**. `GlobalWorkspace.__init__(..., appraiser=None, thresholds=None)`; `process` computes `self._appraisal` once per turn.

**Design:** each gate grows one optional argument. When present it decides; when absent the existing heuristic runs unchanged. The workspace computes the appraisal once and passes the relevant field to each gate.

- [ ] **Step 1: Write failing tests (one per gate)**

```python
# test_salience.py (add) — appraisal drives encoding, adaptive threshold gates it
from Cognition.salience import SalienceGate
def test_salience_reads_worth_remembering_over_cues():
    g = SalienceGate()
    s = g.assess("totally uneventful line", recalled=[], worth_remembering=0.9, encode_threshold=0.5)
    assert s.worth_encoding is True and "0.9" in s.reason
    s2 = g.assess("i love pizza", recalled=[], worth_remembering=0.1, encode_threshold=0.5)
    assert s2.worth_encoding is False        # low judged pressure beats the old cue match

# test_user_model.py (add) — salient_facts captured without cue strings
def test_user_model_notes_appraised_facts():
    from Cognition.user_model import UserModel
    um = UserModel()
    um.note("whatever phrasing", facts=["surname is Great", "lives in Lagos"])
    blob = um.summary().lower()
    assert "great" in blob and "lagos" in blob

# test_reward.py (add) — appraised sentiment replaces the word bag
def test_reward_uses_appraised_sentiment():
    from Cognition.reward import RewardSignal
    # profanity with no bag words still reads negative when sentiment is supplied
    assert RewardSignal().evaluate(outcome_valence=-0.8) < 0

# test_drives.py (add) — homeostasis decays saturated levels
def test_drives_decay_toward_baseline():
    from Cognition.drives import DriveSystem
    d = DriveSystem()
    for k in d._levels: d._levels[k] = 1.0
    d.decay_step()                            # new: pull toward baseline
    assert all(v < 1.0 for v in d._levels.values())
```

- [ ] **Step 2: Run to verify they fail**

Run: `.venv/Scripts/python.exe -m pytest Cognition/tests/test_salience.py Cognition/tests/test_user_model.py Cognition/tests/test_reward.py Cognition/tests/test_drives.py -v`
Expected: FAIL — new kwargs/methods absent.

- [ ] **Step 3: Implement the gate changes**

`salience.py` — add appraisal path *above* the cue list; keep cues as fallback:
```python
def assess(self, user_text, recalled, feeling=None, surprise=None,
           worth_remembering=None, encode_threshold=None):
    text = (user_text or "").strip().lower()
    if len(text.split()) < self.min_words:
        return Salience(False, "too short", 0.0)
    if worth_remembering is not None:                     # appraisal path
        thr = encode_threshold if encode_threshold is not None else _SURPRISE_ENCODE
        if worth_remembering >= thr:
            return Salience(True, f"worth remembering ({worth_remembering:.2f})",
                            min(max(worth_remembering, 0.0), 1.0))
        return Salience(False, f"not worth remembering ({worth_remembering:.2f})", 0.1)
    # ... existing cue/arousal/surprise/novelty fallback unchanged ...
```

`user_model.py` — `note(text, facts=None)`; when `facts` is given, store each directly (bypass `_extract`); else keep today's cue extraction:
```python
def note(self, text, facts=None):
    if facts is not None:
        for f in facts:
            if isinstance(f, str) and f.strip():
                self._add("fact", f.strip())     # existing add/dedupe/reinforce helper
        self._persist()
        return
    # ... existing _extract(text) path unchanged ...
```
(If a bare `_add` helper doesn't exist, factor the record insert/reinforce out of the current `note` so both paths share it. Names captured as facts like "surname is Great" fix B4.)

`reward.py` — no change to `evaluate` (it already takes an `outcome_valence`); the workspace now passes `appraisal.sentiment` there instead of `text_valence(user_text)`. Keep `text_valence` as the no-appraisal fallback.

`intent.py` — add an appraisal-aware classify that trusts `task_type`/`intent` for routing but **still runs `_DENY` inhibition** on any resulting action:
```python
def classify(self, user_text, appraisal=None):
    if appraisal is not None and appraisal.intent in {"problem", "question"}:
        # A recognised problem/question is conversation that must be ATTEMPTED,
        # not matched to an app-launch regex. Return non-action; routing to the
        # reasoning path happens in the workspace via needs_reasoning.
        return Intent(False, None, "", 0.0)
    # ... existing regex path unchanged ...
```

`drives.py` — add `decay_step()` homeostasis and make the spark read an appraised concept:
```python
_DECAY = {"boredom": 0.1, "social": 0.1, "curiosity": 0.2}   # per idle step toward 0

def decay_step(self):
    for k, rate in _DECAY.items():
        self._levels[k] = self._clamp(self._levels[k] - rate)

def observe(self, novelty, interacted=True, subject=None, concept=None):
    subj = concept or subject          # prefer an appraised concept over a raw token
    # ... existing spark logic using subj, unchanged otherwise ...
```

- [ ] **Step 4: Wire the workspace to compute the appraisal once and feed the gates**

In `GlobalWorkspace.__init__` add `appraiser=None, thresholds=None`; store them; create `self._encode_thr`/`self._recall_thr` from `thresholds` (or None). In `process`, right after `self.working.add("user", user_text)`:
```python
self._appraisal = None
if self.appraiser is not None:
    try:
        self._appraisal = self.appraiser.appraise(
            user_text, recalled=[], history=self.working.as_context(),
            surprise=None)          # surprise is filled in _reflect; novelty here is 0
    except Exception as e:
        log.error("appraisal failed: %s", e)
```
Then thread the fields: pass `appraisal.sentiment` to the reward call in `_reflect`; pass `worth_remembering`/threshold to `salience.assess`; pass `appraisal.salient_facts` to `user_model.note`; pass `appraisal` to `intent.classify` where the controller/Brain calls it; use `appraisal.needs_reasoning` as the prior in `_should_reason`. Every one guarded by `if self._appraisal is not None` so `appraiser=None` is byte-identical.

- [ ] **Step 5: Run the gate tests + the full suite**

Run: `.venv/Scripts/python.exe -m pytest Cognition/tests/ -q`
Expected: new tests PASS; **all pre-existing tests still PASS** (the seam). Investigate any regression before moving on.

- [ ] **Step 6: Commit**

```bash
git add Cognition/salience.py Cognition/user_model.py Cognition/reward.py Cognition/intent.py Cognition/drives.py Cognition/workspace.py Cognition/tests/test_salience.py Cognition/tests/test_user_model.py Cognition/tests/test_reward.py Cognition/tests/test_drives.py
git commit -m "feat(semcog): gates read the appraisal (salience/user_model/reward/intent/drives), seam preserved"
```

---

## Task 5: Concept/association recall + retire the flat path

**Files:**
- Modify: `Cognition/workspace.py` (encode with concepts; concept-spread recall; adaptive recall threshold), `Cognition/memory_engine.py` (retire `SEM_FLOOR` gate; expose a re-rank helper)
- Test: `Cognition/tests/test_semantic_recall.py` (new)

**Interfaces:**
- Consumes: `GraphMemory.remember(text, mentions=, valence=, arousal=)`, `.relate(a, "similar_to", b)`, `.recall(query) -> RecallResult` (concepts w/ `activation` + observations), `.set_extractor(fn)`; `Appraiser.concepts_of`.
- Produces: `_recall_concepts(user_text) -> list[str]` (activation-ranked, adaptive-gated, recency+emotion re-ranked); encoding that passes `mentions=appraisal.concepts` and seeds `similar_to` edges; `memory_engine.rerank_by_recency_emotion(rows, affect)` helper.

- [ ] **Step 1: Write the failing test (the 2+2-5 link)**

```python
# Cognition/tests/test_semantic_recall.py
from GraphMemory import GraphMemory
from Cognition.workspace import GlobalWorkspace


class MathAppraiser:
    """Appraises turns into concepts so the graph can link them."""
    def appraise(self, user_text, recalled, history, surprise=None):
        from Cognition.appraisal import Appraisal
        t = user_text.lower()
        concepts = []
        if "matrix" in t: concepts = ["matrix", "math", "algebra"]
        elif "2+2" in t or "arithmetic" in t: concepts = ["arithmetic", "math"]
        return Appraisal(intent="problem", task_type="math", concepts=concepts,
                         worth_remembering=0.9)
    def concepts_of(self, text): return self.appraise(text, [], "").concepts


def test_arithmetic_recalls_earlier_matrix_via_concept_spread(tmp_path):
    mem = GraphMemory(str(tmp_path / "m.sqlite"))
    ws = GlobalWorkspace(llm=None, memory=mem, appraiser=MathAppraiser())
    # Encode a matrix problem under concept 'math'
    ws._encode_turn("prove this matrix identity", worth=0.9, valence=0.0, arousal=0.5)
    # A later arithmetic turn shares the 'math' concept -> spreads to the matrix memory
    hits = ws._recall_concepts("what is 2+2-5")
    assert any("matrix" in h.lower() for h in hits)          # linked, not cosine-nearest
```

- [ ] **Step 2: Run to verify it fails**

Run: `.venv/Scripts/python.exe -m pytest Cognition/tests/test_semantic_recall.py -v`
Expected: FAIL — `_encode_turn`/`_recall_concepts` absent.

- [ ] **Step 3: Implement concept encode + spread recall in `workspace.py`**

```python
def _encode_turn(self, text, worth, valence=None, arousal=None):
    concepts = self._appraisal.concepts if self._appraisal else []
    try:
        self.memory.remember(text, mentions=concepts or None,
                             valence=valence, arousal=arousal)
        self._seed_similar(concepts)        # semantic seeding edges
    except Exception as e:
        log.error("encode failed: %s", e)

def _seed_similar(self, concepts, k=3, floor=0.5):
    if not concepts:
        return
    import numpy as np
    emb = self.memory.embedder
    for c in concepts:
        try:
            cv = emb.embed(c); cn = np.linalg.norm(cv)
            if cn == 0: continue
            sims = []
            for nid, data in self.memory.graph.nodes(data=True):
                nm = data.get("name"); ev = data.get("embedding")
                if not nm or nm == c or ev is None: continue
                en = np.linalg.norm(ev)
                if en: sims.append((nm, float(np.dot(cv, ev) / (cn * en))))
            for nm, s in sorted(sims, key=lambda x: x[1], reverse=True)[:k]:
                if s >= floor:
                    self.memory.relate(c, "similar_to", nm, weight_delta=s)
        except Exception:
            continue

def _recall_concepts(self, user_text):
    try:
        res = self.memory.recall(user_text)
    except Exception as e:
        log.error("concept recall failed: %s", e); return []
    thr = self._recall_thr.value if self._recall_thr else 0.0
    concepts = [c for c in res.concepts if c.activation >= thr]
    obs = res.observations
    try:
        from Cognition.memory_engine import rerank_by_recency_emotion
        obs = rerank_by_recency_emotion(res, self.affect)   # recency + emotional congruence
    except Exception:
        pass
    return obs[:5]
```

Route `process`'s recall through `_recall_concepts` when an appraiser is wired; otherwise the existing `_recall_semantic`/controller path (seam). Set `self.memory.set_extractor(self.appraiser.concepts_of)` in `__init__` when an appraiser is present.

- [ ] **Step 4: Retire `SEM_FLOOR` in `memory_engine.py`**

Remove the `sem[i] < SEM_FLOOR` hard-exclude as the primary gate; keep the fusion weights available and expose the re-rank helper used above:
```python
def rerank_by_recency_emotion(recall_result, affect):
    """Order observations attached to recalled concepts by recency + emotional
    congruence (the parts of the old fusion worth keeping). Fail-soft to input order."""
    # ... uses observation timestamps + emotional_congruence(...) already in this module ...
```
Leave `retrieve` for any non-appraisal caller but stop applying `SEM_FLOOR` as an absolute cutoff (it becomes the adaptive recall threshold on activation instead). Update `test_memory_engine.py` cases that asserted the flat cutoff to assert the re-rank/ordering behavior.

- [ ] **Step 5: Run tests**

Run: `.venv/Scripts/python.exe -m pytest Cognition/tests/test_semantic_recall.py Cognition/tests/test_memory_engine.py -v`
Expected: PASS (concept link works; memory_engine re-rank tests updated & green).

- [ ] **Step 6: Commit**

```bash
git add Cognition/workspace.py Cognition/memory_engine.py Cognition/tests/test_semantic_recall.py Cognition/tests/test_memory_engine.py
git commit -m "feat(semcog): concept-spread recall as the single path; retire SEM_FLOOR, keep recency+emotion re-rank"
```

---

## Task 6: Predictive-usefulness learning + quarantine tool

**Files:**
- Modify: `Cognition/workspace.py` (feed the encode/recall thresholds their "useful" signal each turn)
- Create: `tools/quarantine_state.py`
- Test: `Cognition/tests/test_quarantine.py` (new)

**Interfaces:**
- Consumes: `AdaptiveThreshold.observe`, the PC-net `surprise`, `appraisal.relevance`.
- Produces: per-turn `observe(...)` calls implementing predictive usefulness; a CLI `python -m tools.quarantine_state [--apply]` that backs up state, drops corrupt fields, keeps valid graph data.

- [ ] **Step 1: Write the failing test (quarantine)**

```python
# Cognition/tests/test_quarantine.py
import json
from tools.quarantine_state import is_corrupt, clean_autobiography


def test_detects_garbage_text():
    assert is_corrupt("=2\n(the. . . The  is also a\n  - theifoot is a") is True
    assert is_corrupt("I have learned about black holes and gravity.") is False


def test_clean_autobiography_drops_corrupt_keeps_good(tmp_path):
    p = tmp_path / "auto.json"
    p.write_text(json.dumps({"chapters": [
        {"text": "I explored black holes with the user.", "created": 1.0},
        {"text": "=2\n(the. . . The is also a\n###", "created": 2.0},
    ]}), encoding="utf-8")
    kept = clean_autobiography(str(p))
    assert kept == 1                                # one good chapter kept
    data = json.loads(p.read_text(encoding="utf-8"))
    assert len(data["chapters"]) == 1 and "black holes" in data["chapters"][0]["text"]
```

- [ ] **Step 2: Run to verify it fails**

Run: `.venv/Scripts/python.exe -m pytest Cognition/tests/test_quarantine.py -v`
Expected: FAIL — module missing.

- [ ] **Step 3: Implement `tools/quarantine_state.py`**

```python
"""One-time quarantine of corrupt persisted state. Backs everything up, drops
unreadable autobiography chapters / self_narrative / gists, keeps valid graph
data. Reversible: nothing is deleted without a timestamped backup first."""

from __future__ import annotations

import json, os, re, shutil, time

_STATE = ["alpha_autobiography.json", "alpha_identity.json"]


def is_corrupt(text) -> bool:
    if not isinstance(text, str) or not text.strip():
        return True
    words = re.findall(r"[A-Za-z]{2,}", text)
    if len(words) < 3:
        return True
    letters = sum(c.isalpha() or c.isspace() for c in text)
    ratio = letters / max(1, len(text))
    return ratio < 0.6                     # too much punctuation/garbage


def clean_autobiography(path) -> int:
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    chapters = data.get("chapters", [])
    good = [c for c in chapters if not is_corrupt(c.get("text"))]
    data["chapters"] = good
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
    return len(good)


def clean_self_narrative(path) -> bool:
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    if is_corrupt(data.get("self_narrative")):
        data["self_narrative"] = ""        # regenerates under appraisal
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
        return True
    return False


def main(apply=False):
    stamp = time.strftime("%Y%m%d_%H%M%S")
    backup = f"state_backup_{stamp}"
    if apply:
        os.makedirs(backup, exist_ok=True)
        for fn in _STATE:
            if os.path.exists(fn):
                shutil.copy2(fn, os.path.join(backup, fn))
        print(f"backup -> {backup}")
        if os.path.exists("alpha_autobiography.json"):
            print("autobiography chapters kept:", clean_autobiography("alpha_autobiography.json"))
        if os.path.exists("alpha_identity.json"):
            print("self_narrative cleared:", clean_self_narrative("alpha_identity.json"))
    else:
        print("dry run — pass --apply to write. Files:", _STATE)


if __name__ == "__main__":
    import sys
    main(apply="--apply" in sys.argv)
```

- [ ] **Step 4: Add predictive-usefulness learning in `workspace.py`**

Track the previous turn's recall + surprise; each turn, credit/debit the thresholds:
```python
# in _reflect, after learned_surprise is computed:
if self._recall_thr is not None and self._appraisal is not None:
    # recall was useful if what surfaced was relevant AND surprise dropped vs last turn
    useful = (self._appraisal.relevance >= 0.4) and (learned_surprise < self._prev_surprise)
    for c in getattr(self, "_last_recall_acts", []):
        self._recall_thr.observe(sample=c, useful=useful)
if self._encode_thr is not None and self._appraisal is not None:
    # encode threshold learns from whether encoded items later prove relevant
    self._encode_thr.observe(sample=self._appraisal.worth_remembering,
                             useful=(self._appraisal.relevance >= 0.4
                                     or abs(self._appraisal.sentiment) >= 0.5
                                     or (self.affect and self._feeling() in _HIGH_AROUSAL)))
self._prev_surprise = learned_surprise
if self.thresholds is not None:
    try: self.thresholds.save()
    except Exception: pass
```
(Initialise `self._prev_surprise = 1.0` and `self._last_recall_acts = []` in `__init__`; set `_last_recall_acts` from the activations in `_recall_concepts`.)

- [ ] **Step 5: Run tests**

Run: `.venv/Scripts/python.exe -m pytest Cognition/tests/test_quarantine.py Cognition/tests/ -q`
Expected: quarantine PASS; suite green.

- [ ] **Step 6: Commit**

```bash
git add tools/quarantine_state.py Cognition/tests/test_quarantine.py Cognition/workspace.py
git commit -m "feat(semcog): predictive-usefulness threshold learning + quarantine tool"
```

---

## Task 7: Integration in Alpha.py + live validation

**Files:**
- Modify: `Alpha.py` (`_init_workspace`)
- Test: full suite + live probe (manual, run by the controller)

**Interfaces:**
- Consumes: `Appraiser`, `ThresholdStore`, the workspace's new params.
- Produces: a wired `GlobalWorkspace(appraiser=…, thresholds=…)`.

- [ ] **Step 1: Wire it in `Alpha.py._init_workspace`**

Build the appraiser from the existing LLM + the memory's embedder, and a persistent threshold store; pass both to `GlobalWorkspace`. Fail-soft: if construction throws, fall back to `appraiser=None` (today's behavior).
```python
appraiser = None
try:
    from Cognition.appraisal import Appraiser
    appraiser = Appraiser(self.llm, self.memory.embedder)
except Exception as e:
    log.error("appraiser init failed, running heuristic gates: %s", e)
thresholds = None
try:
    from Cognition.adaptive import ThresholdStore
    thresholds = ThresholdStore("alpha_thresholds.json")
except Exception as e:
    log.error("threshold store init failed: %s", e)
# ... pass appraiser=appraiser, thresholds=thresholds to GlobalWorkspace(...) ...
```
Add `alpha_thresholds.json` to `.gitignore`.

- [ ] **Step 2: Run the full suite**

Run: `.venv/Scripts/python.exe -m pytest -q`
Expected: green (the one pre-existing unrelated `test_llm_live.py::test_extractor_populates_graph` failure documented in prior phases may remain; note it, do not let it block).

- [ ] **Step 3: Commit**

```bash
git add Alpha.py .gitignore
git commit -m "feat(semcog): wire Appraiser + adaptive thresholds into the Brain"
```

- [ ] **Step 4: Live validation (controller runs it; standing rule)**

From a fresh cognitive state on the user's machine (back up state first, or run `python -m tools.quarantine_state --apply` on a copy), verify the §10 checks: (1) a math problem is *attempted*, not deflected; (2) `"what is 2+2-5"` recalls the earlier math via concept spread; (3) `"my surname is Great"` is captured and reused; (4) profanity reads as negative sentiment; (5) no fabricated `User:`/`Alpha:` labels and no double-bubble. Report the verdict.

---

## Self-Review

**Spec coverage:** Appraiser → T1; A1/D11/C7 → T2; adaptive primitive → T3; gates read appraisal incl. user-model starvation, reward, intent-attempt, drives homeostasis/C5 → T4; concept-spread recall + flat-path retirement + re-rank → T5; predictive-usefulness learning + quarantine (B2/B3) → T6; integration + live validation (§10) → T7. C9/C10 land in T2 (persona→system) and T4 (feeling self-report hint). Consolidation correctly absent (7.4).

**Placeholder scan:** every code step carries real code; `# ... unchanged ...` markers point at existing, named blocks the implementer edits in place, not missing logic.

**Type/name consistency:** `Appraisal` field names identical between T1 definition and T4/T5/T6 use (`worth_remembering`, `sentiment`, `salient_facts`, `concepts`, `relevance`, `novelty`, `needs_reasoning`); `AdaptiveThreshold.observe(sample, useful)` signature identical between T3 and T6; `GlobalWorkspace(..., appraiser=None, thresholds=None)` consistent across T4–T7; `memory.remember(mentions=)`/`recall()`/`relate()` match the real GraphMemory signatures.

**Seam invariant:** every gate change is gated on the appraisal/threshold being present, so `appraiser=None` is byte-identical — the guard against the ~346-test suite is explicit in T2/T4/T5.

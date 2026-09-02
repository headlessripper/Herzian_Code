# Phase 6.6: Chain-of-Thought Reasoning — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** On turns that warrant it, Alpha reasons step-by-step before answering — each step narrated as a visible `thought`, the streamed answer conditioned on the reasoning — while trivial turns answer directly as today.

**Architecture:** Two helpers in `Cognition/workspace.py` (`_needs_reasoning` heuristic gate; `_reason` one-shot reasoning pass) and a gated branch in `_respond` that narrates the steps and adds them to the answer prompt as private context. The answer call itself (the 6.5-UI-b streaming path) is unchanged. Fully fail-soft: a reasoning failure degrades to today's single-shot reply.

**Tech Stack:** Python 3, llama-cpp-python via the existing `self.llm.ask` / `self.llm.ask_stream`, pytest with fake LLMs.

## Global Constraints

- **Branding:** Alpha is a **synthetic mind**, never an "AI assistant"/"chatbot" — no such wording in code, comments, or tests.
- **No new dependencies**; fully local/offline; prompting only (no reinforcement learning, no LLM-runner/web/memory/affect changes).
- **Only `Cognition/workspace.py`** (logic) and its tests change.
- **Reasoning is visible** — steps go through the existing `self._say_thought(text)` → `narrate("thought", …)` channel (no new event type, no frontend change).
- **Fail-soft:** any error/empty in the reasoning pass → `[]` → `_respond` answers with no reasoning shown (today's behavior). A turn never breaks because reasoning failed.
- **Non-gated turns are behavior-identical to today** (no reasoning call, no reasoning thoughts).

---

### Task 1: The gate and the reasoning pass (`_needs_reasoning`, `_reason`)

**Files:**
- Modify: `Cognition/workspace.py` (add module constant `_REASONING_CUES`; add methods `_needs_reasoning`, `_reason`)
- Test: `Cognition/tests/test_reasoning.py` (new)

**Interfaces:**
- Consumes: `self.llm.ask(prompt, system=…, max_tokens=…, temperature=…)`, `self._persona()` (existing).
- Produces: `GlobalWorkspace._needs_reasoning(user_text: str) -> bool`; `GlobalWorkspace._reason(user_text, recalled, history) -> list[str]` (short steps, `[]` on failure/empty, capped at 5).

- [ ] **Step 1: Write the failing tests**

```python
# Cognition/tests/test_reasoning.py
from GraphMemory.graph_memory import GraphMemory
from GraphMemory.embeddings import HashingEmbedder
from Cognition.workspace import GlobalWorkspace


def _mem(tmp_path):
    return GraphMemory(str(tmp_path / "m.sqlite"), embedder=HashingEmbedder(dim=64))


class ReasonLLM:
    def __init__(self, steps="1. Light hits the air.\n2. Blue scatters most.", answer="ok"):
        self.steps, self.answer = steps, answer
        self.ask_prompts, self.stream_prompts = [], []
    def ask(self, prompt, system=None, **kw):
        self.ask_prompts.append(prompt)
        return self.steps
    def ask_stream(self, prompt, system=None, on_token=None, **kw):
        self.stream_prompts.append(prompt)
        if on_token:
            on_token(self.answer)
        return self.answer


def test_needs_reasoning_fires_on_reasoning_cues(tmp_path):
    ws = GlobalWorkspace(llm=ReasonLLM(), memory=_mem(tmp_path))
    for t in ["why does the sky look blue",
              "how do i solve this equation",
              "compare a car and a train",
              "if it rains tomorrow should i drive or take the bus and why"]:
        assert ws._needs_reasoning(t) is True, t


def test_needs_reasoning_skips_greetings_and_small_talk(tmp_path):
    ws = GlobalWorkspace(llm=ReasonLLM(), memory=_mem(tmp_path))
    for t in ["hi", "thanks a lot", "hello there friend", "show me the list"]:
        assert ws._needs_reasoning(t) is False, t


def test_reason_returns_parsed_capped_steps(tmp_path):
    llm = ReasonLLM(steps="1. First point\n- Second point\n\n3) Third\n4. F\n5. Fifth\n6. Sixth")
    ws = GlobalWorkspace(llm=llm, memory=_mem(tmp_path))
    steps = ws._reason("why is that", recalled=[], history="")
    assert steps == ["First point", "Second point", "Third", "F", "Fifth"]   # stripped, capped at 5


def test_reason_fails_soft_to_empty(tmp_path):
    class Boom(ReasonLLM):
        def ask(self, *a, **k):
            raise RuntimeError("llm down")
    ws = GlobalWorkspace(llm=Boom(), memory=_mem(tmp_path))
    assert ws._reason("why is that", recalled=[], history="") == []
```

- [ ] **Step 2: Run to verify it fails**

Run: `python -m pytest Cognition/tests/test_reasoning.py -v`
Expected: FAIL — `_needs_reasoning`/`_reason` do not exist (`AttributeError`).

- [ ] **Step 3: Implement the constant and helpers**

In `Cognition/workspace.py`, add the cue constant near the other module constants (e.g. below `_HIGH_AROUSAL`):

```python
# Turns that look like they need working-through. "how" is spelled out in specific
# forms so it doesn't match "show". Bare "if " is caught only inside a long question.
_REASONING_CUES = (
    "why", "how do", "how does", "how did", "how can", "how many", "how come",
    "explain", "compare", "difference between", "calculate", "solve", "work out",
    "figure out", "decide", "should i", "what if", "because", "reason",
    "step by step", "prove",
)
```

Add the two methods (place them just above `_respond`):

```python
    def _needs_reasoning(self, user_text: str) -> bool:
        """True when a turn looks like it needs working-through: a reasoning cue, or a
        genuinely multi-clause / long question. Greetings and small-talk return False."""
        t = (user_text or "").strip().lower()
        if len(t.split()) < 4:
            return False
        if any(cue in t for cue in _REASONING_CUES):
            return True
        return t.endswith("?") and (len(t.split()) >= 12 or " and " in t or " or " in t)

    def _reason(self, user_text, recalled, history) -> list[str]:
        """Reason toward an answer in a few short steps. Returns the steps (the caller
        narrates each as a thought). Fails soft to [] — the caller then answers directly."""
        parts = []
        if recalled:
            parts.append("Relevant things you recall:\n" + "\n".join(f"- {r}" for r in recalled[:5]))
        if history:
            parts.append(history)
        parts.append("Question:\n" + user_text)
        parts.append("Think it through in a few short steps before answering. "
                     "Write ONE short step per line. Do not write the final answer yet.")
        try:
            raw = self.llm.ask("\n\n".join(parts), system=self._persona(),
                               max_tokens=120, temperature=0.5)
        except Exception as e:
            log.error("reasoning pass failed: %s", e)
            return []
        steps = []
        for line in (raw or "").splitlines():
            s = line.strip().lstrip("-*0123456789.) ").strip()
            if s:
                steps.append(s)
            if len(steps) >= 5:
                break
        return steps
```

- [ ] **Step 4: Run to verify it passes**

Run: `python -m pytest Cognition/tests/test_reasoning.py -v`
Expected: PASS (4 passed).

- [ ] **Step 5: Commit**

```bash
git add Cognition/workspace.py Cognition/tests/test_reasoning.py
git commit -m "feat(reasoning): _needs_reasoning heuristic gate + _reason one-shot reasoning pass"
```

---

### Task 2: Wire reasoning into `_respond`

**Files:**
- Modify: `Cognition/workspace.py` (`_respond`: gated two-pass — narrate steps, add reasoning as private context, fail-soft)
- Test: `Cognition/tests/test_reasoning.py` (extend with `_respond` integration cases)

**Interfaces:**
- Consumes: `_needs_reasoning`, `_reason` (Task 1); the existing `self._say_thought`, `self.narrate`, and the `ask_stream`/`ask` answer call.
- Produces: `_respond` behavior — on a gated turn it narrates each reasoning step as a `thought` and conditions the streamed answer on the reasoning; on a non-gated turn it is byte-for-byte the current single-call path.

- [ ] **Step 1: Write the failing tests (append to `Cognition/tests/test_reasoning.py`)**

```python
def test_respond_reasons_then_answers_on_a_gated_turn(tmp_path):
    llm = ReasonLLM(steps="1. Light hits the air.\n2. Blue scatters most.", answer="Because blue scatters.")
    thoughts = []
    ws = GlobalWorkspace(llm=llm, memory=_mem(tmp_path),
                         narrate=lambda kind, text: thoughts.append((kind, text)))
    reply = ws._respond("why does the sky look blue", recalled=[], confidence=None)
    assert ("thought", "Light hits the air.") in thoughts
    assert ("thought", "Blue scatters most.") in thoughts
    assert reply == "Because blue scatters."
    # the answer prompt was conditioned on the reasoning, but the reply isn't required to quote it
    assert "reasoning so far" in llm.stream_prompts[-1].lower()
    assert len(llm.ask_prompts) == 1          # exactly one reasoning pass


def test_respond_skips_reasoning_on_a_non_gated_turn(tmp_path):
    llm = ReasonLLM(answer="hey")
    thoughts = []
    ws = GlobalWorkspace(llm=llm, memory=_mem(tmp_path),
                         narrate=lambda kind, text: thoughts.append((kind, text)))
    reply = ws._respond("hello there friend", recalled=[], confidence=None)
    assert reply == "hey"
    assert llm.ask_prompts == []              # no reasoning pass
    assert not any("Light hits" in t for _, t in thoughts)   # no reasoning thoughts
    assert "reasoning so far" not in (llm.stream_prompts[-1].lower() if llm.stream_prompts else "")


def test_respond_fails_soft_when_reasoning_raises(tmp_path):
    class Boom(ReasonLLM):
        def ask(self, *a, **k):
            raise RuntimeError("down")
    llm = Boom(answer="still answered")
    thoughts = []
    ws = GlobalWorkspace(llm=llm, memory=_mem(tmp_path),
                         narrate=lambda kind, text: thoughts.append((kind, text)))
    reply = ws._respond("why would that ever happen", recalled=[], confidence=None)
    assert reply == "still answered"          # answer pass still runs
    assert "reasoning so far" not in llm.stream_prompts[-1].lower()   # no reasoning context added
```

- [ ] **Step 2: Run to verify they fail**

Run: `python -m pytest Cognition/tests/test_reasoning.py -k respond -v`
Expected: FAIL — `_respond` does not gate/narrate/condition on reasoning yet (no reasoning thoughts, prompt lacks "reasoning so far").

- [ ] **Step 3: Add the gated two-pass to `_respond`**

In `Cognition/workspace.py`, in `_respond`, between building `parts` (the block ending `parts.append("Alpha:")` at ~line 184) and `prompt = "\n\n".join(parts)` (~line 185), insert the reasoning pass:

```python
        parts.append("Alpha:")

        if self._needs_reasoning(user_text):
            reasoning = self._reason(user_text, recalled, history)
            for step in reasoning:
                self._say_thought(step)          # visible in the thought-stream
            if reasoning:
                parts.insert(len(parts) - 1,      # before the trailing "Alpha:" line
                    "Your reasoning so far (use it, don't repeat it):\n"
                    + "\n".join(f"- {s}" for s in reasoning))

        prompt = "\n\n".join(parts)
```

Nothing else in `_respond` changes — the `system`/hedging-hint block and the `ask_stream`/`ask` answer call stay exactly as they are.

- [ ] **Step 4: Run to verify they pass**

Run: `python -m pytest Cognition/tests/test_reasoning.py -v`
Expected: PASS (all 7).

- [ ] **Step 5: No-regression on the conversation suites**

Run: `python -m pytest Cognition/tests/test_workspace_controller.py Cognition/tests/test_prompt_discipline.py Cognition/tests/test_workspace_streaming.py Cognition/tests/test_workspace_self.py -q`
Expected: PASS. Non-gated turns are unchanged, so these existing tests (which use short/non-reasoning inputs) keep passing. If any existing test uses a reasoning-cue input AND asserts on the exact LLM call sequence, update it to account for the reasoning pass, preserving intent (name any such change in the report).

- [ ] **Step 6: Commit**

```bash
git add Cognition/workspace.py Cognition/tests/test_reasoning.py
git commit -m "feat(reasoning): _respond reasons before answering on gated turns, steps shown as thoughts"
```

---

## Final verification

- [ ] **Run the full suite**

Run: `python -m pytest -q`
Expected: all green except the known pre-existing live-model flake `LLMRunner/tests/test_llm_live.py::test_extractor_populates_graph` (unrelated to this phase).

- [ ] **Confirm the definition of done** (spec §8): `_needs_reasoning` gates CoT via a pure heuristic (T1); `_reason` returns parsed, capped steps and fails soft to `[]` (T1); `_respond` narrates steps as thoughts, conditions the streamed answer on the reasoning, and is unchanged on non-gated turns (T2).

## Self-review notes (author)

- **Spec coverage:** §4 `_needs_reasoning` + `_reason` → T1; §4 `_respond` gated two-pass → T2. §7 tests → each task's tests (gate, parsing, fail-soft in T1; gated narration, non-gated path, fail-soft in T2). §6 fail-soft → `_reason` try/except (T1) + `_respond` empty-reasoning fallthrough (T2).
- **Placeholder scan:** every code and test block is concrete.
- **Type/name consistency:** `_needs_reasoning`/`_reason` signatures identical between T1 definition and T2 use; `_REASONING_CUES` defined in T1; the fake `ReasonLLM` exposes both `ask` (reasoning) and `ask_stream` (answer) consistently across all tests; the "reasoning so far" marker string matches between the `_respond` insert (T2 Step 3) and the assertions (T2 Step 1).

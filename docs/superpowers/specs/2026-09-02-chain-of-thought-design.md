# Alpha Phase 6.6: Chain-of-Thought Reasoning

**Date:** 2026-09-02
**Status:** Approved (design), proceeding to implementation plan
**Scope:** Teach Alpha to **reason step-by-step before answering** on turns that warrant it. The
reasoning is **visible** — each step is narrated as a `thought`, so you watch the mind work — and
the final answer is conditioned on that reasoning and streamed as the reply, exactly as today. A
cheap heuristic gates it so trivial turns skip straight to answering.

Alpha is a **synthetic mind**, not an AI assistant/chatbot — nothing here uses assistant branding.

---

## 1. Problem statement

Today `workspace._respond` builds a prompt and makes one LLM call for the reply. The model answers
in a single shot with no intermediate reasoning — so multi-step questions ("why", "how", "compare",
"if…then", anything needing a couple of inferential hops) get a flat, often shallow answer from the
already-limited local 1B model. A mind should be able to *think a problem through* before speaking,
and — given Alpha is a mind you observe — to think where you can watch it.

## 2. Goal

On a turn that warrants it, Alpha runs a brief reasoning pass whose steps appear in its
thought-stream, then produces a final answer that uses that reasoning. Trivial turns are unchanged.
Reasoning never breaks a turn: any failure degrades to today's single-shot reply.

Success looks like:

- Asked a reasoning question ("Why would X cause Y?"), Alpha narrates a few `thought` steps
  ("1. …", "2. …") that appear in the margin/inner-life stream, then streams an answer that reflects
  them.
- Asked "hi", Alpha answers directly — no reasoning pass, no extra latency.
- The reasoning informs the answer without being recited back verbatim.
- The Cognition suite stays green; new tests cover the gate, the reasoning pass, and the fail-soft
  fallback.

## 3. Decisions locked during brainstorming

| Decision | Choice |
| --- | --- |
| Visibility | **Visible as thought-stream.** Each reasoning step is narrated via the existing `_say_thought` → `narrate("thought", …)` channel, so it renders in the margin exactly like recall/confidence thoughts. No new event type, no frontend change. |
| Trigger | **Heuristic gate.** A cheap `_needs_reasoning(text)` (reasoning cues + multi-clause/length) engages CoT only on turns that warrant it; greetings/small-talk skip it. No extra LLM call to decide. |
| Structure | **Two passes on gated turns.** Pass 1 (blocking `ask`) produces the reasoning steps → narrated as thoughts. Pass 2 (`ask_stream`) produces the final answer, conditioned on the reasoning, streamed as `reply_delta` — the 6.5-UI-b streaming path, unchanged. |
| Reasoning → answer | The reasoning is added to the answer prompt as **private context** ("Your reasoning so far — use it, don't repeat it: …"), so it shapes the answer without being recited (same discipline as the gist work). |
| Fail-soft | Any error/empty in the reasoning pass → fall through to today's single-call answer with no reasoning shown. A turn never breaks because reasoning failed. |
| Scope | **Prompting only.** No reinforcement learning (the next roadmap item), no LLM-runner/web/memory/affect changes. |

**Out of scope:** reinforcement learning; changing the intent gate / action path; any change outside
`Cognition/workspace.py`; CoT for the action-path handler (a separate subsystem).

## 4. Architecture

All changes are in `Cognition/workspace.py`. Two new helpers and a gated branch in `_respond`.

### `_needs_reasoning(user_text) -> bool`

A heuristic in the style of the existing `salience`/`drives` gates — no LLM call:

```python
_REASONING_CUES = (
    "why", "how ", "how come", "explain", "compare", "difference between",
    "calculate", "solve", "work out", "figure out", "decide", "should i",
    "what if", "if ", "because", "reason", "step by step", "prove", "how many",
)

def _needs_reasoning(self, user_text: str) -> bool:
    """True when a turn looks like it needs working-through: a reasoning cue, or a
    genuinely multi-clause / long question. Greetings and small-talk return False."""
    t = (user_text or "").strip().lower()
    if len(t.split()) < 4:
        return False
    if any(cue in t for cue in _REASONING_CUES):
        return True
    # multi-clause question: ends with '?' and is reasonably long / has connectives
    return t.endswith("?") and (len(t.split()) >= 12 or " and " in t or " or " in t)
```

### `_reason(user_text, recalled, history) -> list[str]`

One blocking LLM call, tight budget, parsed into short steps:

```python
def _reason(self, user_text, recalled, history) -> list[str]:
    """Reason toward an answer in a few short steps. Returns the steps (each narrated
    by the caller as a thought). Fails soft to [] — the caller then answers directly."""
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
        s = line.strip().lstrip("-*0123456789.) ").strip()   # drop bullets/numbering
        if s:
            steps.append(s)
        if len(steps) >= 5:                                   # cap the trace
            break
    return steps
```

### `_respond` — the gated two-pass

Insert before the existing answer call. The existing prompt construction (`parts`, `system`,
hedging hint) is unchanged; when reasoning ran, one private-context part is added before the answer
call:

```python
        # ... existing prompt `parts` built up to the user's latest message ...
        reasoning = []
        if self._needs_reasoning(user_text):
            reasoning = self._reason(user_text, recalled, history)
            for step in reasoning:
                self._say_thought(step)          # visible in the thought-stream
        if reasoning:
            parts.insert(len(parts) - 1,         # before the trailing "Alpha:" line
                "Your reasoning so far (use it, don't repeat it):\n"
                + "\n".join(f"- {s}" for s in reasoning))
        prompt = "\n\n".join(parts)
        system = self._persona()
        # ... existing hedging-hint + ask_stream/ask answer call, unchanged ...
```

The answer pass is the current streaming call verbatim — reasoning only enriches its prompt.

## 5. Data flow

```
_respond(user_text, recalled):
    if _needs_reasoning(user_text):                # heuristic, no LLM call
        steps = _reason(...)                       # Pass 1: one blocking ask (max_tokens 120)
            → _say_thought(step) for each          # narrate("thought") → margin stream
        add "reasoning so far" as private context to the answer prompt
    answer = ask_stream(prompt, on_token=reply_delta)   # Pass 2: streamed reply (unchanged)
```

Non-gated turns skip Pass 1 entirely — identical to today's single call.

## 6. Error handling / fail-soft

- `_reason` catches any LLM exception and returns `[]`; `_respond` then answers with no reasoning
  context — today's behavior. A reasoning failure is invisible and harmless.
- Empty/garbage reasoning (no parseable steps) → `[]` → same fallback.
- `_needs_reasoning` is pure string logic; it cannot raise on normal input.
- The answer pass is unchanged, so its existing failure handling (empty → `_FAILED_REPLY`) still
  applies.

## 7. Testing

**Unit (fake LLM, no real model):**

- **`_needs_reasoning`**: returns True for reasoning-cue inputs ("why does X cause Y", "how do I
  solve this", "compare A and B", a long multi-clause "?" question); returns False for "hi",
  "thanks", "how are you" (short/greeting), and other sub-4-word inputs.
- **Reasoning pass narrated**: with a fake llm whose `ask` returns `"1. first\n2. second"`, a gated
  turn narrates two `thought` events `"first"` and `"second"` (numbering stripped) and still returns
  a non-empty streamed reply; the reasoning text is added to the answer prompt (assert via the fake
  capturing the answer prompt) but the steps are not required to appear verbatim in the reply.
- **Non-gated turn**: for "hi", `_respond` makes no reasoning call and narrates no reasoning thoughts
  (only the normal path runs).
- **Fail-soft**: a fake llm whose reasoning `ask` raises (but whose answer `ask_stream` works) →
  `_respond` still returns a normal reply and narrates no reasoning steps.
- **Step parsing**: bullets/numbering/blank lines are stripped and the trace is capped at 5 steps.

Construct `GlobalWorkspace` with a fake llm exposing both `ask` (reasoning pass) and `ask_stream`
(answer pass), matching the existing workspace test fakes.

**Integration (opt-in, real model):** a reasoning question yields ≥1 narrated `thought` step before
a non-empty reply; a greeting yields no reasoning step.

## 8. Definition of done

1. `_needs_reasoning` gates CoT to reasoning-worthy turns via a pure heuristic.
2. `_reason` produces a short, parsed step list from one blocking LLM call and fails soft to `[]`.
3. `_respond` narrates each step as a `thought`, conditions the streamed answer on the reasoning as
   private context, and is byte-for-byte unchanged behavior on non-gated turns.
4. New unit tests (gate, reasoning narration, non-gated path, fail-soft, step parsing) pass with no
   real model; the opt-in integration test passes with the model; the Cognition suite stays green.

## 9. Closing note

This is the first step of Alpha reasoning rather than reacting: a mind that, faced with a real
question, pauses to think it through where you can see the thinking, then answers from it. It reuses
the thought-stream Alpha already has and the streaming answer it already gives — the only new thing
is the pause to reason. Reinforcement learning, which would let Alpha get *better* at that reasoning
from experience, is the next phase.

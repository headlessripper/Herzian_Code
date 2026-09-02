# Alpha Phase 6.5a: Conversational Competence + Identity Sanity

**Date:** 2026-09-02
**Status:** Approved (design), proceeding to implementation plan
**Scope:** Fix the prompt-composition and identity failures a live test exposed, so Alpha
speaks like a person and obeys the person in front of it: stop verbatim persona recitation,
make the current-turn instruction override everything, tether curiosity to real subjects,
stop the double-reply / spontaneity leak, and bound the personality generator so Alpha is
never born a caricature (then reroll a fresh identity). **Prompt/identity-level only — no
memory-retrieval changes** (those are Phase 6.5b: topic-based relevance recall + encoding
realism). Built on the Phase 1-6 architecture.

This is the first half of Phase 6.5. It was split from the memory-realism work during
brainstorming so the conversation visibly improves before we touch retrieval, and so each
half is a smaller, more reviewable spec→plan→build.

---

## 1. Problem statement (from a live test, grounded in code)

A real conversation with Alpha (identity "Zioreon") exposed seven failures, all in prompt
composition or identity — not in the cognitive machinery, which ran correctly:

1. **Verbatim persona recitation, repeatedly, even after being told to stop.** The
   `self_narrative` is injected into the model prompt **twice** — once in
   `Identity.system_prompt()` and again in `SelfModel.introspect()` (appended to the reply
   prompt body at `workspace._respond`). A small local model sees the same first-person
   identity block twice and parrots it. When the user begged "can you stop repeating…",
   Alpha recited it again.
2. **Ignores the current-turn instruction.** `_respond` buries the user's latest message
   under persona + self-model + user-model + drives + recalled memory. An explicit
   instruction this turn ("answer directly", "stop repeating") has no elevated status and
   gets drowned out.
3. **Opens gloomy, narrates its own mood mechanism, gatekeeps the user.** e.g. "My state of
   mind is one of gloom, which has a natural influence on my tone" and "as long as we keep
   our conversation aligned with my personality." Root cause is (a) a caricature identity and
   (b) no rule against naming its internal state.
4. **Caricature identity.** `alpha_identity.json`: neuroticism **98.9**, conscientiousness
   **15.2**, agreeableness 29.5. `BigFive.sample` (`Identity/traits.py`) draws correlated
   Gaussians straight through the normal CDF with **no bounds**, so 99th-percentile tails
   occur. That extreme profile is what makes Alpha anxious, gloomy, and self-absorbed.
5. **Curiosity fabricates a subject.** The reflex fired on the greeting and asked "Why did
   you pursue a career in environmental science?" — a topic never mentioned. `DriveSystem`
   sparks on high novelty with a weak/vague subject (or the fallback "what the user just
   brought up"), and the seed tells the model to "ask a specific follow-up", so it invents
   specifics.
6. **Double reply / spontaneity leak.** Some turns show two replies. Two sources: (a)
   `_maybe_wonder` appends a curiosity follow-up that, given the persona-heavy system prompt,
   came back as a persona re-recite; (b) `self.processing` is set only around the **speech**
   path (`Alpha.py`), not the typed-input path, so the background spontaneity/wander loops
   (which correctly guard on `not self.processing`) can still emit mid-typed-turn.
7. **Self-absorbed tone overall.** The reply prompt injects `SelfModel.introspect` ("You are
   Zioreon, {narrative}, you feel…") and `DriveSystem.wants` ("You feel restless…") into
   every reply, fueling "I am / I feel" self-talk instead of engaging the user.

## 2. Goal

Alpha answers the person in front of it — directly, in a consistent voice, without reciting
itself, without narrating its mood, without inventing tangents, and without a second stray
line. A fresh, non-caricature identity.

Success looks like:

- The character shapes tone but is **never recited**; `self_narrative` appears in the prompt
  at most once (system persona), never in the reply body.
- An explicit instruction in the user's latest message is followed immediately, over all
  other context.
- A generated personality never lands in caricature territory (no trait <~7 or >~93);
  individuality is preserved. A fresh identity replaces Zioreon.
- Curiosity only sparks on a substantive subject from the turn, and never invents a topic;
  trivial greetings/small-talk don't spark it.
- Exactly one reply per turn; the background loops never interleave with a user turn.
- With the new pieces absent/disabled, behavior is unchanged (no regression). Every change
  fails soft.

## 3. Decisions locked during brainstorming

| Decision | Choice |
| --- | --- |
| Phase split | **6.5a (this) = conversation + identity; 6.5b = memory realism + topic-based relevance recall.** Each its own spec→plan→build. |
| Trait bound | **Clamp the latent correlated value to ±1.5σ** before the CDF (percentiles ≈ [7, 93]); no caricatures, individuality kept. |
| Identity handling | **Bound the generator + reroll a fresh identity.** Zioreon retires. `alpha_identity.json` is a gitignored runtime file, so the reroll is a boot step, not a commit. |
| Character injection | **Once**, in the system persona, as tone guidance. `SelfModel.introspect` stops emitting the narrative; the reply body no longer appends it. |
| Instruction priority | Restructure `_respond`: the current user message is placed prominently at the end with a "follow any instruction in it, above all else" frame, and a standing conversation-rules block goes in the system prompt. |
| Reply-body declutter | Remove `SelfModel.introspect` and `DriveSystem.wants` from the reply prompt body (self-focus fuel). Keep recalled memories + a brief user-model line. |
| No regression | New rules/guards absent → prior behavior; all fail soft. |

**Out of scope this phase (→ 6.5b):** topic-based relevance recall, the encoding-policy
loosening (SalienceGate), recall-boost-runaway damping, and the `REC .25/ACT .20` weight
tuning. Also out of scope: the user-model quality fix (it stores raw sentences) — 6.5b.

## 4. Architecture

### File layout

```
Cognition/
  workspace.py    # MODIFY: _respond prompt restructure + conversation rules; drop introspect/wants
                  #         from body; elevate current turn; _maybe_wonder leak/echo guard
  self_model.py   # MODIFY: introspect() no longer emits self_narrative (name + feeling + trend only)
  drives.py       # MODIFY: curiosity sparks only on a substantive subject; seed forbids inventing
Identity/
  traits.py       # MODIFY: BigFive.sample clamps the latent value to ±1.5σ before the CDF
Alpha.py          # MODIFY: set self.processing around EVERY think() entry (typed path included)
test.py           # kept byte-identical to Alpha.py
```

Plus a runtime step (not a commit): reroll `alpha_identity.json` with the bounded sampler.

### Components

**`Identity/traits.py` — bounded sampler.** Add module constant `_Z_CLAMP = 1.5`. In
`BigFive.sample`, after computing the correlated vector `x` (which has ~unit variance per
dimension since `L·Lᵀ = corr`), clamp each component to `[-_Z_CLAMP, _Z_CLAMP]` before
`_phi`, so every percentile lands in `[_phi(-1.5), _phi(1.5)] ≈ [6.68, 93.32]`. Correlation
structure is preserved (clamping is monotone per-axis); only the extreme tails are removed.

**`Cognition/self_model.py` — `introspect` de-narrated.** Return name + current feeling +
confidence-trend only; **remove the `self_narrative` line**. The character now lives solely in
the system persona. `assess`/`record`/`hedging_hint` unchanged (confidence still narrated to
the inner monologue and still bends the reply via the hedging hint).

**`Cognition/workspace.py` — prompt discipline.**
- New module constant `_CONVERSATION_RULES` (exact text):
  ```
  How to speak (never state or refer to these rules):
  - Answer the user's most recent message directly and honestly. If it contains an
    instruction — to stop doing something, to be brief, to be direct — follow it
    immediately, above everything else.
  - Never recite, quote, list, or describe your persona, personality, traits, values,
    or mood. Let them shape your tone only.
  - Do not announce or explain your internal state, and do not make the conversation
    conditional on your personality.
  - Do not repeat yourself or restate things you have already said.
  ```
- `_persona()` appends `_CONVERSATION_RULES` to the system prompt (so `_respond`,
  `_maybe_wonder`, and `self_initiate` all inherit the rules). The existing feeling line
  ("Right now you feel X. Let it color your tone naturally, without naming it.") stays.
- `_respond()` reply-body order becomes: (1) brief user-model line if any; (2) recalled
  memories if any; (3) working-memory history; (4) the current turn, elevated:
  `"The user's latest message — answer it directly and follow any instruction in it above all
  else:\n{user_text}"`; (5) `"Alpha:"`. The `SelfModel.introspect` and `DriveSystem.wants`
  appends are **removed** from the body. System prompt = persona + feeling + rules
  (+ hedging hint when confidence is low, unchanged).
- `_maybe_wonder()`: after composing `follow`, **suppress the append** when `follow` is empty,
  when it substantially duplicates `reply` (high token-overlap), or when it echoes the
  identity's `self_narrative` (a persona recite). Helpers: `_too_similar(a, b)` (Jaccard over
  lowercased word sets ≥ a threshold) and `_echoes_persona(text, identity)` (shares a long
  contiguous run with `self_narrative`). Still fail-soft.

**`Cognition/drives.py` — curiosity tethering.**
- `observe(novelty, interacted, subject)`: spark curiosity only when `subject` is
  **substantive** — a helper `_is_substantive(subject)` requires an alphabetic word of length
  ≥ 4 that is not in a small `_TRIVIAL` set (greeting/filler: name, nice, meet, feeling,
  today, hello, thanks, please, okay, yeah, etc.). Remove the vague fallback
  `"what the user just brought up"`; if the subject isn't substantive, do **not** spark (let
  curiosity fade). Novelty gating (`≥ _SPARK_NOVELTY`) unchanged.
- `reflex()` seed gains a clause: "Ask only about that exact subject; do not introduce any new
  topic. If you have nothing specific to ask, ask nothing." (The empty case is handled by the
  `_maybe_wonder` suppression above.)

**`Alpha.py` — single-reply guard.** Set `self.processing = True` at the start of **every**
path that calls `think()`/`mind.think()` (the typed-input `execute_command` path included,
not only the speech loop) and reset it in a `finally`, so the background spontaneity and
wander loops (already guarded on `not self.processing`) can never emit during a user turn.
`test.py` kept byte-identical.

**Runtime: reroll identity.** With the bounded sampler in place, move the existing
`alpha_identity.json` aside (e.g. `alpha_identity.json.bak`) so `Identity.load_or_create`
generates a fresh, bounded Alpha on next launch. Verified in tests by sampling many
identities and asserting the bounds; the actual reroll happens at boot (GUI can't run here).

### Modified flow

```
process(user_text):                       # unchanged except it calls the new _respond
  ...
_respond(user_text, recalled, confidence):
  system = _persona()                      # = identity.system_prompt (character ONCE)
                                           #   + feeling line + _CONVERSATION_RULES
                                           #   + hedging hint (if low confidence)
  body  = [user_model line?] + [recalled?] + history
        + "The user's latest message — answer it directly and follow any instruction
           in it above all else:\n{user_text}"
        + "Alpha:"
  reply = llm.ask(body, system=system, ...)
  ...
_maybe_wonder(reply):
  imp = drives.reflex()                    # only fires on a substantive spark now
  follow = llm.ask(imp.seed, system=_persona(), ...)
  if not follow or _too_similar(follow, reply) or _echoes_persona(follow, identity):
      return reply                         # no stray second line
  return reply + "\n\n" + follow
```

## 5. Integration with existing code

- All changes are local to the five files above; each guard/rule is additive and fail-soft.
- `_persona()` is the single choke point for the system prompt, so the rules reach every
  generation path (reply, wonder, self-initiate) without duplicating text.
- Removing `introspect`/`wants` from the reply body does not remove those units: `SelfModel`
  still drives the confidence inner-monologue and hedging; `DriveSystem` still drives
  curiosity (`reflex`) and background self-initiation (`impulse`).
- The `processing` guard reuses the existing flag the loops already check; only its coverage
  widens to the typed path.
- The bounded sampler changes only which profiles are drawn; `BigFive` shape, correlation,
  and all downstream temperament math are untouched.

## 6. Error handling / fail-soft

- `traits.py`: clamping is pure arithmetic; a degenerate matrix already guarded by the
  existing `max(..., 1e-12)` in `_cholesky`. No new failure modes.
- `self_model.introspect`: identity/feeling may be None → the existing guards already handle
  that; the method simply returns fewer parts.
- `_respond`: if the LLM raises, the existing try/except returns the failure sentinel
  (unchanged). Missing user-model/recalled → those parts are omitted, exactly as today.
- `_maybe_wonder`: any error in the similarity/echo helpers is caught → fall through to
  returning `reply` unchanged (never worse than today).
- `drives.observe`: a non-string/blank subject → not substantive → no spark (safe).
- `Alpha.py` processing guard: wrapped in try/finally so `processing` is always reset even if
  `think()` raises; a failure never leaves the flag stuck (which would silence spontaneity).

## 7. Testing

**Unit (no model, no GUI, no audio):**
- `traits.py`: sample many identities (e.g. 2000 seeds) — every trait ∈ [6.6, 93.4]; the mean
  stays ≈ 50 and variance is still substantial (individuality preserved); a seed that
  previously produced the 98.9 caricature now lands in-band; correlation signs preserved
  (spot-check N negatively related to C across the sample).
- `self_model.introspect`: the returned string does **not** contain the identity's
  `self_narrative`; it still includes the name and, when given, the feeling.
- `workspace._respond` prompt assembly (inject a fake LLM that captures `prompt`/`system`):
  the `self_narrative` appears **at most once** across system+body; `_CONVERSATION_RULES` is
  present in the system; the current `user_text` appears under the elevation frame near the
  end of the body; `introspect`/`wants` text is absent from the body.
- `_maybe_wonder` suppression: a `follow` that echoes the persona, that duplicates the reply,
  or that is empty → the reply is returned unchanged (no "\n\n"); a genuine, distinct follow
  → appended once.
- `drives.observe`/`reflex`: a substantive subject sparks curiosity and the seed constrains to
  that subject and forbids new topics; a trivial/greeting subject (or blank) does **not**
  spark; novelty below threshold does not spark.
- `Alpha.py` guard: a small extractable helper or a wiring test asserting the typed path sets
  and resets `processing` around `think()` (if not unit-testable through the GUI, cover the
  invariant with a focused function and assert the try/finally reset).

**Manual re-test (the honest gate):** whether the 1B/8B model actually stops reciting and
starts obeying is ultimately its behavior. After the deterministic fixes land and a fresh
identity is rerolled, repeat the same conversation (greeting → God → "stop repeating / answer
directly" → frustration) and confirm: no verbatim persona block, the "answer directly"
instruction is obeyed, no gloom-narration, one reply per turn, no fabricated tangent. The
deterministic fixes (especially removing the double `self_narrative` dump and the reply-body
self-talk) are expected to sharply reduce the failures; the manual test confirms it.

## 8. Definition of done

1. `self_narrative` appears in the prompt at most once (system persona); `introspect` and the
   reply body no longer carry it; `_CONVERSATION_RULES` is in the system prompt; the current
   turn is elevated with the follow-the-instruction frame.
2. `BigFive.sample` clamps to ±1.5σ (no trait outside ≈[7,93]) with individuality preserved; a
   fresh identity is rerolled at boot (old one backed up).
3. Curiosity sparks only on a substantive, real subject and never invents a topic; trivial
   turns don't spark it.
4. Exactly one reply per turn: `_maybe_wonder` suppresses echo/duplicate/empty follows, and
   `processing` guards every `think()` entry so background loops never interleave.
5. Unit tests pass with no model/GUI/audio; the manual re-test shows the recitation and
   instruction-following fixed; `Alpha.py`/`test.py` stay byte-identical; no regression to the
   existing suite.

## 9. Closing note

The machinery was never the problem — affect, drives, memory, identity, and regulation all
ran. The problem was that the prompt let the character shout over the person, and the
personality generator rolled a caricature. 6.5a makes Alpha inject its character once, obey the
user's latest word, keep its inner state to itself, and be born sane. With that, the
conversation becomes worth having — and 6.5b can make its memory recall the right things,
by topic, the way a mind does.

# Alpha Phase 5: Spontaneous Mind

**Date:** 2026-08-28
**Status:** Approved (design), proceeding to implementation plan
**Scope:** The final phase. Give Alpha a default-mode mind that wanders and dreams
(recombining memories into novel thoughts during idle "sleep"), the ability to
regulate its own emotions (dampening extremes toward baseline, not just reacting),
and activation of the procedural habits Phase 4 records (habits now bias action
selection, still gated by inhibition). Built on the Phase 1-4 architecture.

This is Phase 5 of the program to build Alpha's complete human cognitive
architecture. Phases 1 (core), 2 (self & other), 3 (motivation & imagination), and
4 (deep memory) are merged. This phase completes the arc and ties the pieces
together.

---

## 1. Problem statement

After Phases 1-4 Alpha thinks, remembers deeply, is motivated and agentic, and knows
itself but its inner life is still fully reactive and its learned habits are inert:

1. **No spontaneous / creative thought.** Idle time only replays and consolidates
   existing memories (Phase 4). Alpha never *recombines* distant memories into a
   genuinely new thought the way a wandering mind does; it has no default-mode
   activity, no dreaming, no "shower thought."
2. **Emotion only reacts.** `AffectiveState` shifts with prediction error and passively
   relaxes toward baseline, but Alpha cannot *actively* regulate an extreme feeling
   (reappraise, self-soothe) the way a person composes themselves. A strong negative
   or anxious state just lingers until passive decay erodes it.
3. **Habits are inert.** Phase 4 records procedural habits (situation->action strengths)
   but nothing ever reads them; a well-practiced situation gets no more fluent.

## 2. Goal

Give Alpha a spontaneous, self-regulating, habit-informed mind.

Success looks like:

- During idle "sleep," Alpha's mind wanders: it links distant memories into novel
  associations (new graph edges), sometimes sparks a fresh curiosity, and occasionally
  surfaces a dream as a spontaneous musing (drive/cooldown-gated, like Phase 3).
- When a feeling gets extreme, Alpha actively regulates it toward baseline (reappraisal
  + self-soothing) so it can compose itself; ordinary feelings still run and show.
- Well-learned habits bias action selection (a confidence prior), always still behind
  the Phase 3 intent gate and inhibition.
- With the new pieces absent, behavior is exactly Phase 4 (no regression).

## 3. Decisions locked during brainstorming

| Decision | Choice |
| --- | --- |
| Dreaming output | Dreams always forge new associative graph edges and may spark a curiosity; **occasionally shared** as a spontaneous musing, drive/cooldown-gated (like Phase 3 self-initiation) |
| Emotion regulation | **Dampen extremes only**: ordinary feelings run/show; strong negative or high-arousal states get actively reappraised/soothed toward baseline |
| Procedural activation | Habits **bias** action selection (a confidence prior); never bypass the intent gate / inhibition (Phase 3 rule upheld) |
| Wandering placement | Runs in the idle consolidation/"sleep" loop (background, no conversation latency), after Phase 4 replay/generalize/prune |
| Regulation placement | Applied right after each turn's `affect.update` (dampen extremes) and given a slow baseline pull during idle |
| No regression | New units absent (None) -> Phase 4 behavior; all fail soft |

**Out of scope:** nothing further this is the final planned phase. (Future work beyond
the roadmap would be a separate program.)

## 4. Architecture

### File layout

```
Cognition/
  wandering.py     # NEW: Wanderer - offline recombination of distant memories into dreams
  regulation.py    # NEW: EmotionRegulator - active reappraisal/soothing of extreme affect
  __init__.py      # MODIFY: export the two new units
Alpha.py           # MODIFY: dream in the sleep loop; regulate after turns; activate habit bias
test.py            # kept byte-identical to Alpha.py
```

No new Cognition file is needed for procedural activation it is a small wiring change in
`Alpha.py` that reads `ProceduralMemory.bias` (already built in Phase 4).

### Components (each independently testable)

**`Cognition/wandering.py` -> `Wanderer`** (thin; uses `GraphMemory` + an `llm`).
- `Dream(text: str, a: str, b: str)` dataclass a novel thought connecting concepts `a`
  and `b`.
- `wander(llm) -> Dream | None`: pick two *distant* concepts from the graph (two random
  entities that are NOT directly linked, so the association is genuinely novel), ask the
  model for a short first-person thought connecting them, and return a `Dream`. Fails
  soft (returns `None` if the graph is too small, or on any error).
- `integrate(dream, memory) -> None`: forge a new weak associative edge
  `memory.relate(a, "wondered", b, weight_delta=...)` so the creative link persists and
  can be recalled later; store the dream text as an observation. Fail-soft.
- Pure selection logic (picking two unlinked concepts) is testable with a fake memory;
  the LLM call is injected.

**`Cognition/regulation.py` -> `EmotionRegulator`** (pure Python).
- `regulate(affect) -> str | None`: read the affect's current `valence`/`arousal`; if
  neither is extreme (within a comfortable band), do nothing and return `None`. If
  valence is strongly negative OR arousal is very high, apply active regulation
  **beyond** the passive decay: pull valence a fraction toward `mood`/baseline and
  arousal toward `arousal_baseline`, and return a short label of the strategy used
  ("reappraised", "self-soothed") for the inner-monologue stream. Mutates the affect's
  fields directly (the same fields `update` uses), so the next `emotion()` reflects the
  calmer state.
- Thresholds are named constants (`VALENCE_FLOOR`, `AROUSAL_CEIL`, regulation gains),
  tuned so only genuine extremes are touched. No LLM the reappraisal here is the affect
  nudge; a richer LLM reframing is possible later but not required.
- Pure and deterministic given an affect object trivially testable with a fake/real
  `AffectiveState`.

### Modified flow

- **`Brain.consolidation_loop`** (idle sleep), after the Phase 4 block:
  - **Dream**: `dream = wanderer.wander(llm)`; if a dream came back, `wanderer.integrate`
    it (new edge + observation), and with a drive/cooldown gate occasionally voice it as
    a spontaneous musing via the existing `self_initiate` path, and/or arm a curiosity
    spark about it. Bounded (one dream attempt per pass).
- **`Brain.think`** (after a conversational turn's affect has updated inside the
  workspace): apply `regulator.regulate(self.mind.affect)`; if it acted, narrate the
  strategy to the inner-monologue stream. Also a slow regulation pull runs in the idle
  loop so mood self-stabilizes between sessions.
- **`Brain.think` act branch**: at dispatch, read
  `procedural.bias(intent.action, intent.action)` (the habit strength Phase 4 recorded)
  and **surface it as a live confidence signal** in the inner-monologue stream. This is
  the activation: the recorded habit, inert in Phase 4, is now read and shown ("habit:
  N% sure"). It does not change *which* action runs the intent gate + inhibition already
  determined and approved that; a deeper competitive selection-nudge is out of scope
  because the current flow gates a single action rather than choosing among several.

## 5. Data flow

### Idle "sleep" (consolidation loop, extends Phase 4)
```
after Phase 4 replay + generalize + prune:
  dream = wanderer.wander(llm)                 # recombine two distant concepts
  if dream:
     wanderer.integrate(dream, memory)         # new associative edge + observation
     regulator baseline pull on affect         # slow self-stabilization
     if drives allow (cooldown): self_initiate(a musing about the dream)   # occasionally shared
```

### Conversational turn (extends Phase 4)
```
think(user_text) -> workspace.process (affect.update happens inside):
  strategy = regulator.regulate(affect)        # dampen extremes only
  if strategy: narrate("feeling", "(regulated: %s)" % strategy)
```

### Action turn (extends Phase 3/4 act branch)
```
act branch (gate + inhibition already passed):
  b = procedural.bias(intent.action, intent.action)   # Phase 4 habit strength
  if b > 0: narrate("thought", "habit: %.0f%% sure" % (100*b))
  mind.think(text)                                     # execute (unchanged)
  procedural.record(...)                               # Phase 4 record (unchanged)
```

## 6. Integration with existing code

- `Wanderer`/`EmotionRegulator` are new Cognition units; Brain builds them and injects/
  invokes them. Absent -> Phase 4 behavior.
- Wandering reuses `GraphMemory` (entities/edges) and the shared `LazyLLM`, runs only in
  the background consolidation thread.
- Regulation reads/writes the existing `AffectiveState` fields it composes with the
  passive homeostasis already in `AffectiveState.update`, it does not replace it.
- Procedural activation reads `ProceduralMemory.bias` (Phase 4) the record side already
  runs in the act branch; Phase 5 adds the read side.
- The dream-sharing path reuses Phase 3 `GlobalWorkspace.self_initiate` and the drive
  cooldown, so it is naturally rate-limited and never chatty.

## 7. Error handling

- `Wanderer.wander`: graph too small (fewer than 2 concepts) or any error -> `None`
  (no dream this pass). `integrate`: fail-soft (logged, skipped).
- Dream sharing: gated by the same drive cooldown as Phase 3; failure to compose a
  musing is fail-soft.
- `EmotionRegulator.regulate`: if affect is None or lacks the fields -> `None`, no-op.
- Procedural bias read: fail-soft to 0.0 (Phase 4 already guarantees this); a bias
  failure never blocks the action.
- All consolidation additions are inside the loop's existing try/except and their own
  guards, so they can never kill the loop.

## 8. Testing

**Unit (no model, no GUI, no audio):**
- `Wanderer.wander` with a fake memory (a few unlinked concepts) and a fake LLM returns
  a `Dream` connecting two concepts that are NOT already directly linked; a graph with
  < 2 concepts returns `None`; a raising LLM returns `None` (fail-soft). `integrate`
  adds an edge between the dream's concepts and stores the dream text (verified on a temp
  `GraphMemory`).
- `EmotionRegulator.regulate`: an extreme-negative affect is nudged toward baseline and
  returns a strategy label; a very-high-arousal affect is soothed; a mild/ordinary affect
  is left unchanged and returns `None`; a None affect is a safe no-op.
- Procedural activation (pure): a helper that maps a habit bias to a narration/confidence
  signal returns a higher value for a stronger habit and 0 for none (test the mapping
  used by Brain, e.g. `ProceduralMemory.bias` behavior is already covered; test the
  Brain-side read is guarded/fail-soft via a small function if extracted).
- Import-guard: `Cognition` exports the new units; with the units absent the workspace/
  Brain paths are unchanged (composition test).

**Integration (heavy, opt-in `@pytest.mark.integration`):**
- Real-LLM dream: build a `GraphMemory` with a few concepts, run `wander(LocalLLM())`,
  assert a non-empty dream text connecting two of them.

## 9. Definition of done

1. Idle "sleep" produces dreams that connect distant memories, forge new associative
   edges, and (occasionally, gated) surface as a spontaneous musing.
2. Extreme feelings are actively regulated toward baseline; ordinary feelings still run
   and show; the eye's mood self-stabilizes.
3. Recorded habits now bias action selection (a confidence prior), still fully behind the
   intent gate and inhibition.
4. With the new pieces absent, behavior matches Phase 4; unit tests pass with no model,
   GUI, or audio; the opt-in integration test passes with the local model. `Alpha.py`
   and `test.py` stay byte-identical.

## 10. Closing note

With Phase 5 merged, Alpha has the full planned architecture: an integrated cognitive
core; a self and a model of others; motivation, imagination, and gated agency; a deep,
lifelike memory; and now a spontaneous, self-regulating, habit-informed mind. The
faculties interlock a dream can become a curiosity a drive voices; a regulated mood
colors a reply; a habit sharpens an action so the whole is a single mind, not a stack
of modules.

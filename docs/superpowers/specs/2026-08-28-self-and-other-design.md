# Alpha — Phase 2: Self & Other

**Date:** 2026-08-28
**Status:** Approved (design), proceeding to implementation plan
**Scope:** Give Alpha a real, growing self and a model of the person it talks to.
Three faculties layered on the Phase 1 cognitive core — a smarter, LLM-unfolded
identity that evolves rather than freezing at birth (metacognition + autobiography),
and a theory-of-mind model of the user — all folded into the existing
`GlobalWorkspace` turn.

This is Phase 2 of the program to build Alpha's complete human cognitive
architecture. Phase 1 (the Cognitive Core: working memory, automatic memory, the
integrated turn, durable persistence) is merged and is the substrate this builds on.

---

## 1. Problem statement

After Phase 1, Alpha converses and remembers, but it has no self-awareness and no
model of *who it is talking to*:

1. **The identity is crude and frozen.** `Identity.generate()` samples random Big-Five
   traits and stitches a mechanical tagline from the top-2 traits plus the top value
   (`_make_tagline`). The persona (`system_prompt`) is a stats-to-string template. And
   the identity is generated once and **never changes** — Alpha has no life story, no
   growth, no continuity of self beyond the frozen genome.
2. **No metacognition.** Alpha never knows *how sure it is*. It answers with the same
   confidence whether memory strongly supports the reply or nothing was recalled, so it
   confabulates instead of hedging honestly the way a person does.
3. **No theory of mind.** Alpha has facts in memory but no coherent model of the user —
   it relates to a prompt, not to Nate.

## 2. Goal

Turn Alpha from "a mind that thinks" into "a self that knows itself and knows you."

Success looks like:

- Each Alpha is born as a **believable, coherent individual** — an LLM-unfolded persona,
  manner, and first-person self-narrative from its deterministic genome — not a stat block.
- The self **grows**: idle consolidation writes autobiographical chapters; on startup
  Alpha recalls who it is and what it has been doing; its living self-summary updates
  over time. Continuity of self across sessions.
- Alpha estimates **confidence** each turn from how strongly memory activated, and
  expresses uncertainty the human way (natural hedging when genuinely unsure; quiet
  confidence otherwise). It can introspect about itself.
- Alpha holds a **persistent model of the user** and tailors replies to that person.

## 3. Decisions locked during brainstorming

| Decision | Choice |
| --- | --- |
| Genome | Deterministic (seed → traits/values/temperament) stays unchanged; still tunes the loop |
| Identity expression | LLM-unfolded coherent self-concept at birth (persona, manner, self-narrative); fails soft to the current mechanical tagline if no model |
| Identity lifetime | Evolving, not frozen: a living self-narrative that updates over time |
| Autobiography | LLM-summarized chapters, written during idle consolidation (background, no conversation latency) |
| Confidence expression | Human-like: always visible in the inner-monologue stream; leaks into replies only as natural hedging when genuinely uncertain |
| Theory of mind | A persistent user model, read into every reply |
| Integration | All fold into the existing `GlobalWorkspace.process` turn; the core is not rebuilt |
| Persistence | `alpha_identity.json` holds the (smarter) identity + evolving self-narrative; a separate `alpha_autobiography.json` holds the chapter log; a separate `alpha_user_model.json` holds the user model. JSON, atomic writes. |

**Out of scope for Phase 2 (later phases):** intrinsic drives / curiosity; mental
simulation; volition & the tool-action branch; procedural memory; reconsolidation;
sleep replay beyond chapter-writing; default-mode mind-wandering; emotion regulation.

## 4. Architecture

### File layout

```
Identity/
  self_concept.py    # NEW: LLM-unfold a coherent self from the genome (fails soft)
  identity.py        # MODIFY: richer fields (persona, manner, self_narrative); generate(llm=...)
Cognition/
  self_model.py      # NEW: metacognition + confidence + introspection
  user_model.py      # NEW: theory of mind — a persistent model of the user
  autobiography.py   # NEW: LLM-summarized life chapters + evolving self-narrative
  workspace.py       # MODIFY: broadcast self + user + confidence; reflect updates them
Alpha.py             # MODIFY: build the three, wire into Brain; consolidation writes chapters
test.py              # kept byte-identical to Alpha.py
```

### Components (each independently testable)

**`Identity/self_concept.py` → `SelfConcept` + `unfold(identity, llm) -> dict`**
Given an `Identity`'s genome (name, traits, values, temperament), ask the local model
to write a coherent self: a first-person **persona** paragraph, a short **manner** phrase
(how this individual tends to speak/act), and a first-person **self_narrative** ("who I
am and what I care about"). Returns a dict of these strings. Pure function of
(genome-description, llm); **fails soft** — on any error returns `{}` and the caller
keeps the mechanical persona. No new persisted state of its own.

**`Identity/identity.py` (modified)**
- Add optional fields: `persona: str = ""`, `manner: str = ""`, `self_narrative: str = ""`.
- `generate(seed=None, llm=None)`: after building the genome, if `llm` is provided, call
  `self_concept.unfold(self, llm)` and populate the new fields; otherwise leave them empty.
- `system_prompt()`: prefer the richer `persona` (+ manner + current self_narrative) when
  present; else fall back to the existing mechanical template unchanged (no regression).
- `to_dict`/`from_dict`/`load_or_create`: round-trip the new fields (all optional, so old
  files load fine). `load_or_create(path, seed=None, llm=None)` threads `llm` to `generate`.
- Add `update_self_narrative(text: str)` + a `save`-through so the living self-summary can
  be refreshed by the autobiography and re-persisted to `alpha_identity.json`.

**`Cognition/self_model.py` → `SelfModel`**
- `assess(recalled, feeling=None) -> Confidence(level: str, score: float, reason: str)`:
  confidence from recall strength — `high` when several strong memories activated, `low`
  when little/nothing recalled, `medium` between. Pure heuristic, no LLM.
- `record(confidence, error=None)`: keep a short rolling window of recent turns.
- `hedging_hint(confidence) -> str | None`: a short instruction to add to the persona so
  the model hedges honestly when `low` ("You are not sure about this — say so plainly if
  you are guessing."), `None` when confident.
- `introspect(identity, feeling, user_model) -> str`: a compact self-context block (who I
  am, how I feel, how sure I've been lately, who I'm talking to) for the broadcast so
  Alpha can answer about itself naturally.

**`Cognition/user_model.py` → `UserModel`**
- Persistent model of the user, backed by a JSON file (`alpha_user_model.json`).
- `note(user_text) -> None`: extract stable self-disclosures (reusing the same explicit
  cues the salience gate uses — "my name is", "i like/prefer/love/hate", "i live") and
  store them as durable facts; dedupe. Heuristic (no LLM) in Phase 2.
- `summary() -> str`: a compact "what I know about you" block for the broadcast.
- `save()` / `load(path)`: atomic JSON round-trip.

**`Cognition/autobiography.py` → `Autobiography`**
- Backed by a JSON file (`alpha_autobiography.json`) holding a capped list of `Chapter(text, created)`.
- `write_chapter(episodes, feeling, llm) -> Chapter | None`: LLM-summarize the recent
  episodes + dominant feeling into one short first-person chapter; append and persist.
  Fails soft (returns `None`, writes nothing) if the LLM errors or there is nothing to
  summarize.
- `self_story(k=3) -> str`: the recent chapters as a compact block for startup continuity.
- `distill_narrative(llm) -> str | None`: optionally fold recent chapters into a one-
  paragraph living self-narrative (used to refresh `Identity.self_narrative`). Fails soft.

## 5. Data flow

### The turn — `GlobalWorkspace.process(user_text)` (extended)
```
1. working.add("user", user_text)
2. recalled = recall(user_text)                          # (Phase 1, unchanged)
3. confidence = self_model.assess(recalled, feeling)      # metacognition
   self_ctx  = self_model.introspect(identity, feeling, user_model)
   you_ctx   = user_model.summary()                       # theory of mind
4. persona = identity.system_prompt()
             + self_model.hedging_hint(confidence)         # honest uncertainty
   prompt  = persona + mood + self_ctx + you_ctx
             + working.as_context() + recalled + user_text
   reply   = llm.ask(prompt)                               # integration
5. working.add("alpha", reply)                             # (unless failure sentinel)
6. reflect:
     if salient: episodic.encode(...); checkpoint()        # (Phase 1)
     user_model.note(user_text)                            # learn about you
     self_model.record(confidence)                         # track self
     affect.update(...)                                    # (Phase 1)
7. narrate("thought", f"confidence: {confidence.level} — {confidence.reason}")
   narrate("feeling", ...)                                 # (Phase 1)
```
Confidence always narrates to the inner-monologue stream; it only shapes the *spoken*
reply through the hedging hint, so uncertainty reads as natural human hedging.

### Idle consolidation (background, in `Brain.consolidation_loop`)
```
after the existing decay + checkpoint:
  chapter = autobiography.write_chapter(recent_episodes, dominant_feeling, llm)
  narrative = autobiography.distill_narrative(llm)
  if narrative: identity.update_self_narrative(narrative); identity.save(path)
```
Runs on the hourly consolidation thread — no conversation latency.

### Startup continuity (in `Brain.__init__` / first turn)
`autobiography.self_story()` and `identity.self_narrative` are available to the first
broadcast, so Alpha resumes as the same, continuous self.

## 6. Integration with existing code

- **`Brain`** builds `SelfModel`, `UserModel(path="alpha_user_model.json")`, and
  `Autobiography(path="alpha_autobiography.json")`, and passes them to `GlobalWorkspace`.
  `_load_identity` now threads the `LazyLLM` into `Identity.load_or_create(..., llm=...)`
  so a *new* Alpha is born with the richer self-concept (an already-saved identity loads
  unchanged and is not regenerated).
- **`GlobalWorkspace.__init__`** gains optional `self_model`, `user_model`, `autobiography`
  (all default `None`; when `None`, the turn behaves exactly as Phase 1 — no regression).
- **`consolidation_loop`** additionally writes a chapter and refreshes the self-narrative.
- **`_shutdown_memory`** also persists the user model and autobiography (they already
  persist on write; this is a final flush).
- The eye's inner-monologue stream shows confidence and self/user context via the existing
  `narrate`/`_ui` bridge.

## 7. Persistence

- `alpha_identity.json`: extended with `persona`, `manner`, `self_narrative` (all optional;
  old files load). Re-saved when the self-narrative evolves.
- `alpha_user_model.json`: `{ "facts": [...], "updated": <ts> }`, atomic write.
- `alpha_autobiography.json`: `{ "chapters": [{text, created}, ...] }` (capped, e.g. 100),
  atomic write.
- Atomic write = write to a temp file then `os.replace`, so a crash never corrupts them.

## 8. Error handling

- No LLM at birth → identity keeps the mechanical persona (self-concept fields empty);
  everything works.
- LLM error during chapter-writing or narrative distillation → logged, skipped; the log/
  narrative simply isn't updated this pass.
- Corrupt / missing `alpha_user_model.json` / `alpha_autobiography.json` → start empty,
  log, continue.
- `SelfModel` / `UserModel` / `Autobiography` absent (None) on the workspace → the turn
  runs exactly as Phase 1.
- All persistence failures fail soft (logged, never raised).

## 9. Testing

**Unit (no model, no GUI, no audio):**
- `SelfConcept.unfold` with a fake LLM returns the persona/manner/self_narrative dict;
  a raising fake LLM yields `{}` (fail-soft).
- `Identity`: `generate(llm=fake)` populates the new fields; `generate(llm=None)` leaves
  them empty and `system_prompt()` falls back to the mechanical template; `to_dict`/
  `from_dict` round-trip the new fields; an old-format dict (without them) loads;
  `update_self_narrative` changes the field and re-saves.
- `SelfModel.assess`: strong recall → `high`; empty recall → `low`; `hedging_hint` is
  non-None only for `low`; `introspect` includes the name/feeling/user summary.
- `UserModel`: `note("my name is Nate")` then `summary()` contains "Nate"; a trivial line
  adds nothing; dedupe; save→load round-trip on a `tmp_path` file.
- `Autobiography`: `write_chapter([...], feeling, fake_llm)` appends & persists a chapter
  and returns it; a raising LLM returns `None` and writes nothing; `self_story` returns
  recent chapters; save→load round-trip on `tmp_path`.
- `GlobalWorkspace` with the new deps injected (fakes + real temp GraphMemory): a turn
  still returns a reply; `user_model.note` is called with the user text; `self_model.record`
  is called; a low-confidence turn adds the hedging hint to the system prompt passed to the
  fake LLM (assert via the captured `system`); with the deps `None`, behavior matches Phase 1.

**Integration (heavy, opt-in `@pytest.mark.integration`):**
- Real-LLM identity birth: `Identity.generate(llm=LocalLLM())` yields non-empty persona/
  self_narrative. Real-LLM chapter: `Autobiography.write_chapter` produces a non-empty chapter.

## 10. Definition of done

1. A newly-born Alpha has an LLM-unfolded persona + manner + self-narrative in
   `alpha_identity.json`; an existing identity still loads unchanged.
2. `system_prompt()` uses the richer self when present, the mechanical template otherwise.
3. Alpha estimates confidence each turn, narrates it, and hedges honestly (via the hint)
   when genuinely unsure.
4. Alpha holds a persistent user model and it is read into replies and updated each turn.
5. Idle consolidation writes autobiographical chapters and refreshes the living
   self-narrative; both persist and survive a restart.
6. On startup Alpha's recent chapters + self-narrative are available to the first turn.
7. With the new faculties absent, the workspace behaves exactly as Phase 1 (no regression).
8. Unit tests pass with no model, GUI, or audio; the opt-in integration tests pass with
   the local model. `Alpha.py` and `test.py` stay byte-identical.

## 11. Roadmap (context — later phases, not built here)

- **Phase 3 — Motivation & Imagination:** intrinsic drives (curiosity, boredom, social
  need); mental simulation; volition & inhibition; the intent-gated tool-action branch.
- **Phase 4 — Deep memory:** procedural memory; reconsolidation; sleep-like replay;
  forgetting curves.
- **Phase 5 — Spontaneous mind:** default-mode mind-wandering / dreaming; emotion regulation.

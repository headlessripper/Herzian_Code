# Alpha Phase 3: Motivation & Imagination

**Date:** 2026-08-28
**Status:** Approved (design), proceeding to implementation plan
**Scope:** Give Alpha its own motivation, the ability to imagine before acting, and
deliberate agency the capacity to *do* things (not just talk) when the user
genuinely wants an action, gated so it never hijacks conversation. Builds on the
Phase 1 cognitive core and the Phase 2 self/other faculties.

This is Phase 3 of the program to build Alpha's complete human cognitive
architecture. Phases 1 (core) and 2 (self & other) are merged.

---

## 1. Problem statement

After Phases 1–2 Alpha converses, remembers, knows itself and the user but it is
still **purely reactive** and **cannot act**:

1. **No intrinsic motivation.** Alpha only responds. It has no wants of its own no
   curiosity that makes it ask, no boredom that makes it change tack, no social pull
   that makes it re-engage. It never speaks unless spoken to.
2. **No imagination.** It answers reflexively; it never considers "if I say/do this,
   what happens?" before committing.
3. **No agency.** Phase 1 deliberately removed tool/action selection from the turn
   (that flaw made it "just recall/store"). So Alpha currently cannot open an app,
   search the web, or set a reminder even when explicitly asked everything is talk.

## 2. Goal

Alpha gains a motivated, imaginative, agentic inner life:

- **Drives** it satisfies (curiosity, boredom, social need) that shade its replies and
  gated by thresholds and cooldowns let it *initiate* (ask, raise a topic, greet
  after a silence). It has an inner life between turns.
- **Imagination**: it can roll out a short "what if" before committing, preferring the
  option predicted to serve the user and its goals.
- **Agency, safely gated**: an intent gate routes genuine action requests to a
  reinstated, inhibition-checked action path (open app, web search, reminders/alarms,
  explicit remember/recall/suspend), while everything else stays conversation. An
  inhibition layer refuses destructive/sensitive actions outright (allow/deny).

Success looks like:

- Alpha sometimes speaks first a curious question, a topic shift when bored, a warm
  re-engagement after a gap without being annoying (gated + cooldown).
- On a genuine command ("open notepad", "search for X", "remind me to Y at Z") Alpha
  performs the action; on ordinary talk it never does.
- Alpha refuses anything destructive/sensitive rather than performing it.
- With drives/imagination absent, the turn behaves exactly as Phase 2 (no regression).

## 3. Decisions locked during brainstorming

| Decision | Choice |
| --- | --- |
| Self-initiation | **Yes** — Alpha can speak first. **Curiosity is a reflex to content** (a novel thing it can't recall sparks a wonder about that subject, voiced the same turn); boredom/social are homeostatic (background loop). |
| Action scope | **Broader** apps, web search, reminders/alarms, plus safe local remember/recall/suspend |
| Action safety | An **inhibition** layer refuses destructive/sensitive actions outright (delete, credentials, financial, system/security settings); Alpha never performs those |
| Self-initiation cadence | **Randomized** cooldown per impulse + randomized spontaneity-loop interval (injectable RNG) so Alpha's spontaneity has a human, non-fixed rhythm |
| Action routing | Intent gate at the front of the turn; genuine action-intent → the existing `AlphaMind`/`CognitiveLoop` (deterministic router executes + learns); else → the Phase 1–2 `GlobalWorkspace` turn |
| Imagination | Reuse the existing `WorldModel`/`Planner` for action lookahead; add a light LLM "consequence check" for conversation, used sparingly and optionally |
| Persistence | Drive levels persist to `alpha_drives.json` so motivation carries across sessions |
| No regression | Drives/imagination/intent absent (None) → the turn behaves exactly as Phase 2 |

**Out of scope (later phases):** procedural memory; reconsolidation; sleep replay
beyond existing consolidation; default-mode mind-wandering / dreaming; emotion
regulation. Also out of scope: any action on the prohibited list (financial trades,
entering credentials, permanently deleting data, changing system/security settings) —
the inhibition layer blocks these rather than implementing them.

## 4. Architecture

### File layout

```
Cognition/
  drives.py         # NEW: DriveSystem curiosity / boredom / social need
  intent.py         # NEW: IntentGate + InhibitionControl classify & gate actions
  imagination.py    # NEW: Simulator "what if" rollout (WorldModel + optional LLM)
  workspace.py      # MODIFY: broadcast drives.wants(); optional Simulator refinement
Alpha.py            # MODIFY: intent-gated think(); register real action handlers;
                    #         drive tick + spontaneity loop; persist drives
test.py             # kept byte-identical to Alpha.py
```

### Components (each independently testable)

**`Cognition/drives.py` → `DriveSystem`** (pure Python).
- Holds three drives (curiosity, boredom, social), each a level 0..1. **Curiosity is a
  reflex to content, not a clock**; boredom and social need are homeostatic.
- `tick(dt_seconds)`: boredom and social need rise with elapsed time (curiosity does
  not — it is not time-driven).
- `observe(novelty, interacted, subject="")`: a novel thing Alpha can't recall (high
  novelty = an information gap) *sparks* curiosity about that specific `subject`; a
  rich turn relieves boredom, a dull one builds it; any interaction sates social need.
- `wants() -> str`: a compact line of Alpha's current strongest want, for the broadcast.
  Empty when nothing is pressing.
- `reflex(now=None) -> Impulse | None`: **curiosity, same-turn.** If something sparked a
  wonder and curiosity is off its randomized cooldown, fire an `Impulse` whose seed
  names the *specific subject* ("You just became curious about <subject>; ask one
  natural follow-up"). This is the reflex — triggered by content, voiced in the same
  breath — not a timer.
- `impulse(now=None) -> Impulse | None`: **boredom/social, for the background loop.** If
  one crosses threshold past its randomized cooldown, return its seed.
- The cooldown after any self-initiation is a *randomized* gap
  `rng.uniform(COOLDOWN_MIN, COOLDOWN_MAX)` (injectable rng) — never a fixed cadence.
- `to_dict`/`load(path)`/`save()`: persist levels + randomized cooldown timestamps
  (atomic JSON).

**`Cognition/intent.py` → `IntentGate` + `InhibitionControl`** (pure Python; regex).
- `Intent(is_action: bool, action: str | None, args: str, confidence: float)`.
- `IntentGate.classify(user_text) -> Intent`: deterministic patterns decide whether the
  utterance is a genuine action request and which action + argument
  (`open <app>`, `search/google/look up <query>`, `remind me to <task> [at/in <when>]`,
  `set an alarm for <when>`, `remember <fact>`, `recall/what do you know about <cue>`,
  `suspend`). No pattern match → `Intent(is_action=False, ...)` (conversation). High
  precision by design: ambiguous phrasing stays conversation.
- `InhibitionControl.review(intent) -> Verdict(allow: bool, reason: str)`: the veto.
  `allow=False` for anything matching a destructive/sensitive denylist (delete/erase/
  format, passwords/credentials, buy/sell/transfer/pay, change system or security
  settings) Alpha refuses with `reason`. Otherwise `allow=True`. Conversation intents
  are always allowed. (No multi-turn "confirm" handshake in Phase 3; safety comes from
  the denylist plus conservative handlers e.g. `open_app` launches known app *names*,
  never arbitrary executable paths.)

**`Cognition/imagination.py` → `Simulator`** (WorldModel + optional LLM).
- `Prediction(outcome: str, confidence: float, source: str)`.
- `foresee(situation: str, action: str, world_model=None) -> Prediction`: model-based
  lookahead delegate to `world_model.predict(situation, action)` when available
  (cheap, no LLM), else a neutral default. This is the action-branch imagination
  (the `Planner` already uses this; `Simulator` exposes it cleanly).
- `consequence_check(user_text, draft_reply, llm) -> str | None`: an optional, LLM
  "what if" imagine the user's likely reaction to `draft_reply`; return a one-line
  note if it predicts a poor reaction (so the caller can reconsider), else `None`.
  Fails soft (returns `None`). Used sparingly (flagged turns only) to bound cost.

### Modified

**`Cognition/workspace.py`** `GlobalWorkspace` gains an optional `drives=None` and
`simulator=None`. When present: the broadcast includes `drives.wants()`; and on a
flagged turn (e.g. an emotionally strong or explicitly-asked turn) the simulator may
add a consequence note that nudges the reply. With both `None`, identical to Phase 2.

**`Alpha.py` (`Brain`)** the agency + motivation wiring (Section 6).

## 5. Data flow

### The turn `Brain.think(user_text)` (intent-gated)
```
intent = intent_gate.classify(user_text)
if intent.is_action:
    verdict = inhibition.review(intent)
    if not verdict.allow:
        say(verdict.reason)                 # refuse destructive/sensitive
    else:
        mind.think(user_text)               # deterministic router runs the handler + learns
        drives.observe(0.5, interacted=True)
else:
    reply = workspace.process(user_text)    # conversation turn; inside process():
    say(reply)                              #   drives.observe(real novelty, subject) arms a spark,
                                            #   then a curiosity REFLEX may append a same-turn
                                            #   wondering about that subject (see below)
```

Inside `workspace.process` (conversation):
```
... compose reply ...
_reflect(...):  drives.observe(novelty, interacted=True, subject=cues[0])   # spark curiosity on a gap
reply = _maybe_wonder(reply):                                               # curiosity, SAME-TURN reflex
    imp = drives.reflex()
    if imp: reply += "\n\n" + llm(imp.seed)   # a specific wondering about the novel subject
```

### Spontaneity loop (background thread in Brain) — boredom/social only
```
every RANDOM interval while not suspended and mic idle:
    drives.tick(dt)
    imp = drives.impulse()                    # boredom / social (homeostatic)
    if imp is not None:
        line = workspace.self_initiate(imp.seed)   # compose without recording the seed as a user turn
        say(line)                                  # voiced, unprompted
```
Randomized cooldowns (per drive) and a randomized loop interval keep this human, not
metronomic. Curiosity is NOT voiced here — it is the same-turn reflex above.

### Idle consolidation (existing loop) drives also tick and persist there.

## 6. Integration with existing code

- **`Brain.think`** becomes intent-gated (Section 5). Conversation still flows through
  `GlobalWorkspace.process`; action-intent flows through `AlphaMind.think`, whose
  `CommandRouter` matches the same patterns deterministically and runs the handler
  (the flaky LLM reasoner is never the executor for a matched intent).
- **`Brain._register_capabilities`** gains real handlers + router patterns:
  `open_app` (`os.startfile` on Windows / safe launcher), `web_search`
  (`webbrowser.open` to a search URL), `set_reminder` / `set_alarm` (a `threading.Timer`
  that speaks the reminder via `say`), alongside the existing `remember_this`,
  `recall`, `suspend`. Each handler returns an outcome label and fails soft.
- **`Brain.__init__`** builds `DriveSystem.load("alpha_drives.json")`, `IntentGate`,
  `InhibitionControl`, `Simulator`, passes `drives`/`simulator` into the workspace, and
  starts the spontaneity thread (daemon).
- **`consolidation_loop`** ticks + saves drives.
- **`_shutdown_memory`** flushes drives.
- Inhibition denials/confirmations are spoken via `say` and shown in the eye's stream.

## 7. Persistence

- `alpha_drives.json`: `{ "levels": {...}, "cooldowns": {...}, "updated": <ts> }`,
  atomic write (temp + `os.replace`). Missing/corrupt → start from neutral defaults.

## 8. Error handling

- Every action handler fails soft (a failed launch/search logs + a spoken "I couldn't
  do that", never crashes the turn).
- IntentGate never raises (pure regex); on no match → conversation (safe default).
- InhibitionControl denies on any denylist match; otherwise allows. Handlers themselves
  stay conservative (e.g. `open_app` by known name only), so "allow" is never a blank
  cheque.
- Simulator fails soft (returns a neutral prediction / `None`).
- DriveSystem load/save fail soft (neutral defaults; logged).
- Spontaneity loop wraps each tick in try/except; a failure never kills the thread.
- With drives/simulator/intent absent, the turn behaves exactly as Phase 2.

## 9. Testing

**Unit (no model, no GUI, no audio):**
- `DriveSystem`: `tick` raises boredom/social over time; `observe(high novelty)` sates
  curiosity; `wants()` reflects the strongest drive; `impulse()` fires past threshold
  and then respects cooldown (no second impulse immediately); save/load round-trip on
  `tmp_path`.
- `IntentGate.classify`: "open notepad" → action `open_app` args "notepad"; "search for
  black holes" → `web_search`; "remind me to call mom at 5pm" → `set_reminder`; "how are
  you?" / "i think cats are great" → conversation (is_action False). Precision cases:
  "i want to open up about something" does NOT trigger `open_app`.
- `InhibitionControl.review`: a delete/format/credential/financial/system-settings
  intent → `allow=False` with a reason; a plain `web_search` or `open_app` (by name) →
  `allow=True`.
- `Simulator.foresee`: with a fake world_model returning a known prediction, returns it;
  with `world_model=None`, a neutral default. `consequence_check` with a fake LLM
  returns its note; a raising LLM → `None`.
- `GlobalWorkspace` with `drives` injected: `wants()` text appears in the prompt; with
  `drives=None`, prompt matches Phase 2. Simulator injected + flagged turn: a
  consequence note is consulted; unflagged/absent → unchanged.
- Brain-level (no GUI/audio): a small helper that, given a classified action intent and
  a stub handler set, runs the intent→inhibition→dispatch decision and asserts a
  destructive intent is refused (not dispatched) and a safe intent dispatches.

**Integration (heavy, opt-in `@pytest.mark.integration`):**
- One real-LLM self-initiated line: seed an `Impulse`, run `workspace.process(seed)`,
  assert a non-empty utterance. (No app is actually launched in tests; `open_app`/
  `web_search` handlers are unit-tested with the launcher/`webbrowser` monkeypatched.)

## 10. Definition of done

1. Alpha maintains drives that rise/sate, shade its replies, and gated by threshold +
   cooldown produce self-initiated lines via a background spontaneity loop.
2. `IntentGate` routes genuine action requests to the action path and everything else to
   conversation; ambiguous phrasing stays conversation.
3. The reinstated action path performs open-app, web-search, and reminder/alarm actions
   (plus remember/recall/suspend), executed deterministically, each fail-soft.
4. `InhibitionControl` refuses destructive/sensitive intents (allow/deny); handlers stay
   conservative (e.g. `open_app` by known name only); Alpha never performs a prohibited
   action.
5. Imagination (`Simulator`) provides action lookahead (via WorldModel) and an optional
   conversational consequence check.
6. Drives persist across sessions; the eye's stream shows wants/refusals.
7. With drives/imagination/intent absent, the workspace turn behaves exactly as Phase 2.
8. Unit tests pass with no model/GUI/audio; the opt-in integration test passes with the
   local model. `Alpha.py` and `test.py` stay byte-identical.

## 11. Roadmap (context later phases)

- **Phase 4 Deep memory:** procedural memory; reconsolidation; sleep-like replay;
  forgetting curves.
- **Phase 5 Spontaneous mind:** default-mode mind-wandering / dreaming; emotion
  regulation.

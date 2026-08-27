# Alpha — Phase 1: The Cognitive Core

**Date:** 2026-08-28
**Status:** Approved (design), proceeding to implementation plan
**Scope:** Restructure Alpha's turn into a Global-Workspace-mediated human cognitive
cycle with conversational working memory, automatic episodic + semantic memory, and
durable persistence. Conversation becomes the primary behavior; memory recall and
encoding become background reflexes instead of foreground actions.

This is Phase 1 of a larger program to give Alpha the **complete human cognitive
architecture** (see "Roadmap" at the end). Phase 1 builds the integration backbone
every later faculty plugs into, and on its own fixes the two problems that motivated
the work.

---

## 1. Problem statement

Two concrete failures in the current system:

1. **Alpha doesn't converse like a human.** Every utterance is forced through
   `LLMRunner.LLMReasoner.decide()`, which asks the model to pick exactly one action
   from `[remember_this, recall, clear_memory, suspend, exit, respond]`. A small local
   model keeps choosing `recall` / `remember_this`, so Alpha "just recalls or stores
   the entire time" instead of talking. Natural conversation (`respond`) is only the
   fallback. There is also **no conversation history** — each `think()` is stateless,
   so Alpha cannot hold a thread across turns.

2. **`alpha_graph_memory.sqlite` looks empty.** `GraphMemory.Storage._setup()` does
   create the schema, but the store runs in WAL mode (`PRAGMA journal_mode=WAL`) and
   `memory.close()` is never called — `Brain` runs on a daemon thread that is killed
   abruptly on exit, so the WAL is never checkpointed into the main `.sqlite` file.
   Externally the file appears to have no tables. Compounding this, almost nothing is
   ever written, because the conversational flow above rarely reaches an encode.

Root cause of both: **the turn is modelled as action-selection over memory verbs,**
which is not how a human mind works. A human experiences the moment — memories surface
on their own, recent context stays live, a response forms, and what mattered is laid
down — all at once, automatically.

## 2. Goal

Model a turn as **one integrated cognitive moment**. Conversation is what the mind
does with linguistic input — not an action it selects. Recall and encoding are
reflexes that happen around the response, gated by relevance and salience the way a
human's are. Memory becomes durable and actually fills.

Success looks like:

- Alpha replies naturally and in-persona to open conversation, holding context across
  several turns.
- Relevant memories surface automatically and ground replies, without a "recall"
  command.
- Only salient exchanges are stored, automatically, without a "remember" command.
- The SQLite memory fills during use and survives a restart.
- The eye's mood (affect) still shifts with the emotional tenor of the exchange.

## 3. Decisions locked during brainstorming

| Decision | Choice |
| --- | --- |
| Turn model | One integrated cognitive moment (perceive → recall → integrate/respond → reflect/encode), not action-selection |
| Conversation | The default and only foreground behavior in Phase 1 |
| Action-selection reasoner | Removed from the conversational path; genuine tool-actions deferred to a later phase as an intent-gated branch |
| Working memory | New: a capacity-limited, decaying buffer of recent turns (the missing "now") |
| Recall | Automatic every turn (spreading activation), relevance-gated |
| Encoding | Automatic, salience-gated (novelty + emotional arousal + explicit cues) |
| Episodic memory | Layered on the existing durable `GraphMemory` observation store; no parallel storage |
| Affect | Kept; the workspace drives `affect.update()` directly so the eye's mood still shifts |
| Persistence | WAL checkpoint after encodes + in consolidation, and a clean close on exit |
| Existing modules | `AlphaMind`, `GraphMemory`, `Affect`, `Identity`, consolidation all kept and reused |

**Out of scope for Phase 1 (deferred to later phases):** tool/action execution
(open app, reminders); theory-of-mind / user model; metacognition & confidence;
intrinsic drives; mental simulation; procedural memory; reconsolidation; sleep replay;
default-mode mind-wandering. Phase 1 is the backbone these plug into.

## 4. Architecture

### New package layout

```
Cognition/
  __init__.py          # exports WorkingMemory, EpisodicMemory, SalienceGate, GlobalWorkspace
  working_memory.py    # WorkingMemory: the conscious "now"
  episodic.py          # EpisodicMemory: autobiographical events on top of GraphMemory
  salience.py          # SalienceGate: hippocampal encoding gate
  workspace.py         # GlobalWorkspace: orchestrates one human turn
  tests/
    __init__.py
    test_working_memory.py
    test_salience.py
    test_episodic.py
    test_workspace.py
    test_persistence.py
```

Top-level package, matching the existing pattern (`GraphMemory/`, `CognitiveLoop/`,
`WorldModel/`, `Affect/`, `Identity/`, `LLMRunner/`).

### Components (each independently testable)

**`WorkingMemory` (`working_memory.py`)** — pure Python, no deps.
- Holds an ordered, capacity-bounded list of `Turn(role: str, text: str, t: float)`.
- `add(role, text)` appends and evicts the oldest beyond `capacity` (default 8
  exchanges ≈ 16 turns).
- `as_context()` → a compact formatted string of the recent dialogue, ready to drop
  into an LLM prompt (e.g. `"You: ...\nAlpha: ...\n"`).
- `recent(n)` → the last `n` turns. `clear()` → reset.
- This is *conversational* working memory, distinct from
  `CognitiveLoop.working_memory.WorkingMemory` (which holds goals). Different package,
  different purpose.

**`EpisodicMemory` (`episodic.py`)** — wraps a `GraphMemory` instance.
- `encode(user_text, reply, feeling=None, mentions=None) -> int`: store a time-stamped
  episode. Written through `GraphMemory.remember(text, mentions=...)`, so a single call
  both records the episode (a timestamped observation in the durable store) **and**
  grows the semantic graph (the `mentions` become concept entities linked to the
  observation). The stored text is a compact record of the exchange
  (e.g. `"[user] ... | [alpha] ... | felt: <feeling>"`); `mentions` are the salient
  concept cues (keyword tokens) from the exchange. No separate semantic write is
  needed — episodic and semantic encoding are the same durable operation.
- `recall(cue, k=3) -> list[Episode]`: relevant past episodes via
  `GraphMemory.recall(cue)`, mapped to `Episode(text, created)` and truncated to `k`.
- `recent(k=3) -> list[Episode]`: most recent episodes chronologically.
- `Episode` is a small dataclass `(text: str, created: float)`.

**`SalienceGate` (`salience.py`)** — pure Python, no deps (heuristic; no LLM in
Phase 1).
- `assess(user_text, recalled, feeling=None) -> Salience` where
  `Salience(worth_encoding: bool, reason: str, arousal: float)`.
- Encode when any hold: the text carries an explicit memory cue ("remember",
  "my name is", "i like/prefer", "don't forget", …); OR the exchange is *novel*
  (little/nothing recalled for its cues); OR affect arousal is high (strong feeling).
  Trivial small-talk with nothing new and low arousal is not encoded.
- Thresholds are named constants, tuned to be conservative (prefer not encoding noise).

**`GlobalWorkspace` (`workspace.py`)** — the orchestrator; depends on the other three
plus injected `llm`, `memory` (GraphMemory), `affect` (optional), `identity`
(optional), and a `narrate` callback (optional) for the visible inner monologue.
- `process(user_text) -> str` runs the turn (Section 5) and returns Alpha's reply.
- Fails soft at every stage: a raising LLM yields a minimal reply; a raising
  memory/affect call is logged and skipped; the turn always returns a string.

## 5. Data flow — `GlobalWorkspace.process(user_text)`

```
process(user_text):
  1. working.add("user", user_text)                      # attention → working memory
  2. cues     = keywords(user_text)                      # salient tokens
     semantic = memory.recall(user_text)                 # spreading activation (auto)
     episodes = episodic.recall(user_text, k=3)          # relevant past events (auto)
  3. prompt   = assemble(                                 # INTEGRATION / broadcast
        persona   = identity.system_prompt(),
        mood      = affect.emotion(),
        history   = working.as_context(),
        recalled  = semantic + episodes,
        user_text = user_text)
     reply    = llm.chat(prompt)                          # → one natural reply
  4. working.add("alpha", reply)                          # thread stays live
  5. sal = salience.assess(user_text, semantic+episodes, affect.emotion())
     if sal.worth_encoding:                               # REFLECT / encode (gated)
         episodic.encode(user_text, reply, affect.emotion(), mentions=cues)
         # one call: stores the timestamped episode AND grows the semantic graph
         # (concept entities + mention links) via GraphMemory.remember(text, mentions)
  6. affect.update(surprise=novelty, rpe=appraisal)       # mood shifts (drives the eye)
  7. narrate(thought)                                     # visible inner monologue → UI
  return reply
```

- **novelty** ≈ how little was recalled for the cues (0..1); drives both salience and
  affect surprise.
- **appraisal** ≈ a light valence estimate of the exchange (Phase 1: a simple
  positive/negative lexical lean; deepened in a later phase). Feeds `affect.update`
  as the reward-prediction error so the eye's mood responds.
- The narrated "thought" surfaces what came to mind, whether it encoded, and the
  feeling — matching the UI's existing `thought` / `feeling` signals.

## 6. Integration with existing code

- **`Brain`** builds a `GlobalWorkspace` wired to `self.mind.memory` (GraphMemory),
  `self.mind.affect`, `self.identity`, the shared `LazyLLM`, and a `narrate` callback
  that forwards to the UI (`_ui("thought", ...)`, `_ui("feeling", ...)`).
- **`Brain.think(text)`** routes to `self.workspace.process(text)` and speaks the
  returned reply via `self.say(...)`. It no longer calls `AlphaMind.think()`'s
  action-selection path for conversation.
- `AlphaMind` / `CognitiveLoop` / `WorldModel` / `ValueSystem` remain in the codebase,
  reused for memory/consolidation/identity now and for the deferred action branch
  later. The `LLMReasoner` action-menu is simply no longer on the conversational path.
- **`say()` / `respond()`**: `respond()`'s ad-hoc prompt building is superseded by the
  workspace; it remains only as a degraded fallback if the workspace fails to build.
- The GUI typed-input path (`think_and_reply`) flows through the same
  `workspace.process`, so typed and voice turns are identical.

## 7. Durability fix

- Add `Storage.checkpoint()` → `PRAGMA wal_checkpoint(TRUNCATE)` (fails soft).
- `GraphMemory.checkpoint()` delegates to `Storage.checkpoint()`.
- Call `checkpoint()` after each episodic encode and once per pass in
  `Brain.consolidation_loop`.
- On clean shutdown, call `memory.close()` — wired to `QApplication.aboutToQuit` in
  `__main__` and in `Brain.exit()`.
- Result: the WAL is regularly folded into the main file, so the DB fills during use
  and survives a restart (or an abrupt kill, up to the last checkpoint).

## 8. Error handling

- No `llm` → `GlobalWorkspace` still runs; `process` returns a minimal acknowledgement.
- LLM raises mid-turn → logged; a short graceful reply is returned; the turn completes.
- `memory` / `episodic` / `affect` raise → logged and skipped; conversation continues.
- `identity` / `affect` absent (None) → persona/mood omitted from the prompt.
- `Storage.checkpoint()` / `close()` raise → logged, never propagated.
- `Brain.think` wraps `workspace.process` so a failure degrades to `respond()`.

## 9. Testing

**Unit (no model, no GUI, no audio):**
- `WorkingMemory`: append order; capacity eviction; `as_context()` format; `clear()`.
- `SalienceGate`: explicit-cue text encodes; novel text encodes; high-arousal encodes;
  trivial low-arousal recalled small-talk does not.
- `EpisodicMemory`: `encode` writes a retrievable episode to a temp `GraphMemory`;
  `recall(cue)` returns it; `recent(k)` is chronological. Uses a `tmp_path` DB.
- `GlobalWorkspace.process` with a fake LLM + real temp `GraphMemory` (or fakes):
  returns a non-empty reply; working memory holds both turns after the call; a salient
  turn triggers `episodic.encode`; a trivial turn does not; a raising fake LLM still
  returns a string.
- **Persistence**: open `Storage` on a `tmp_path` file, write an entity/observation,
  `checkpoint()`, open a *fresh* connection to the same path, assert the schema tables
  and the written rows are present.

**Integration (heavy, opt-in `@pytest.mark.integration`):**
- One real-LLM turn end-to-end (build a `GlobalWorkspace` with `LocalLLM`, call
  `process("hi, my name is Nate")`, assert a non-empty reply and that a subsequent
  `process("what's my name?")` can recall it) — no audio device, no GUI.

## 10. Definition of done

1. `GlobalWorkspace.process()` runs the full perceive → recall → integrate → reflect
   turn and returns a natural reply.
2. Alpha holds conversational context across several turns (working memory).
3. Relevant memories surface automatically and ground replies; no "recall" command.
4. Only salient exchanges are encoded automatically; no "remember" command.
5. `Brain` (voice and typed paths) routes conversation through the workspace; the
   `LLMReasoner` action-menu is off the conversational path.
6. The memory DB fills during use and survives a restart (checkpoint + close verified).
7. The eye's mood still shifts with the exchange.
8. Unit tests pass with no model, GUI, or audio device; the opt-in integration test
   passes with the local model.

## 11. Roadmap (context — later phases, not built here)

- **Phase 2 — Self & Other:** metacognition / self-model + confidence; theory of mind
  (a model of the user); autobiographical continuity.
- **Phase 3 — Motivation & Imagination:** intrinsic drives (curiosity, boredom,
  social need); mental simulation; volition & inhibition; the intent-gated tool-action
  branch.
- **Phase 4 — Deep memory:** procedural memory; reconsolidation; sleep-like replay/
  consolidation; forgetting curves.
- **Phase 5 — Spontaneous mind:** default-mode mind-wandering / dreaming; emotion
  regulation.

Each phase deepens this same architecture; nothing here is rebuilt.

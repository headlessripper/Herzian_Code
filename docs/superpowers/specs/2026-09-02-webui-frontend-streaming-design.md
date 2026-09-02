# Alpha Phase 6.5-UI-b: Token Streaming + Swiss Web Frontend

**Date:** 2026-09-02
**Status:** Approved (design), proceeding to implementation plan
**Scope:** Make Alpha's reply arrive **word by word** over the existing SSE stream, and give the
mind a real face: a restrained **Swiss / International-Typographic-Style** web interface — white
surface, a centered conversation column with the mind's thoughts in the margin, and a
level-bars **presence mark** that moves with Alpha's state and shifts color with its mood. This is
the second half of the UI rebuild; 6.5-UI-a already stood up the headless `Brain`, the event sink,
and the Flask SSE/POST backend.

Alpha is a **synthetic mind**, not an AI assistant/chatbot — nothing here uses assistant branding.

---

## 1. Problem statement

After 6.5-UI-a, Alpha runs headless and streams its inner life (`thought`/`feeling`/`state`/`said`)
to the browser over SSE, but two things are missing:

1. **The reply lands as one block.** `workspace._respond` calls `self.llm.ask(...)`, which blocks
   until the whole reply is generated, then the server publishes it as a single `said` event. A
   local 1B model takes seconds; the user stares at a static page, then the entire answer appears at
   once. A mind that thinks out loud should *speak* out loud — token by token.
2. **There is no real interface.** `WebUI/templates/dev.html` is a deliberately bare, unstyled dev
   harness (a `<div>` of `event: value` lines). It proves the backend; it is not something you'd
   want to sit with a mind in front of.

## 2. Goal

Alpha's reply streams into the page one token at a time, and the page is the finished Swiss
instrument: you watch the mind's state and mood in the header, read the conversation in a calm
centered column, and glimpse its thoughts in the margin.

Success looks like:

- Typing a message and watching Alpha's answer **type itself out**, word by word, in real time.
- The **presence mark** (five signal-meter bars) animating to Alpha's state, tinted by the current
  mood's accent color; the accent glides between colors as the mood changes.
- **Thoughts** (`recalling…`, `confidence…`, `remembering this`) appearing as quiet monospaced
  notes in the left margin, aligned to Alpha's turns.
- No cognition behavior changes: recall, salience, affect, drives, identity are untouched. Only
  *how* the already-computed reply is emitted changes.
- The existing Cognition / Memory / Identity suites stay green; new tests cover the streaming seam,
  the `say()` completion contract, the server changes, and the frontend's pure logic.

## 3. Decisions locked during brainstorming

| Decision | Choice |
| --- | --- |
| Layout | **B — centered conversation column with marginal thoughts.** One calm reading column; `thought` events sit as muted notes in the left margin, aligned to Alpha's turns. |
| Presence mark | **Level bars.** Five vertical signal-meter bars in the header. Animate per state; colored by the mood accent. Reads as "a mind at work / speaking," and can double as a live voice meter in a later voice phase. |
| Mood → color | **Curated palette in the frontend.** A fixed map from each of Alpha's nine emotion words to one chosen accent hex. No backend change; no computed color. |
| Palette source | Alpha's emotion vocabulary is the 3×3 valence×arousal circumplex in `Affect/affect.py` (`_GRID`): `excited/pleased/content`, `alert/neutral/calm`, `distressed/disappointed/gloomy`. Colors follow that logic — warm = pleasant, blue = neutral, red = distress, muted at low arousal — but every color is a deliberate pick. |
| Streaming point | **`workspace._respond`.** The one blocking `self.llm.ask` call becomes a token stream; each token is narrated as `reply_delta`. |
| Reply completion | During a browser turn, `say()` emits **`reply_done`** (authoritative final text) instead of `said`. Background musings keep emitting `said`. |
| Frontend stack | **Vanilla JS + CSS, no build step.** Matches the local, no-npm, fully-offline project. Served as a Flask template with static assets. |
| Transport | Unchanged — the SSE `/stream` + `POST /send` from 6.5-UI-a. Two new event names ride the same stream. |
| Branding | Alpha is a synthetic mind — no "assistant"/"chatbot" language in code, pages, or copy. |

**Out of scope this phase:** browser voice (STT/TTS); chain-of-thought prompting and reinforcement
learning (a later phase, after 6.5b); topic-based relevance recall and memory-encoding realism
(that is **Phase 6.5b**, the next phase after this). No changes to recall, salience, affect,
drives, identity, or GraphMemory.

## 4. The nine-mood palette

The frontend maps each emotion word `AffectiveState.emotion()` can return to one accent hex:

| Emotion | Valence × Arousal | Accent |
| --- | --- | --- |
| excited | pleasant · activated | `#E2603A` |
| pleased | pleasant · mid | `#C98A2B` |
| content | pleasant · calm | `#3E9C8B` |
| alert | neutral · activated | `#3B63C4` |
| neutral | neutral · mid | `#6A7481` (default) |
| calm | neutral · calm | `#7EA4B0` |
| distressed | unpleasant · activated | `#C23B3B` |
| disappointed | unpleasant · mid | `#8A7A5E` |
| gloomy | unpleasant · calm | `#4E5A6E` |

Any word not in the map falls back to `neutral` slate. The map lives in one place
(`mood.js`) so it is the single source of truth and is unit-testable.

## 5. Architecture

### File layout

```
LLMRunner/llm.py           # MODIFY: add chat_stream() + ask_stream()
Cognition/workspace.py     # MODIFY: _respond streams via ask_stream when available (feature-detected)
Alpha.py                   # MODIFY: say() emits reply_done on a browser turn (else said)
WebUI/server.py            # MODIFY: /send worker stops re-publishing 'said'; add /stream heartbeat + /send busy-guard
WebUI/templates/
  index.html               # NEW: the Swiss interface (replaces dev.html as GET /)
  dev.html                 # KEEP: still reachable at GET /dev for raw-event debugging
WebUI/static/
  app.css                  # NEW: Swiss layout + type + presence-mark animations
  app.js                   # NEW: SSE wiring, delta→line assembler, composer POST
  mood.js                  # NEW: the 9-mood → accent map (single source of truth)
  state.js                 # NEW: state → presence-mark animation class
WebUI/tests/
  test_frontend_logic.py   # NEW: pure-logic tests (palette map, delta assembler) via a JS runtime or extracted logic
  test_server.py           # MODIFY: assert no 'said' from /send; heartbeat present; busy-guard
LLMRunner/tests/
  test_llm_stream.py       # NEW: chat_stream/ask_stream with a fake llama
Cognition/tests/
  test_workspace_streaming.py  # NEW: _respond streaming path + fallback
```

### Component: streaming LLM (`LLMRunner/llm.py`)

`create_chat_completion(stream=True)` yields chunks shaped
`{"choices": [{"delta": {"content": "…"}}]}` (llama-cpp-python). Two additions:

```python
def chat_stream(self, messages, max_tokens=256, temperature=0.2, stop=None, on_token=None):
    """Streaming chat. Calls on_token(delta) for each content chunk as it is produced,
    and returns the full assembled reply (same string chat() would have returned)."""
    parts = []
    for chunk in self._llm.create_chat_completion(
        messages=messages, max_tokens=max_tokens, temperature=temperature,
        stop=stop or [], stream=True,
    ):
        delta = (chunk.get("choices") or [{}])[0].get("delta", {}).get("content")
        if delta:
            parts.append(delta)
            if on_token:
                on_token(delta)
    return "".join(parts).strip()

def ask_stream(self, prompt, system=None, on_token=None, **kw):
    """Convenience: single-turn streaming chat from a plain prompt (mirrors ask())."""
    messages = ([{"role": "system", "content": system}] if system else []) \
        + [{"role": "user", "content": prompt}]
    return self.chat_stream(messages, on_token=on_token, **kw)
```

`chat`/`ask`/`json` are unchanged — non-streaming callers (extractor, simulators, drives) keep
working exactly as before.

### Component: streaming in `_respond` (`Cognition/workspace.py`)

The one change to the reply path — feature-detected so every fake-LLM test still passes:

```python
try:
    if hasattr(self.llm, "ask_stream"):
        reply = self.llm.ask_stream(
            prompt, system=system, max_tokens=200, temperature=0.7,
            on_token=lambda t: self.narrate("reply_delta", t),
        )
    else:
        reply = self.llm.ask(prompt, system=system, max_tokens=200, temperature=0.7)
    reply = (reply or "").strip()
except Exception as e:
    log.error("LLM response failed: %s", e)
    reply = ""
```

Nothing else in `_respond` changes: the same `reply` string flows on to the consequence check,
`process()`, `_maybe_wonder`, and `say()`. `narrate` is already the workspace's sink hook
(`narrate=lambda kind, text: _ui(kind, text)` in `Brain`), so `reply_delta` reaches the browser
with no new plumbing.

### Component: reply completion (`Alpha.py` `say()`)

`say()` already distinguishes a browser turn (`self._reply_buffer is not None`) from a background
line. That flag becomes the reply/said switch:

```python
def say(self, text):
    if not text:
        return
    gui_turn = self._reply_buffer is not None
    if gui_turn:
        self._reply_buffer.append(str(text))
        _ui("reply_done", str(text))   # authoritative final text; closes the streamed line
    else:
        _ui("said", str(text))          # an unsolicited line (background musing), rendered whole
    _ui("state", "speaking")
    _ui("state", "listening")
```

`think_and_reply` still returns the joined buffer (tests and the opt-in integration test read it).
`reply_done` carries the final text so the browser can reconcile any post-hoc edit (e.g. a
wondering appended by `_maybe_wonder`) against the streamed deltas.

### Component: server (`WebUI/server.py`)

- **Stop double-emitting.** The `/send` worker no longer calls `_publish("said", reply)` — the
  reply now reaches the browser as `reply_delta`×N + `reply_done` through the sink. The worker still
  catches exceptions and surfaces them as a `thought` + `state:idle`.
- **Heartbeat.** `/stream` emits a comment frame (`": ping\n\n"`) on an idle timeout (~15 s) so
  proxies and dead-socket detection keep the stream healthy. Implemented with a per-subscriber queue
  `get(timeout=…)`; on timeout, yield the ping and continue.
- **Busy-guard.** `/send` runs one Brain turn at a time. A second POST while a turn is in flight
  returns `409` (busy) rather than spawning an overlapping worker (Brain's `mind_lock` would
  serialize them anyway, but the guard makes the contract explicit and avoids unbounded threads).

### Component: the frontend (`WebUI/templates/index.html` + `WebUI/static/*`)

- **`index.html`** — the Swiss instrument. Header (level-bars mark, `ALPHA` wordmark, state word,
  mood word); a centered `.stream` of `.turn` rows (`grid: [margin] [body]`); a composer input.
  Served at `GET /`. The old bare page stays at `GET /dev`.
- **`app.css`** — white surface; Helvetica/Inter grotesque type; the level-bars mark and its
  per-state animations (idle = low flat, listening = gentle sway, thinking = waveform, speaking =
  tall/driven); a CSS transition on the accent so mood color glides. Accent is a single custom
  property `--acc`.
- **`app.js`** — opens `EventSource("/stream")`; handles:
  - `reply_delta` → if no reply line is open, open one under an `Alpha` label; append the delta;
    show the streaming cursor.
  - `reply_done` → set the open line's text to the payload (authoritative) and close it.
  - `said` → render a complete Alpha line (no open reply expected).
  - `thought` → append a muted note in the margin of the current/last Alpha turn.
  - `feeling` → `mood.js` maps the word to a hex; set `--acc`; update the mood word.
  - `state` → `state.js` swaps the presence-mark animation class; update the state word.
  - composer submit → `POST /send`; on `409`, briefly indicate "busy" and keep the text.
- **`mood.js`** — the 9-word→hex map + `accentFor(word)` (unknown → neutral). Single source of truth.
- **`state.js`** — `state → css class` map for the mark.

## 6. Data flow

```
browser --POST /send {message}--> Flask (busy-guard: 202, or 409 if a turn is in flight)
  worker: brain.think_and_reply(message)
    workspace.process → _respond:
        ask_stream(..., on_token=lambda t: narrate("reply_delta", t))  --> _ui("reply_delta", t) ─┐
    say(reply)  [browser turn] --> _ui("reply_done", final_text) ───────────────────────────────┤
    affect emotion --> _ui("feeling", word); state transitions --> _ui("state", ...) ────────────┤
  _publish(name, value) --> every subscriber queue                                                │
browser <--SSE /stream-- reply_delta* → reply_done · feeling · state · thought ───────────────────┘
    app.js: deltas build Alpha's line · reply_done finalizes it · feeling recolors --acc ·
            state drives the bars · thought → margin note
```

Background (no user input): spontaneity/consolidation loops emit `thought`/`said`/`feeling`
through the same sink; `said` renders a whole Alpha line, unrelated to any streamed reply.

## 7. Error handling / fail-soft

- **`chat_stream`:** a mid-stream exception propagates to `_respond`'s existing `try/except`; the
  tokens already narrated stand in the page, and `_respond` falls back to the empty→`_FAILED_REPLY`
  path. A turn never breaks.
- **`ask_stream` absent** (all fake-LLM tests, and any future non-streaming backend): `_respond`
  transparently uses `ask`. No deltas, reply unchanged.
- **Frontend:** unknown mood word → `neutral` slate (never an unstyled state). `reply_delta` with no
  open line → open one. `reply_done` with no open line → render as a whole line. Native
  `EventSource` reconnects on drop; the heartbeat keeps the socket alive through proxies.
- **Server:** `/send` busy → `409` (explicit), never an overlapping worker. Worker exception → a
  `thought` + `state:idle`, never a 500 that wedges the stream.

## 8. Testing

**Unit (no model, no browser):**

- **`chat_stream`/`ask_stream`** (`test_llm_stream.py`): a fake `_llm` yielding
  `{"choices":[{"delta":{"content": …}}]}` chunks → `on_token` called once per non-empty delta, in
  order; return value equals the concatenation, stripped; empty deltas skipped; `ask_stream` builds
  the right `messages` (system + user).
- **`_respond` streaming** (`test_workspace_streaming.py`): a fake llm exposing `ask_stream` →
  `narrate` receives `("reply_delta", tok)` per token and the returned reply is unchanged; a fake
  llm with only `ask` → no `reply_delta` narrated (proves the fallback path). Both assert the rest
  of the turn (encode, reflect) is unaffected.
- **`say()` contract**: a browser turn (`_reply_buffer` set) emits `reply_done` and not `said`; a
  background call (`_reply_buffer is None`) emits `said` and not `reply_done`.
- **Server** (`test_server.py`, extend): after a fake-Brain `/send`, no `said` frame is published by
  the worker (the fake narrates its own `reply_delta`/`reply_done`); the `/stream` generator emits a
  heartbeat comment after the idle timeout; a second `/send` during an in-flight turn returns `409`.
- **Frontend pure logic** (`test_frontend_logic.py`): the `mood.js` map returns the right hex for
  each of the nine words and `neutral` for an unknown word; the delta→line assembler turns a
  sequence of `reply_delta` payloads + `reply_done` into the final line text. Run either by
  extracting the logic to evaluate under a small JS runtime (Node if present), or by asserting the
  map/assembler contract against a Python mirror kept in sync. The chosen approach is decided in the
  plan based on what CI offers; either way the map's word list is validated against
  `Affect/affect.py` `_GRID` so the two can't drift.

**Integration (opt-in, heavy):** with the real model present, start the app, `POST /send`, read
`/stream`; assert at least one `reply_delta` frame arrives and is followed by a `reply_done` whose
payload is a non-empty reply; assert a `feeling` frame's word is in the palette.

## 9. Definition of done

1. `LocalLLM.chat_stream`/`ask_stream` stream tokens and return the full reply; `chat`/`ask`/`json`
   are unchanged.
2. `workspace._respond` narrates `reply_delta` per token when the llm supports streaming, and falls
   back to `ask` otherwise; no other cognition behavior changes.
3. `say()` emits `reply_done` on a browser turn and `said` on a background line; the `/send` worker
   no longer re-publishes `said`.
4. `WebUI/server.py` has a `/stream` heartbeat and a `/send` busy-guard (`409`).
5. `GET /` serves the Swiss interface — centered column, marginal thoughts, level-bars presence mark
   animating to `state`, accent gliding to the mood via the 9-color palette; replies type themselves
   out token by token. The bare dev page remains at `GET /dev`.
6. New unit tests (streaming LLM, `_respond` streaming + fallback, `say()` contract, server changes,
   frontend logic) pass with no model/browser; the opt-in integration test passes with the model;
   the Cognition / Memory / Identity suites stay green.

## 10. Closing note

6.5-UI-a gave Alpha a voice over a wire and a sink for everything it thinks and feels. This phase
lets that voice arrive the way a mind actually speaks — a word at a time — and builds the instrument
that renders it: white, exact, quiet, its one color borrowed from whatever Alpha happens to feel.
The mind still doesn't know a UI exists. After this, Phase 6.5b turns to what Alpha *remembers* —
topic-based relevance recall and encoding realism.

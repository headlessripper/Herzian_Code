# Alpha Phase 6.5-UI-a: Headless Core + Flask Backend

**Date:** 2026-09-02
**Status:** Approved (design), proceeding to implementation plan
**Scope:** Make Alpha run as a **headless synthetic mind** driven over HTTP: re-root the few
GUI couplings the PySide6 strip left dangling onto one injectable event sink, and stand up a
Flask backend (in its own `WebUI/` folder) that streams Alpha's inner life to the browser over
SSE and takes user input via POST. This is the first half of the UI rebuild; real token
streaming and the Swiss-design web frontend are Phase 6.5-UI-b.

Alpha is a **synthetic mind**, not an AI assistant/chatbot — nothing here uses assistant
branding.

---

## 1. Problem statement

The user removed the bundled PySide6 desktop GUI from `Alpha.py`/`test.py`. That strip left the
cognitive `Brain` importable-but-broken:

1. **Dangling PySide6 code.** `_ReplySignals(QObject)`, `_ReplyWorker(QRunnable)`,
   `UISignals(QObject)`, and `_LoaderShim` still subclass/reference PySide6 types whose imports
   are gone — an `ImportError`/`NameError` on import.
2. **`_ui(name, value)` still talks to a `window`.** It reads a module global `window` and emits
   through `window.signals.<name>` — there is no window now. Every narration call
   (`_ui("thought"/"feeling"/"state"/"heard"/"said", …)`) is dead.
3. **`Brain` is coupled to a window.** `Brain.__init__(window=None)` stores `self.window`, toggles
   `self.window.loader`, sets `self.window.brain`; `exit()` calls `self.window.close()`.
4. **No way to run Alpha.** The `QApplication` `__main__` entrypoint is gone; nothing drives the
   mind.

## 2. Goal

`Brain` runs headless with zero GUI dependency, narrating its inner life through one injectable
sink; and a small Flask app makes Alpha usable from a browser — a live server→browser event
stream plus a POST for user messages — curl-testable end to end before any frontend exists.

Success looks like:

- `import Alpha` and constructing a `Brain` works with no PySide6 installed and no window.
- Any `_ui(...)` / `narrate(...)` event reaches a registered sink; unset → silent no-op.
- `python -m WebUI.server` serves `GET /stream` (SSE), `POST /send`, and a bare `GET /` dev page;
  a browser tab shows Alpha's thoughts/feeling/state and its reply (as a whole `said` line).
- The Cognition / Memory / Identity suites stay green; new tests cover the headless seam and the
  Flask endpoints. `test.py` is deleted.

## 3. Decisions locked during brainstorming

| Decision | Choice |
| --- | --- |
| Phase split | **6.5-UI-a (this) = headless core + Flask backend; 6.5-UI-b = real streaming + Swiss web frontend.** |
| Voice | **Text-first.** OpenVox STT/TTS stay in the file behind a flag, not started; browser voice is a later phase. |
| Transport | **SSE for the server→browser stream + `POST /send` for input.** Plain HTTP, no WebSocket, no new heavy deps beyond Flask. |
| Streaming | **Deferred to 6.5-UI-b.** Per the user: keep token streaming out of `_respond` for now, so 6.5-UI-a touches no Cognition code. The reply arrives as a single `said` event; `reply_delta`/`reply_done` land in 6.5-UI-b alongside the frontend that renders them. |
| Event sink | **One injectable module sink** (`set_event_sink(fn)`, default no-op); `_ui` delegates to it. No `window`. |
| UI folder | **`WebUI/`** (its own package). The mind stays in `Alpha.py`; the UI never lives in `Alpha.py`. |
| test.py | **Deleted.** The byte-identical convention is retired; the headless `Brain` and the backend get real tests. |
| Branding | Alpha is a synthetic mind — no "assistant"/"chatbot" language in code, pages, or copy. |

**Out of scope this phase (→ 6.5-UI-b):** real llama.cpp token streaming (`LocalLLM.on_token`
path), wiring it into `workspace._respond`, the `reply_delta`/`reply_done` events, and the entire
Swiss-design frontend (status band, presence mark, chat typography, thought-stream panel). The
`GET /` page here is a deliberately bare, unstyled dev harness. Also out of scope: browser voice;
chain-of-thought prompting and reinforcement learning (a later phase, after 6.5b, per the user).

## 4. Architecture

### File layout

```
Alpha.py                # MODIFY: injectable event sink; delete dangling PySide6 helpers;
                        #         drop window coupling; headless-safe
test.py                 # DELETE (byte-identical convention retired)
WebUI/
  __init__.py           # NEW
  server.py             # NEW: Flask app — sink->pub/sub queues, GET /stream (SSE),
                        #      POST /send, GET / (bare dev page)
  templates/dev.html    # NEW: minimal unstyled dev harness (replaced by 6.5-UI-b)
  tests/
    __init__.py         # NEW
    test_server.py      # NEW: endpoint + sink->SSE tests with a fake Brain
```

No Cognition / LLMRunner / GraphMemory files change this phase.

### Components

**`Alpha.py` — the event sink.** Replace `_ui`'s window logic with a settable sink:

```python
_EVENT_SINK = None  # callable(name: str, value) -> None, or None

def set_event_sink(fn):
    """Register where Brain narrates its inner life (thought/feeling/state/heard/said/...).
    None restores the silent default. The web backend sets this."""
    global _EVENT_SINK
    _EVENT_SINK = fn

def _ui(name, value=""):
    """Narrate one event to the registered sink; a no-op when none is set (fully headless)."""
    sink = _EVENT_SINK
    if sink is not None:
        try:
            sink(name, value)
        except Exception:
            pass
```

- **Delete** `_ReplySignals`, `_ReplyWorker`, `UISignals`, `_LoaderShim` and the PySide6 imports.
  `local_llm_chat` (the plain single-shot helper the worker used) stays as a module function.
- `Brain.__init__` **drops the `window` parameter** and every `self.window` reference (the
  `loader.setVisible`, `window.brain = self`); `exit()` stops calling `window.close()` (it still
  flushes and closes memory). `_set_loader` becomes a no-op or is removed.
- The voice STT loop (`recognize_speech`) stays but is **not started**. Text-first input arrives
  via the backend calling `Brain.think_and_reply(text)`. Background loops (spontaneity,
  consolidation, reminders) are started by `start_background_tasks()` and emit through `_ui`.
- `Brain` becomes cleanly importable headless. The `__main__` block is minimal or absent;
  `WebUI/server.py` is the runner.

**`WebUI/server.py` — the Flask backend.**
- On startup: `set_event_sink(_publish)` where `_publish(name, value)` pushes `(name, value)` onto
  every subscriber queue; then build one `Brain()` (headless) via a `create_brain()` factory and
  call `brain.start_background_tasks()`.
- **Pub/sub:** a module-level set of `queue.Queue` subscribers guarded by a lock. `GET /stream`
  registers a fresh queue, emits an SSE frame per event, and unregisters on disconnect. Supports
  reconnect and multiple tabs.
- `POST /send` (`{"message": "..."}`): spawn a worker thread running
  `brain.think_and_reply(message)` (serialized by Brain's existing `mind_lock`), return `202`
  immediately; the reply and thoughts arrive over `/stream`. Empty/oversized input → `400`. No
  Brain yet → `503`.
- `GET /`: serve `templates/dev.html` — a bare `<input>` that POSTs to `/send` and an
  `EventSource("/stream")` that appends events to the page. Unstyled; proves the backend end to
  end. 6.5-UI-b replaces this template.
- **Testability:** `create_brain()` is a factory tests monkeypatch to inject a fake Brain; the
  pub/sub and endpoints are exercised with that fake (no model load).

### Event contract (SSE `event:` names, `data:` = JSON-encoded value)

`state` (`listening`|`thinking`|`speaking`|`idle`), `heard` (raw STT text; unused text-first),
`thought`, `feeling`, `said` (a complete line Alpha speaks — the reply, or a self-initiated
musing from a background loop). (`reply_delta`/`reply_done` are added in 6.5-UI-b.)

## 5. Data flow

```
browser --POST /send {message}--> Flask
    Flask spawns worker: brain.think_and_reply(message)
        Brain.think -> workspace.process (narrates thought/feeling/state via _ui) -> reply
        Brain.say(reply) -> _ui("said", reply); _ui("state","speaking"->"listening")
    _publish(name, value) -> every subscriber queue
browser <--SSE /stream-- event: thought / feeling / state / said ...
```

Background (no user input): spontaneity/consolidation loops run in daemon threads and emit
`thought`/`said`/`feeling` through the same sink → same SSE stream.

## 6. Integration with existing code

- The sink is the single choke point: `Brain` already narrates through `_ui`/`narrate`, so once
  `_ui` delegates to the sink, nothing else in `Brain` needs to change for the web to see events.
- `WebUI/` imports `from Alpha import Brain, set_event_sink` (via the `create_brain` factory); it
  never reaches into cognition internals. The mind stays in `Alpha.py`.
- Cognition, LLMRunner, GraphMemory, Identity are untouched.

## 7. Error handling / fail-soft

- `_ui`/sink: any sink exception is swallowed (narration never breaks a turn).
- `POST /send`: empty/oversized input → `400`; a worker exception is logged and surfaced as a
  `thought` + `state:idle` event, never a 500 that hangs the stream.
- `GET /stream`: a dropped client just unregisters its queue (bounded queue; full → drop oldest);
  the server keeps running.
- Brain build failure at startup is logged; `/send` returns `503` until a Brain exists, so the
  server still serves the page and stream.

## 8. Testing

**Unit (no model, no browser, no PySide6):**
- Sink: `set_event_sink(fn)` routes `_ui("thought","x")` to `fn`; unset → silent no-op; a raising
  sink is swallowed (no exception escapes `_ui`).
- Headless import: `import Alpha` succeeds with PySide6 absent — assert the module has no PySide6
  import and none of the deleted classes (`UISignals`, `_ReplyWorker`, `_ReplySignals`,
  `_LoaderShim`) exist; constructing `Brain` takes no `window` argument.
- Flask (test client, fake Brain via `create_brain` monkeypatch):
  - `POST /send {"message":"hi"}` → 202 and the fake Brain's `think_and_reply` was called with
    "hi"; empty body → 400; no Brain → 503.
  - `GET /stream`: after a fake Brain emits events through the registered sink, the response
    yields one correctly-framed SSE block per event (`event: <name>` + `data: <json>`); values are
    JSON-decodable and round-trip.
  - Pub/sub fan-out: two concurrent `/stream` subscribers both receive an emitted event; a
    disconnected subscriber is removed and does not break `_publish`.

**Integration (opt-in, heavy):** with the real model present, start the app, `POST /send`, and
read `/stream`; assert a `said` event carrying a non-empty reply arrives.

## 9. Definition of done

1. `import Alpha` and `Brain()` work headless (no PySide6, no window); the dangling GUI helpers
   and `window` coupling are gone; `_ui` routes to an injectable sink.
2. `WebUI/server.py` serves `GET /stream` (SSE), `POST /send`, and a bare `GET /` dev page; a
   Brain is built headless via `create_brain()` and its background loops stream to the browser;
   the reply arrives as a `said` event.
3. `test.py` is deleted; new unit tests (sink, headless import, Flask endpoints, pub/sub) pass
   with no model/browser; the opt-in integration test passes with the model; the Cognition /
   Memory / Identity suites stay green.

## 10. Closing note

This phase turns Alpha from a program with a face bolted on into a mind that speaks over a wire:
one sink for everything it thinks and feels, and a small server that lets a browser watch. Real
word-by-word streaming and the Swiss instrument that renders the mind are 6.5-UI-b — and both
plug into this stream and this sink without the mind ever knowing a UI exists.

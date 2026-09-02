# Alpha Phase 6.5-UI-a: Headless Core + Streaming + Flask Backend

**Date:** 2026-09-02
**Status:** Approved (design), proceeding to implementation plan
**Scope:** Make Alpha run as a **headless synthetic mind** driven over HTTP: re-root the few
GUI couplings the PySide6 strip left dangling onto one injectable event sink, add real
token-by-token LLM streaming, and stand up a Flask backend (in its own `WebUI/` folder) that
streams Alpha's inner life to the browser over SSE and takes user input via POST. This is the
first half of the UI rebuild; the Swiss-design web frontend is Phase 6.5-UI-b.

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

And separately: replies are generated whole (`LocalLLM.ask` returns a finished string), so the
browser cannot show Alpha "thinking out loud" in real time.

## 2. Goal

`Brain` runs headless with zero GUI dependency, narrating its inner life through one injectable
sink; the local model streams tokens as it generates them; and a small Flask app makes Alpha
usable from a browser — a live server→browser event stream plus a POST for user messages —
curl-testable end to end before any frontend exists.

Success looks like:

- `import Alpha` and constructing a `Brain` works with no PySide6 installed and no window.
- Any `_ui(...)` / `narrate(...)` event reaches a registered sink; unset → silent no-op.
- A reply streams to the sink token-by-token (`reply_delta` events) and also returns whole.
- `flask run` (or `python -m WebUI.server`) serves `GET /stream` (SSE), `POST /send`, and a bare
  `GET /` dev page; a browser tab shows Alpha's thoughts/feeling/state and a streaming reply.
- The Cognition / Memory / Identity suites stay green; new tests cover the headless seam,
  streaming, and the Flask endpoints. `test.py` is deleted.

## 3. Decisions locked during brainstorming

| Decision | Choice |
| --- | --- |
| Phase split | **6.5-UI-a (this) = headless core + streaming + Flask backend; 6.5-UI-b = Swiss web frontend.** |
| Voice | **Text-first.** OpenVox STT/TTS stay in the file behind a flag, not started; browser voice is a later phase. |
| Transport | **SSE for the server→browser stream + `POST /send` for input.** Plain HTTP, no WebSocket, no new heavy deps beyond Flask. |
| Streaming | **Real llama.cpp token streaming** (`stream=True`) surfaced as `reply_delta` events — not fake char-by-char replay. |
| Event sink | **One injectable module sink** (`set_event_sink(fn)`, default no-op); `_ui` delegates to it. No `window`. |
| UI folder | **`WebUI/`** (its own package). The mind stays in `Alpha.py`; the UI never lives in `Alpha.py`. |
| test.py | **Deleted.** The byte-identical convention is retired; the headless `Brain` and the backend get real tests. |
| Branding | Alpha is a synthetic mind — no "assistant"/"chatbot" language in code, pages, or copy. |

**Out of scope this phase (→ 6.5-UI-b):** the Swiss-design frontend (status band, presence mark,
chat typography, thought-stream panel, styled streaming render). The `GET /` page here is a
deliberately bare, unstyled dev harness. Also out of scope: browser voice; chain-of-thought
prompting and reinforcement learning (a later phase, after 6.5b, per the user's note).

## 4. Architecture

### File layout

```
Alpha.py                # MODIFY: injectable event sink; delete dangling PySide6 helpers;
                        #         drop window coupling; headless-safe; stream reply tokens
LLMRunner/llm.py        # MODIFY: LocalLLM.chat/ask gain on_token streaming
test.py                 # DELETE (byte-identical convention retired)
WebUI/
  __init__.py           # NEW
  server.py             # NEW: Flask app — sink->pub/sub queues, GET /stream (SSE),
                        #      POST /send, GET / (bare dev page)
  templates/dev.html    # NEW: minimal unstyled dev harness (replaced by 6.5-UI-b)
  tests/
    __init__.py         # NEW
    test_server.py      # NEW: endpoint + sink->SSE tests with a fake Brain
Cognition/tests/
  test_reply_streaming.py   # NEW: _respond emits reply_delta via on_token
LLMRunner/tests/
  test_llm_streaming.py     # NEW: LocalLLM.chat/ask on_token (fake llama, offline)
```

### Components

**`Alpha.py` — the event sink.** Replace `_ui`'s window logic with a settable sink:

```python
_EVENT_SINK = None  # callable(name: str, value) -> None, or None

def set_event_sink(fn):
    """Register where Brain narrates its inner life (thought/feeling/state/heard/said/
    reply_delta/reply_done/...). None restores the silent default. The web backend sets this."""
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
  `local_llm_chat` (the `_ReplyWorker` fallback used) stays as a plain function.
- `Brain.__init__` **drops the `window` parameter** and every `self.window` reference (the
  `loader.setVisible`, `window.brain = self`); `exit()` stops calling `window.close()` (it still
  flushes/ō closes memory). `_set_loader` becomes a no-op or is removed.
- The voice STT loop (`recognize_speech`) stays but is **not started**. Text-first input arrives
  via the backend calling `Brain.think_and_reply(text)`. Background loops (spontaneity,
  consolidation, reminders) are started by `start_background_tasks()` and emit through `_ui`.
- Add a headless entrypoint under `if __name__ == "__main__"`: a tiny REPL is NOT required;
  instead `WebUI/server.py` is the runner. Keep `__main__` minimal or absent.

**`LLMRunner/llm.py` — token streaming.** `chat`/`ask` gain an optional `on_token` callback:

```python
def chat(self, messages, max_tokens=256, temperature=0.2, stop=None, on_token=None) -> str:
    if on_token is None:
        out = self._llm.create_chat_completion(messages=messages, max_tokens=max_tokens,
                                               temperature=temperature, stop=stop or [])
        return out["choices"][0]["message"]["content"].strip()
    # streaming: llama-cpp yields {"choices":[{"delta":{"content": "..."}}]}
    parts = []
    for chunk in self._llm.create_chat_completion(messages=messages, max_tokens=max_tokens,
                                                  temperature=temperature, stop=stop or [],
                                                  stream=True):
        piece = (chunk.get("choices") or [{}])[0].get("delta", {}).get("content", "")
        if piece:
            parts.append(piece)
            try:
                on_token(piece)
            except Exception:
                pass
    return "".join(parts).strip()

def ask(self, prompt, system=None, on_token=None, **kw) -> str:
    messages = ([{"role": "system", "content": system}] if system else []) + \
               [{"role": "user", "content": prompt}]
    return self.chat(messages, on_token=on_token, **kw)
```

`LazyLLM.ask(*a, **k)` already forwards `**k`, so `on_token` flows through unchanged.

**`Cognition/workspace.py` — stream the main reply.** In `_respond`, pass an `on_token` that
narrates deltas (the assembled text still returns for working-memory/encode, unchanged):

```python
def _tok(piece):
    try:
        self.narrate("reply_delta", piece)
    except Exception:
        pass
try:
    reply = self.llm.ask(prompt, system=system, max_tokens=200, temperature=0.7, on_token=_tok)
except TypeError:
    reply = self.llm.ask(prompt, system=system, max_tokens=200, temperature=0.7)
reply = (reply or "").strip()
# ... after the existing consequence-check block, once the main reply is final:
if reply and reply != _FAILED_REPLY:
    try:
        self.narrate("reply_done", reply)   # pairs with the reply_delta stream
    except Exception:
        pass
```

`reply_delta` fires per token during generation and `reply_done` carries the finished main
reply — the two are colocated in `_respond`. The `except TypeError` keeps any fake LLM that
doesn't accept `on_token` working; additionally, the fake LLMs already used by the workspace
tests are updated to accept and ignore `on_token=None` so the streaming path itself is
exercised. Only the main reply streams; `_maybe_wonder`, the consequence check, and
`self_initiate` remain non-streaming (a curiosity follow-up, if any, arrives afterward as its
own `said` line).

**`WebUI/server.py` — the Flask backend.**
- On startup: `set_event_sink(_publish)` where `_publish(name, value)` pushes `(name, value)` onto
  every subscriber queue; then build one `Brain()` (headless) and `brain.start_background_tasks()`.
- **Pub/sub:** a module-level set of `queue.Queue` subscribers. `GET /stream` registers a fresh
  queue, emits an SSE frame per event (`event: <name>\ndata: <json.dumps(value)>\n\n`), and
  unregisters on disconnect. Supports reconnect and multiple tabs.
- `POST /send` (`{"message": "..."}`): spawn a worker thread running
  `brain.think_and_reply(message)` (serialized by the existing `mind_lock`), return `202`
  immediately; the reply and thoughts arrive over `/stream`. Reject empty input with `400`.
- `GET /`: serve `templates/dev.html` — a bare `<input>` that POSTs to `/send` and an
  `EventSource("/stream")` that appends events to the page. Unstyled; proves the backend end to
  end. 6.5-UI-b replaces this template.
- **Testability:** the Brain is built by a `create_brain()` factory that tests monkeypatch to
  inject a fake; the pub/sub and endpoints are exercised with that fake (no model load).

### Event contract (SSE `event:` names)

`state` (`listening`|`thinking`|`speaking`|`idle`), `heard` (raw STT text; unused text-first),
`thought`, `feeling`, `said` (a complete self-initiated line from the background loops),
`reply_delta` (one streamed piece of the current reply), `reply_done` (reply complete; data is
the full text). All values are JSON-encoded in the `data:` field.

## 5. Data flow

```
browser --POST /send {message}--> Flask
    Flask spawns worker: brain.think_and_reply(message)
        Brain.think -> workspace.process -> _respond:
            llm.ask(..., on_token=lambda p: narrate("reply_delta", p))  # _ui -> _publish
            ...narrate thought/feeling/state along the way...
            narrate("reply_done", reply)                  # main reply finalized
        Brain.say(reply) -> _ui("said"/"state")           # canonical final line + state
    _publish(name, value) -> every subscriber queue
browser <--SSE /stream-- event: reply_delta / thought / feeling / reply_done ...
```

Background (no user input): spontaneity/consolidation loops run in daemon threads and emit
`thought`/`said`/`feeling` through the same sink → same SSE stream.

## 6. Integration with existing code

- The sink is the single choke point: `Brain` already narrates through `_ui`/`narrate`, so once
  `_ui` delegates to the sink, nothing else in `Brain` needs to change for the web to see events.
- `LazyLLM` forwards `**k`, so streaming needs no change there.
- The only Cognition change is `_respond`'s streaming call (+ tolerant fakes); the reply's text,
  encoding, salience, and `_maybe_wonder` behavior are unchanged.
- `WebUI/` imports `from Alpha import Brain, set_event_sink`; it never reaches into cognition
  internals. The mind stays in `Alpha.py`.
- GraphMemory/CognitiveLoop/etc. are untouched.

## 7. Error handling / fail-soft

- `_ui`/sink: any sink exception is swallowed (narration never breaks a turn).
- Streaming: a malformed/empty chunk contributes nothing; an `on_token` that raises is caught;
  if streaming itself errors, the non-streaming path is the fallback (and `_respond` keeps its
  existing outer try/except returning the failure sentinel).
- `POST /send`: empty/oversized input → `400`; a worker exception is logged and surfaced as a
  `thought`/`state:idle` event, never a 500 that hangs the stream.
- `GET /stream`: a dropped client just unregisters its queue; the server keeps running.
- Brain build failure at startup is logged; `/send` returns `503` until a Brain exists, so the
  server still serves the page and stream.

## 8. Testing

**Unit (no model, no browser, no PySide6):**
- Sink: `set_event_sink(fn)` routes `_ui("thought","x")` to `fn`; unset → silent no-op; a raising
  sink is swallowed.
- Headless import: `import Alpha` succeeds with PySide6 absent (assert no `PySide6` in the
  module's imports; the dangling classes are gone).
- `LocalLLM` streaming (offline, fake llama): build via `LocalLLM.__new__`, set `self._llm` to a
  fake whose `create_chat_completion(stream=True)` yields delta chunks; assert `on_token` is
  called per piece and the returned text is the concatenation; non-streaming path (no `on_token`)
  still returns the whole string.
- `LazyLLM.ask` forwards `on_token` (fake `get_local_llm`).
- `workspace._respond` streaming: a fake LLM whose `ask` calls `on_token` for each of several
  pieces and returns the whole — assert `narrate("reply_delta", …)` fired per piece and the
  returned reply is unchanged; a fake LLM lacking `on_token` still works (TypeError fallback).
- Flask (test client, fake Brain via `create_brain` monkeypatch): `POST /send` with a message
  returns 202 and invokes `think_and_reply`; empty body → 400; `GET /stream` yields an SSE frame
  for each event the fake Brain emits through the sink (assert `event:`/`data:` framing and JSON);
  a second subscriber also receives events (pub/sub fan-out).

**Integration (opt-in, heavy):** with the real model present, `POST /send` then read `/stream`
and assert at least one `reply_delta` arrives before `reply_done`, and the concatenated deltas
equal the `reply_done` text.

## 9. Definition of done

1. `import Alpha` and `Brain()` work headless (no PySide6, no window); the dangling GUI helpers
   and `window` coupling are gone; `_ui` routes to an injectable sink.
2. `LocalLLM.chat/ask` stream via `on_token`; `_respond` emits `reply_delta` per token and still
   returns the whole reply.
3. `WebUI/server.py` serves `GET /stream` (SSE), `POST /send`, and a bare `GET /` dev page; a
   Brain is built headless and its background loops stream to the browser.
4. `test.py` is deleted; new unit tests (sink, headless import, streaming, Flask endpoints) pass
   with no model/browser; the opt-in integration test passes with the model; the Cognition /
   Memory / Identity suites stay green.

## 10. Closing note

This phase turns Alpha from a program with a face bolted on into a mind that speaks over a wire:
one sink for everything it thinks and feels, a model that streams its words as they form, and a
small server that lets a browser watch. The Swiss instrument that renders all this — the way you
actually see the mind — is 6.5-UI-b, and it plugs into this stream without the mind ever knowing
a UI exists.

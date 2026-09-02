# Headless Core + Flask Backend (Phase 6.5-UI-a) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make Alpha a headless synthetic mind driven over HTTP — re-root its GUI couplings onto one injectable event sink so it runs with no PySide6, and stand up a Flask backend (in `WebUI/`) that streams its inner life to the browser over SSE and takes input via POST.

**Architecture:** `Alpha.py` keeps the cognitive `Brain` but drops all GUI/window coupling: `_ui()` delegates to a settable module sink, the dangling PySide6 helper classes are deleted, and `Brain.__init__` no longer takes a `window` or blocks on the voice loop. A new `WebUI/` Flask package registers a sink that fans events out to per-client SSE queues, exposes `POST /send` (runs a turn on a worker thread) and `GET /stream` (SSE), and serves a bare dev page. Real token streaming and the styled frontend are a later phase.

**Tech Stack:** Python 3, Flask (the one new dependency — lightweight, pure-Python), server-sent events over plain HTTP, pytest. No WebSocket, no other new deps.

## Global Constraints

- The UI lives ONLY in `WebUI/`, never in `Alpha.py`. `WebUI/` imports `Alpha` (the mind); the mind never imports `WebUI`.
- No changes to `Cognition/`, `LLMRunner/`, `GraphMemory/`, `Identity/` this phase (real token streaming is deferred to 6.5-UI-b). Those suites stay green.
- Fail-soft: the event sink swallows exceptions (narration never breaks a turn); a `/send` worker error surfaces as a `thought` + `state:idle` event, never a 500 that hangs the stream.
- Text-first: TTS/voice stay in the file behind a flag and are NOT started.
- Alpha is a synthetic mind — no "assistant"/"chatbot"/"AI assistant" language in code, pages, comments, or copy.
- Flask is the only new dependency: `pip install flask`.
- The working tree already holds the user's uncommitted UI-strip of `Alpha.py`/`test.py`. Task 1 commits that strip together with the headless fixes; `import Alpha` currently FAILS (NameError on `QObject`) and Task 1's first job is making it import.
- Run from repo root `C:/Users/nateg/Documents/Alpha_Project` with `python -m pytest ...` (Windows).
- TDD: failing test first, watch it fail, implement, watch it pass, commit.

---

## File Structure

- **Modify** `Alpha.py` — injectable sink, delete dangling PySide6 helpers, drop window coupling, non-blocking headless `Brain.__init__`, gate TTS, replace the PySide6 `__main__` block. (Task 1)
- **Delete** `test.py` — the byte-identical-to-Alpha.py convention is retired. (Task 1)
- **Create** `tests/test_headless_core.py` — sink + headless-import + structure tests. (Task 1)
- **Create** `WebUI/__init__.py`, `WebUI/server.py`, `WebUI/templates/dev.html`, `WebUI/tests/__init__.py`, `WebUI/tests/test_server.py` — the Flask backend + tests. (Task 2)
- **Create** `Cognition/tests/` is untouched; `WebUI/tests/test_server_integration.py` — opt-in real-model test. (Task 2)

---

## Task 1: Headless Alpha.py (make it import and run without a GUI)

**Files:**
- Modify: `Alpha.py`
- Delete: `test.py`
- Test: `tests/test_headless_core.py`

**Interfaces:**
- Consumes: the current (stripped, uncommitted) `Alpha.py`.
- Produces:
  - `Alpha.set_event_sink(fn)` — register `fn(name: str, value) -> None` as the narration sink; `None` restores the silent default.
  - `Alpha._ui(name, value="")` — delegates to the registered sink; no-op when none set; swallows sink errors.
  - `Alpha.Brain(json_file="Alarm_sound.json")` — no `window` parameter; `__init__` returns without blocking (no voice loop, no `asyncio.run`); background daemon loops (reminders, consolidation, spontaneity) still start; `Brain.speak_aloud` defaults `False`.
  - `import Alpha` succeeds with no PySide6 installed/imported; the classes `_ReplySignals`, `_ReplyWorker`, `UISignals`, `_LoaderShim` no longer exist.

- [ ] **Step 1: Write the failing test**

Create `tests/test_headless_core.py`:

```python
import inspect


def test_alpha_imports_headless_without_pyside6():
    import Alpha  # must not raise (currently NameError on QObject)
    # the dangling GUI helpers are gone
    for name in ("_ReplySignals", "_ReplyWorker", "UISignals", "_LoaderShim"):
        assert not hasattr(Alpha, name), f"{name} should have been deleted"
    # no PySide6 import survives in the module source
    src = inspect.getsource(Alpha)
    assert "PySide6" not in src, "Alpha.py must not import PySide6"


def test_brain_has_no_window_param_and_does_not_block_on_init():
    import Alpha
    params = inspect.signature(Alpha.Brain.__init__).parameters
    assert "window" not in params, "Brain.__init__ must not take a window"
    # __init__ must not block on the voice loop
    init_src = inspect.getsource(Alpha.Brain.__init__)
    assert "asyncio.run(self.short())" not in init_src, \
        "Brain.__init__ must not start the blocking voice assistant loop"


def test_event_sink_routes_and_is_failsoft():
    import Alpha
    got = []
    Alpha.set_event_sink(lambda name, value: got.append((name, value)))
    try:
        Alpha._ui("thought", "hello")
        assert ("thought", "hello") in got
        # a raising sink is swallowed (no exception escapes _ui)
        Alpha.set_event_sink(lambda n, v: (_ for _ in ()).throw(RuntimeError("boom")))
        Alpha._ui("state", "thinking")  # must not raise
        # unset -> silent no-op
        Alpha.set_event_sink(None)
        Alpha._ui("thought", "ignored")  # must not raise, not recorded
    finally:
        Alpha.set_event_sink(None)
    assert ("thought", "ignored") not in got
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_headless_core.py -v`
Expected: FAIL at import — `NameError: name 'QObject' is not defined` (the dangling classes), and `set_event_sink` missing.

- [ ] **Step 3: Implement the headless changes in `Alpha.py`**

Read the current `Alpha.py` first, then make these exact edits:

(a) **Replace `_ui` (around line 135) and add the sink.** Replace the whole `_ui` function with:

```python
_EVENT_SINK = None  # callable(name: str, value) -> None, or None


def set_event_sink(fn):
    """Register where Brain narrates its inner life (thought/feeling/state/heard/said/...).
    None restores the silent default. The web backend sets this."""
    global _EVENT_SINK
    _EVENT_SINK = fn


def _ui(name, value=""):
    """Narrate one event to the registered sink; a no-op when none is set (headless)."""
    sink = _EVENT_SINK
    if sink is not None:
        try:
            sink(name, value)
        except Exception:
            pass
```

(b) **Delete the dangling PySide6 classes.** Remove the class definitions `_ReplySignals`, `_ReplyWorker`, `UISignals`, and `_LoaderShim` entirely (they subclass `QObject`/`QRunnable`, which no longer import). Keep the module function `local_llm_chat` and `LazyLLM` (they are not GUI classes). If `UISignals` had a docstring block or trailing signal definitions, remove those lines too.

(c) **`Brain.__init__`:** remove the `window` parameter from the signature (`def __init__(self, json_file="Alarm_sound.json"):`). Delete the window-coupling block (the `self.window = window` line and the `if self.window and hasattr(...)` / `else` block, roughly lines 316-322). Delete the final blocking line `asyncio.run(self.short())` (around line 324). Add `self.speak_aloud = False` near the other flags (e.g. next to `self.processing = False`). Keep `self.start_background_tasks()` and the `threading.Thread(target=self._spontaneity_loop, daemon=True).start()` line — those are the inner-life daemons and must stay.

(d) **Gate TTS in `say`.** In `say` (around line 353), replace the bare `external_speak(text)` with:

```python
        if self.speak_aloud:
            external_speak(text)
```

(e) **`exit` (around line 912):** remove the `self.window.close()` call (and its enclosing `if hasattr(self, 'window') ...` guard). Leave the memory-flush/shutdown behavior intact. If `exit` calls `external_speak("Shutting down assistant.")`, gate it behind `self.speak_aloud` the same way, or leave it (it only runs on explicit exit).

(f) **Leave `short`, `run_assistant`, `recognize_speech`, `main` methods in place** (voice-later) — they are simply never started now.

(g) **Replace the PySide6 `__main__` block** at the end of the file (the `if __name__ == '__main__':` that builds `QApplication`, `window`, `Brain(window=window)`, `app.exec()`) with:

```python
if __name__ == "__main__":
    print("Alpha is a headless mind. Run the web interface with:  python -m WebUI.server")
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest tests/test_headless_core.py -v`
Expected: PASS (3 tests).

- [ ] **Step 5: Delete `test.py` (retire the byte-identical convention)**

```bash
git rm test.py
```

- [ ] **Step 6: Confirm the cognition/memory/identity suites still pass (no regression)**

Run: `python -m pytest Cognition GraphMemory Identity Affect -q`
Expected: PASS (Alpha.py is not imported by those suites; this confirms nothing broke).

- [ ] **Step 7: AST syntax check `Alpha.py`**

Run: `python -c "import ast; ast.parse(open('Alpha.py',encoding='utf-8').read()); print('AST OK')"`
Expected: `AST OK`.

- [ ] **Step 8: Commit** (this commits the user's UI-strip together with the headless fixes)

```bash
git add Alpha.py tests/test_headless_core.py
git rm --cached test.py 2>/dev/null; git add -u
git commit -m "feat(core): headless Brain - injectable event sink, drop PySide6/window coupling, non-blocking init; retire test.py"
```

---

## Task 2: WebUI Flask backend (SSE stream + POST send)

**Files:**
- Create: `WebUI/__init__.py`, `WebUI/server.py`, `WebUI/templates/dev.html`, `WebUI/tests/__init__.py`, `WebUI/tests/test_server.py`, `WebUI/tests/test_server_integration.py`

**Interfaces:**
- Consumes: `Alpha.Brain` (no window arg), `Alpha.set_event_sink(fn)` (Task 1).
- Produces:
  - `WebUI.server.app` — the Flask app.
  - `WebUI.server._publish(name, value)` — fan-out to all subscriber queues (registered as the sink).
  - `WebUI.server._sse_frame(name, value) -> str` — one SSE frame.
  - `WebUI.server.create_brain()` — factory returning a headless `Brain` (tests monkeypatch it).
  - `WebUI.server.get_brain()` — build-once accessor; sets the sink before building.
  - Routes: `GET /` (dev page), `GET /stream` (SSE), `POST /send` (202/400/503).

- [ ] **Step 1: Install Flask**

```bash
pip install flask
```

- [ ] **Step 2: Write the failing test**

Create `WebUI/__init__.py` (empty) and `WebUI/tests/__init__.py` (empty), then `WebUI/tests/test_server.py`:

```python
import json
import queue
import threading
import pytest

from WebUI import server


@pytest.fixture(autouse=True)
def _reset():
    # clean sink + subscribers + cached brain between tests
    import Alpha
    with server._sub_lock:
        server._subscribers.clear()
    server._brain = None
    Alpha.set_event_sink(None)
    yield
    with server._sub_lock:
        server._subscribers.clear()
    server._brain = None
    Alpha.set_event_sink(None)


def test_sse_frame_format():
    frame = server._sse_frame("thought", "hi there")
    assert frame == 'event: thought\ndata: "hi there"\n\n'
    # value is JSON-encoded, round-trips
    line = [l for l in frame.split("\n") if l.startswith("data:")][0]
    assert json.loads(line[len("data: "):]) == "hi there"


def test_publish_fans_out_to_all_subscribers():
    q1, q2 = queue.Queue(), queue.Queue()
    with server._sub_lock:
        server._subscribers.update({q1, q2})
    server._publish("feeling", "content")
    assert q1.get_nowait() == ("feeling", "content")
    assert q2.get_nowait() == ("feeling", "content")


def test_publish_survives_a_full_subscriber_queue():
    q = queue.Queue(maxsize=1)
    q.put(("old", "x"))
    with server._sub_lock:
        server._subscribers.add(q)
    server._publish("new", "y")  # must not raise even though q was full
    # newest retained (oldest dropped)
    items = []
    try:
        while True:
            items.append(q.get_nowait())
    except queue.Empty:
        pass
    assert ("new", "y") in items


class FakeBrain:
    def __init__(self):
        self.called_with = None
        self.event = threading.Event()
    def think_and_reply(self, msg):
        self.called_with = msg
        self.event.set()
        return "a reply to " + msg


def test_send_runs_a_turn_and_publishes_reply(monkeypatch):
    fake = FakeBrain()
    server._brain = fake  # inject directly (skip real build)
    q = queue.Queue()
    with server._sub_lock:
        server._subscribers.add(q)
    client = server.app.test_client()
    resp = client.post("/send", json={"message": "hello"})
    assert resp.status_code == 202
    assert fake.event.wait(2.0), "worker should have run think_and_reply"
    assert fake.called_with == "hello"
    # the reply is published as a 'said' event
    seen = []
    try:
        while True:
            seen.append(q.get(timeout=1.0))
    except queue.Empty:
        pass
    assert ("said", "a reply to hello") in seen


def test_send_rejects_empty_message():
    server._brain = FakeBrain()
    client = server.app.test_client()
    assert client.post("/send", json={"message": "   "}).status_code == 400
    assert client.post("/send", json={}).status_code == 400


def test_send_without_a_brain_returns_503(monkeypatch):
    server._brain = None
    monkeypatch.setattr(server, "create_brain", lambda: None)  # build yields nothing
    client = server.app.test_client()
    assert client.post("/send", json={"message": "hi"}).status_code == 503


def test_get_brain_sets_the_sink_before_building(monkeypatch):
    import Alpha
    built = {}
    def fake_create():
        # by the time the brain is built, the sink must already be registered
        built["sink_set"] = Alpha._EVENT_SINK is server._publish
        return FakeBrain()
    monkeypatch.setattr(server, "create_brain", fake_create)
    server._brain = None
    b = server.get_brain()
    assert isinstance(b, FakeBrain)
    assert built["sink_set"] is True
```

- [ ] **Step 3: Run test to verify it fails**

Run: `python -m pytest WebUI/tests/test_server.py -v`
Expected: FAIL — `WebUI.server` does not exist.

- [ ] **Step 4: Write `WebUI/server.py`**

```python
"""Flask backend for Alpha's web interface.

Alpha is a synthetic mind; this server lets a browser watch it think and speak.
It registers a sink so every event the mind narrates (thought / feeling / state /
said / heard) fans out to each connected browser over Server-Sent Events, and
takes user messages by POST. The mind (Alpha.Brain) never knows a UI exists.
"""
from __future__ import annotations

import json
import logging
import queue
import threading

from flask import Flask, Response, request, render_template

import Alpha

log = logging.getLogger("alpha.web")

app = Flask(__name__)

# ---- pub/sub: one bounded queue per connected browser --------------------
_subscribers: set[queue.Queue] = set()
_sub_lock = threading.Lock()
_MAX_Q = 1000
_MAX_MSG = 8000


def _publish(name, value):
    """Fan one narrated event out to every connected browser. Registered as
    Alpha's event sink. Never raises; a full/slow client drops its oldest event."""
    with _sub_lock:
        subs = list(_subscribers)
    for q in subs:
        try:
            q.put_nowait((name, value))
        except queue.Full:
            try:
                q.get_nowait()
                q.put_nowait((name, value))
            except Exception:
                pass


def _sse_frame(name, value) -> str:
    """One Server-Sent Events frame: a named event with a JSON-encoded payload."""
    return f"event: {name}\ndata: {json.dumps(value)}\n\n"


# ---- the mind ------------------------------------------------------------
_brain = None
_brain_lock = threading.Lock()


def create_brain():
    """Build the headless mind. Tests monkeypatch this to inject a fake."""
    return Alpha.Brain()


def get_brain():
    """Build the mind once, registering the event sink BEFORE it boots so its
    background loops stream from the first moment. Returns None on build failure."""
    global _brain
    with _brain_lock:
        if _brain is None:
            try:
                Alpha.set_event_sink(_publish)
                _brain = create_brain()
            except Exception as e:
                log.error("Brain build failed: %s", e)
                _brain = None
        return _brain


# ---- routes --------------------------------------------------------------
@app.route("/")
def index():
    return render_template("dev.html")


@app.route("/stream")
def stream():
    def gen():
        q = queue.Queue(maxsize=_MAX_Q)
        with _sub_lock:
            _subscribers.add(q)
        try:
            yield ": connected\n\n"  # open the stream immediately
            while True:
                name, value = q.get()
                yield _sse_frame(name, value)
        finally:
            with _sub_lock:
                _subscribers.discard(q)
    return Response(gen(), mimetype="text/event-stream",
                    headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.route("/send", methods=["POST"])
def send():
    data = request.get_json(silent=True) or {}
    msg = (data.get("message") or "").strip()
    if not msg or len(msg) > _MAX_MSG:
        return ("invalid message", 400)
    brain = get_brain()
    if brain is None:
        return ("mind unavailable", 503)

    def _work():
        try:
            reply = brain.think_and_reply(msg)
            if reply:
                _publish("said", reply)
        except Exception as e:
            log.error("send worker error: %s", e)
            _publish("thought", f"(trouble with that: {e})")
            _publish("state", "idle")

    threading.Thread(target=_work, daemon=True).start()
    return ("", 202)


if __name__ == "__main__":
    get_brain()  # boot the mind eagerly so its inner life streams right away
    app.run(host="127.0.0.1", port=5005, threaded=True, debug=False)
```

- [ ] **Step 5: Write the bare dev page**

Create `WebUI/templates/dev.html` (unstyled harness — the Swiss UI is 6.5-UI-b):

```html
<!doctype html>
<html>
<head><meta charset="utf-8"><title>Alpha (dev)</title></head>
<body>
  <h3>Alpha — dev stream</h3>
  <div id="log" style="white-space:pre-wrap;font-family:monospace"></div>
  <form id="f"><input id="m" autocomplete="off" size="60"><button>send</button></form>
  <script>
    const log = document.getElementById("log");
    function line(t){ log.textContent += t + "\n"; }
    const es = new EventSource("/stream");
    for (const ev of ["thought","feeling","state","heard","said"]) {
      es.addEventListener(ev, e => line(ev + ": " + JSON.parse(e.data)));
    }
    document.getElementById("f").addEventListener("submit", async e => {
      e.preventDefault();
      const m = document.getElementById("m");
      const msg = m.value.trim(); if(!msg) return;
      line("you: " + msg); m.value = "";
      await fetch("/send", {method:"POST", headers:{"Content-Type":"application/json"},
                            body: JSON.stringify({message: msg})});
    });
  </script>
</body>
</html>
```

- [ ] **Step 6: Run test to verify it passes**

Run: `python -m pytest WebUI/tests/test_server.py -v`
Expected: PASS (7 tests).

- [ ] **Step 7: Write the opt-in integration test**

Create `WebUI/tests/test_server_integration.py`:

```python
import json
import time
import pytest

pytestmark = pytest.mark.integration


def test_send_produces_a_said_event_with_a_real_reply():
    """Heavy: builds the real headless Brain (loads models) and runs one turn."""
    from WebUI import server
    import Alpha

    server._brain = None
    Alpha.set_event_sink(server._publish)
    import queue
    q = queue.Queue()
    with server._sub_lock:
        server._subscribers.add(q)

    client = server.app.test_client()
    assert client.post("/send", json={"message": "hello, who are you?"}).status_code == 202

    said = None
    deadline = time.time() + 120
    while time.time() < deadline:
        try:
            name, value = q.get(timeout=5)
        except Exception:
            continue
        if name == "said" and value:
            said = value
            break
    assert said, "expected a non-empty 'said' reply within the timeout"
```

- [ ] **Step 8: Run the default suite (integration deselected) for no regression**

Run: `python -m pytest -q`
Expected: PASS for the new `WebUI/tests/test_server.py` and all prior suites (the opt-in integration test is deselected; the one pre-existing `LLMRunner/tests/test_llm_live.py::test_extractor_populates_graph` live-model failure is unrelated and may remain).

- [ ] **Step 9: Commit**

```bash
git add WebUI/
git commit -m "feat(webui): Flask backend - SSE /stream, POST /send, pub/sub sink, bare dev page"
```

---

## Manual smoke test (after both tasks)

```bash
python -m WebUI.server
```
Open `http://127.0.0.1:5005/`, type a message, and confirm the dev page shows Alpha's `thought`/`feeling`/`state` events and a `said` reply; leave it idle and confirm a spontaneous `said`/`thought` eventually streams from the background loops.

---

## Self-Review (completed while writing)

- **Spec coverage:** injectable sink + `_ui` (Task 1a); delete dangling PySide6 (1b); drop window coupling + non-blocking init (1c); TTS gate (1d); exit window.close removal (1e); `__main__` replacement (1g); delete test.py (Task 1 Step 5); Flask backend with `/stream` SSE, `/send`, `/`, pub/sub, `create_brain` factory (Task 2); event contract via `_sse_frame`; fail-soft (sink swallow, /send 400/503/worker-error); opt-in integration (Task 2 Step 7). No streaming/`reply_delta` (correctly deferred to 6.5-UI-b). All spec sections map to a task.
- **Placeholder scan:** none — full code for the sink, server, dev page, and every test.
- **Type consistency:** `set_event_sink`/`_ui`/`_EVENT_SINK`, `Brain()` (no window), `_publish`/`_sse_frame`/`create_brain`/`get_brain`/`_subscribers`/`_sub_lock`/`_brain` names are consistent across Task 2's code and its tests.
```

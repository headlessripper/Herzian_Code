# Phase 6.5-UI-b: Token Streaming + Swiss Web Frontend — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Stream Alpha's reply into the browser token by token, and replace the bare dev page with the real Swiss/International-Typographic-Style interface (centered conversation, marginal thoughts, a level-bars presence mark that moves with state and shifts color with mood).

**Architecture:** Add streaming primitives to `LocalLLM`; have `workspace._respond` narrate each token as a `reply_delta` (feature-detected, so fake-LLM tests keep using the blocking `ask`); switch `say()` on a browser turn to emit an authoritative `reply_done`; stop the server double-publishing `said` and add a heartbeat + a one-turn busy-guard; build the frontend as vanilla JS/CSS served by Flask. No cognition behavior changes — only how the already-computed reply is emitted.

**Tech Stack:** Python 3, llama-cpp-python (`create_chat_completion(stream=True)`), Flask + Server-Sent Events, vanilla JS/CSS (no build step), pytest.

## Global Constraints

- **Branding:** Alpha is a **synthetic mind**, never an "AI assistant" or "chatbot". No assistant/chatbot wording in code, comments, page copy, titles, or tests.
- **No new heavy dependencies.** Vanilla JS/CSS on the frontend — no npm, no bundler, no framework. Backend stays Flask + stdlib.
- **No cognition behavior changes.** Recall, salience, affect, drives, identity, GraphMemory are untouched. Only the emission of the reply changes.
- **Feature-detect streaming.** `_respond` must fall back to `self.llm.ask(...)` when the llm has no `ask_stream`, so every existing fake-LLM test stays green.
- **Fully local / offline.** No network calls introduced anywhere.
- **Transport unchanged.** The SSE `/stream` + `POST /send` from 6.5-UI-a stay; new event names ride the same stream.
- **Mood vocabulary is fixed** by `Affect/affect.py` `_GRID`: `excited, pleased, content, alert, neutral, calm, distressed, disappointed, gloomy`. The frontend palette must cover exactly these nine, default `neutral`.

---

### Task 1: Streaming primitives on `LocalLLM`

**Files:**
- Modify: `LLMRunner/llm.py` (add `chat_stream`, `ask_stream`; leave `chat`/`ask`/`json` untouched)
- Test: `LLMRunner/tests/test_llm_stream.py` (new)

**Interfaces:**
- Consumes: nothing from other tasks.
- Produces:
  - `LocalLLM.chat_stream(messages, max_tokens=256, temperature=0.2, stop=None, on_token=None) -> str` — calls `on_token(delta_str)` for each non-empty content chunk, returns the full assembled reply, stripped.
  - `LocalLLM.ask_stream(prompt, system=None, on_token=None, **kw) -> str` — builds `[{system?}, {user}]` and delegates to `chat_stream`.

- [ ] **Step 1: Write the failing test**

The real `LocalLLM.__init__` needs the model; bypass it with `__new__` and inject a fake inner llm that yields llama-cpp-style streaming chunks.

```python
# LLMRunner/tests/test_llm_stream.py
from LLMRunner.llm import LocalLLM


class FakeInner:
    """Stands in for llama_cpp.Llama: yields OpenAI-style streaming chunks."""
    def __init__(self, deltas):
        self._deltas = deltas
        self.last_kwargs = None

    def create_chat_completion(self, **kwargs):
        self.last_kwargs = kwargs
        assert kwargs.get("stream") is True
        for d in self._deltas:
            yield {"choices": [{"delta": ({"content": d} if d is not None else {})}]}


def _llm_with(deltas):
    llm = LocalLLM.__new__(LocalLLM)   # skip __init__/model load
    llm._llm = FakeInner(deltas)
    return llm


def test_chat_stream_calls_on_token_per_chunk_and_returns_full_text():
    llm = _llm_with(["Hel", "lo", " world"])
    seen = []
    out = llm.chat_stream([{"role": "user", "content": "hi"}], on_token=seen.append)
    assert seen == ["Hel", "lo", " world"]
    assert out == "Hello world"


def test_chat_stream_skips_empty_deltas_and_strips():
    llm = _llm_with(["  ", None, "answer", ""])   # None => delta with no 'content'
    seen = []
    out = llm.chat_stream([{"role": "user", "content": "hi"}], on_token=seen.append)
    # empty/absent content is not delivered as a token
    assert seen == ["  ", "answer"]
    assert out == "answer"   # leading/trailing whitespace stripped from the joined result


def test_chat_stream_works_without_a_callback():
    llm = _llm_with(["a", "b"])
    assert llm.chat_stream([{"role": "user", "content": "hi"}]) == "ab"


def test_ask_stream_builds_system_and_user_messages():
    llm = _llm_with(["ok"])
    llm.ask_stream("the prompt", system="the system", on_token=lambda t: None)
    msgs = llm._llm.last_kwargs["messages"]
    assert msgs == [
        {"role": "system", "content": "the system"},
        {"role": "user", "content": "the prompt"},
    ]


def test_ask_stream_without_system_sends_only_user():
    llm = _llm_with(["ok"])
    llm.ask_stream("hello", on_token=lambda t: None)
    assert llm._llm.last_kwargs["messages"] == [{"role": "user", "content": "hello"}]
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `python -m pytest LLMRunner/tests/test_llm_stream.py -v`
Expected: FAIL — `AttributeError: 'LocalLLM' object has no attribute 'chat_stream'`.

- [ ] **Step 3: Implement `chat_stream` and `ask_stream`**

Add these methods to `LocalLLM` in `LLMRunner/llm.py`, directly after `chat`:

```python
    def chat_stream(
        self,
        messages: list[dict[str, str]],
        max_tokens: int = 256,
        temperature: float = 0.2,
        stop: list[str] | None = None,
        on_token=None,
    ) -> str:
        """Streaming chat completion. Calls on_token(delta) for each content chunk
        as it is produced, and returns the full assembled reply (the same string
        chat() would have returned)."""
        parts: list[str] = []
        for chunk in self._llm.create_chat_completion(
            messages=messages,
            max_tokens=max_tokens,
            temperature=temperature,
            stop=stop or [],
            stream=True,
        ):
            delta = (chunk.get("choices") or [{}])[0].get("delta", {}).get("content")
            if delta:
                parts.append(delta)
                if on_token is not None:
                    on_token(delta)
        return "".join(parts).strip()

    def ask_stream(self, prompt: str, system: str | None = None, on_token=None, **kw) -> str:
        """Convenience: single-turn streaming chat from a plain prompt (mirrors ask())."""
        messages = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": prompt})
        return self.chat_stream(messages, on_token=on_token, **kw)
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `python -m pytest LLMRunner/tests/test_llm_stream.py -v`
Expected: PASS (5 passed).

- [ ] **Step 5: Commit**

```bash
git add LLMRunner/llm.py LLMRunner/tests/test_llm_stream.py
git commit -m "feat(llm): chat_stream/ask_stream — token streaming that returns the full reply"
```

---

### Task 2: Stream the reply in `_respond` + the `say()` completion contract

**Files:**
- Modify: `Cognition/workspace.py` (`_respond`: stream via `ask_stream` when available; unchanged otherwise) around `Cognition/workspace.py:192-197`
- Modify: `Alpha.py` (`say()`: emit `reply_done` on a browser turn, `said` on a background line) around `Alpha.py:289-305`
- Test: `Cognition/tests/test_workspace_streaming.py` (new)
- Test: `tests/test_say_contract.py` (new)

**Interfaces:**
- Consumes: `LocalLLM.ask_stream(prompt, system=, on_token=, **kw)` from Task 1 (feature-detected via `hasattr`).
- Produces: the event contract later tasks and the frontend rely on —
  - `reply_delta` (str token) narrated once per token during a browser turn's reply generation.
  - `reply_done` (str full reply) emitted by `say()` on a browser turn (when `self._reply_buffer is not None`).
  - `said` (str full line) emitted by `say()` on a background line (when `self._reply_buffer is None`).

- [ ] **Step 1: Write the failing `_respond` streaming test**

Match the existing workspace fake-LLM pattern (`GlobalWorkspace(llm=, memory=, narrate=)`).

```python
# Cognition/tests/test_workspace_streaming.py
from GraphMemory.memory import GraphMemory
from GraphMemory.embeddings import HashingEmbedder
from Cognition.workspace import GlobalWorkspace


class StreamingLLM:
    """A fake llm that streams — exposes ask_stream like the real LocalLLM."""
    def ask_stream(self, prompt, system=None, on_token=None, max_tokens=200, temperature=0.7):
        for tok in ["I ", "hear ", "you."]:
            if on_token:
                on_token(tok)
        return "I hear you."


class BlockingLLM:
    """A fake llm with no streaming — only the blocking ask (like older fakes)."""
    def ask(self, prompt, system=None, max_tokens=200, temperature=0.7):
        return "blocking reply"


def _mem(tmp_path):
    return GraphMemory(str(tmp_path / "m.sqlite"), embedder=HashingEmbedder(dim=64))


def test_respond_narrates_a_reply_delta_per_token_when_streaming(tmp_path):
    events = []
    ws = GlobalWorkspace(llm=StreamingLLM(), memory=_mem(tmp_path),
                         narrate=lambda kind, text: events.append((kind, text)))
    reply = ws.process("hello")
    deltas = [text for kind, text in events if kind == "reply_delta"]
    assert deltas == ["I ", "hear ", "you."]
    assert "I hear you." in reply


def test_respond_falls_back_to_blocking_ask_without_streaming(tmp_path):
    events = []
    ws = GlobalWorkspace(llm=BlockingLLM(), memory=_mem(tmp_path),
                         narrate=lambda kind, text: events.append((kind, text)))
    reply = ws.process("hello")
    assert not [e for e in events if e[0] == "reply_delta"]   # no streaming path taken
    assert "blocking reply" in reply
```

> Note: if `GlobalWorkspace` requires more constructor args in this codebase than shown, copy the construction from `Cognition/tests/test_workspace_controller.py` — do not invent parameters.

- [ ] **Step 2: Run to verify it fails**

Run: `python -m pytest Cognition/tests/test_workspace_streaming.py -v`
Expected: FAIL — `test_respond_narrates_a_reply_delta_per_token_when_streaming` fails because `_respond` calls `ask`, not `ask_stream` (no `reply_delta` events).

- [ ] **Step 3: Implement streaming in `_respond`**

In `Cognition/workspace.py`, replace the single `reply = self.llm.ask(...)` call inside `_respond`'s `try` block (currently at `Cognition/workspace.py:193`) with a feature-detected branch:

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

Everything else in `_respond` is unchanged.

- [ ] **Step 4: Run to verify both pass**

Run: `python -m pytest Cognition/tests/test_workspace_streaming.py -v`
Expected: PASS (2 passed).

- [ ] **Step 5: Write the failing `say()` contract test**

`say()` is a `Brain` method but only touches `self._reply_buffer`, `self.speak_aloud`, and the module-level `_ui`. Build a `Brain` with `__new__` (no model load) and capture events through the sink.

```python
# tests/test_say_contract.py
import Alpha


def _brain():
    b = Alpha.Brain.__new__(Alpha.Brain)   # skip __init__ (no model load)
    b.speak_aloud = False
    b._reply_buffer = None
    return b


def _capture():
    events = []
    Alpha.set_event_sink(lambda name, value: events.append((name, value)))
    return events


def teardown_function():
    Alpha.set_event_sink(None)


def test_say_on_a_browser_turn_emits_reply_done_not_said():
    b = _brain()
    b._reply_buffer = []          # a browser turn is in flight
    events = _capture()
    b.say("the final answer")
    names = [n for n, _ in events]
    assert ("reply_done", "the final answer") in events
    assert "said" not in names
    assert b._reply_buffer == ["the final answer"]   # still captured for the return value


def test_say_on_a_background_line_emits_said_not_reply_done():
    b = _brain()
    b._reply_buffer = None        # no browser turn (a spontaneous musing)
    events = _capture()
    b.say("a passing thought")
    names = [n for n, _ in events]
    assert ("said", "a passing thought") in events
    assert "reply_done" not in names


def test_say_ignores_empty_text():
    b = _brain()
    b._reply_buffer = []
    events = _capture()
    b.say("")
    assert events == []
```

- [ ] **Step 6: Run to verify it fails**

Run: `python -m pytest tests/test_say_contract.py -v`
Expected: FAIL — `test_say_on_a_browser_turn_emits_reply_done_not_said` fails because today's `say()` only appends to the buffer on a browser turn and never emits `reply_done`.

- [ ] **Step 7: Update `say()`**

In `Alpha.py`, change the `say()` body (currently `Alpha.py:289-305`) so the browser-turn branch also narrates the authoritative final line:

```python
    def say(self, text):
        """Everything Alpha says goes through here. On a browser turn it captures the
        reply for think_and_reply's return value and narrates the authoritative final
        line as 'reply_done' (closing the token-streamed line). Off-turn — a background
        musing — it narrates the whole line as 'said'."""
        if not text:
            return
        gui_turn = self._reply_buffer is not None
        if gui_turn:
            self._reply_buffer.append(str(text))
            _ui("reply_done", str(text))
        else:
            _ui("said", str(text))
        _ui("state", "speaking")
        if self.speak_aloud:
            external_speak(text)
        _ui("state", "listening")
```

- [ ] **Step 8: Run to verify it passes, then the no-regression sweep**

Run: `python -m pytest tests/test_say_contract.py Cognition/tests/test_workspace_streaming.py -v`
Expected: PASS.
Run: `python -m pytest Cognition/tests -q`
Expected: PASS (no regression in the cognition suite — the fallback path keeps every existing fake-LLM test green).

- [ ] **Step 9: Commit**

```bash
git add Cognition/workspace.py Alpha.py Cognition/tests/test_workspace_streaming.py tests/test_say_contract.py
git commit -m "feat(cognition): stream the reply as reply_delta; say() emits reply_done on a browser turn"
```

---

### Task 3: Server — stop double-`said`, add heartbeat + busy-guard

**Files:**
- Modify: `WebUI/server.py` (`/send` worker no longer publishes `said`; `/stream` heartbeat; one-turn busy-guard)
- Test: `WebUI/tests/test_server.py` (update the reply test; add heartbeat + busy-guard tests)

**Interfaces:**
- Consumes: the `reply_delta`/`reply_done` contract from Task 2 (a real Brain narrates these itself during `think_and_reply`; the server no longer synthesizes `said`).
- Produces:
  - Module constant `_HEARTBEAT_S: float` (default `15.0`) — the `/stream` idle ping interval.
  - Module `threading.Lock` `_turn_lock` — held for the duration of one `/send` turn; a second `/send` while held returns `409`.

- [ ] **Step 1: Update the reply test and add the new failing tests**

Replace `test_send_runs_a_turn_and_publishes_reply` (it currently asserts the worker publishes `said`) and add heartbeat + busy-guard tests. In `WebUI/tests/test_server.py`:

```python
def test_send_runs_a_turn_and_does_not_publish_said(monkeypatch):
    # The worker must NOT synthesize a 'said' — a real Brain narrates reply_delta/
    # reply_done itself. Here the fake narrates nothing, so no 'said' should appear.
    fake = FakeBrain()
    server._brain = fake
    q = queue.Queue()
    with server._sub_lock:
        server._subscribers.add(q)
    client = server.app.test_client()
    assert client.post("/send", json={"message": "hello"}).status_code == 202
    assert fake.event.wait(2.0)
    assert fake.called_with == "hello"
    seen = []
    try:
        while True:
            seen.append(q.get(timeout=0.3))
    except queue.Empty:
        pass
    assert not [e for e in seen if e[0] == "said"], "worker must not publish 'said'"


def test_stream_emits_a_heartbeat_when_idle(monkeypatch):
    monkeypatch.setattr(server, "_HEARTBEAT_S", 0.05)
    client = server.app.test_client()
    resp = client.get("/stream")
    gen = resp.response            # the SSE generator
    first = next(gen)              # ": connected" preamble
    assert first.startswith(":")
    # nothing published; the next frame must be a heartbeat comment, not a hang
    beat = next(gen)
    assert beat.startswith(":")    # an SSE comment line
    gen.close()


def test_send_is_busy_guarded(monkeypatch):
    server._brain = FakeBrain()
    server._turn_lock.acquire()    # pretend a turn is already in flight
    try:
        client = server.app.test_client()
        assert client.post("/send", json={"message": "hi"}).status_code == 409
    finally:
        server._turn_lock.release()
```

Also update the autouse `_reset` fixture to release a possibly-held lock between tests, so a failed test can't wedge the suite. Add to both the setup and teardown halves of `_reset`:

```python
    if server._turn_lock.locked():
        try:
            server._turn_lock.release()
        except RuntimeError:
            pass
```

- [ ] **Step 2: Run to verify the new tests fail**

Run: `python -m pytest WebUI/tests/test_server.py -v`
Expected: FAIL — `_turn_lock`/`_HEARTBEAT_S` don't exist yet; the heartbeat test hangs-then-errors or errors on the missing attr; busy-guard errors on missing `_turn_lock`.

- [ ] **Step 3: Implement the server changes**

In `WebUI/server.py`:

Add near the other module constants:

```python
_HEARTBEAT_S = 15.0
_turn_lock = threading.Lock()
```

Change the `/stream` generator's blocking `get()` into a timeout loop that pings on idle:

```python
@app.route("/stream")
def stream():
    def gen():
        q = queue.Queue(maxsize=_MAX_Q)
        with _sub_lock:
            _subscribers.add(q)
        try:
            yield ": connected\n\n"
            while True:
                try:
                    name, value = q.get(timeout=_HEARTBEAT_S)
                except queue.Empty:
                    yield ": ping\n\n"      # keep the socket alive through proxies
                    continue
                yield _sse_frame(name, value)
        finally:
            with _sub_lock:
                _subscribers.discard(q)
    return Response(gen(), mimetype="text/event-stream",
                    headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})
```

Change `/send` to guard one turn at a time and stop publishing `said`:

```python
@app.route("/send", methods=["POST"])
def send():
    data = request.get_json(silent=True) or {}
    msg = (data.get("message") or "").strip()
    if not msg or len(msg) > _MAX_MSG:
        return ("invalid message", 400)
    brain = get_brain()
    if brain is None:
        return ("mind unavailable", 503)
    if not _turn_lock.acquire(blocking=False):
        return ("busy", 409)

    def _work():
        try:
            brain.think_and_reply(msg)   # the Brain narrates reply_delta/reply_done itself
        except Exception as e:
            log.error("send worker error: %s", e)
            _publish("thought", f"(trouble with that: {e})")
            _publish("state", "idle")
        finally:
            _turn_lock.release()

    threading.Thread(target=_work, daemon=True).start()
    return ("", 202)
```

- [ ] **Step 4: Run to verify all server tests pass**

Run: `python -m pytest WebUI/tests/test_server.py -v`
Expected: PASS (the reply test, heartbeat, busy-guard, and the untouched pub/sub tests).

- [ ] **Step 5: Commit**

```bash
git add WebUI/server.py WebUI/tests/test_server.py
git commit -m "feat(webui): drop double-said; add /stream heartbeat and one-turn /send busy-guard"
```

---

### Task 4: The Swiss web frontend

**Files:**
- Create: `WebUI/templates/index.html` (the interface — served at `GET /`)
- Create: `WebUI/static/app.css`
- Create: `WebUI/static/app.js`
- Create: `WebUI/static/mood.js` (the 9-mood → accent map; single source of truth)
- Create: `WebUI/static/state.js` (state → presence-mark animation class)
- Modify: `WebUI/server.py` (`GET /` serves `index.html`; keep the bare page at `GET /dev`)
- Test: `WebUI/tests/test_frontend.py` (new — palette-vs-`_GRID` drift guard + structural wiring checks; optional Node-run assembler test)

**Interfaces:**
- Consumes: the SSE event contract — `reply_delta`, `reply_done`, `said`, `thought`, `feeling`, `state` — from Tasks 2–3.
- Produces: `WebUI/static/mood.js` exposing a global `ALPHA_MOODS` object (word→hex) and `accentFor(word)`; the routes `GET /` (interface) and `GET /dev` (raw events).

- [ ] **Step 1: Write the failing frontend tests**

These are model-free and browser-free: a Python test that guards the palette against the real emotion grid and checks the page wires the required assets/handlers, plus an optional Node-run test of the delta assembler if Node is available.

```python
# WebUI/tests/test_frontend.py
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from WebUI import server

STATIC = Path(server.__file__).parent / "static"
TEMPLATES = Path(server.__file__).parent / "templates"


def _mood_map():
    text = (STATIC / "mood.js").read_text(encoding="utf-8")
    # extract "word": "#RRGGBB" pairs from the ALPHA_MOODS object
    return dict(re.findall(r'"(\w+)"\s*:\s*"(#[0-9A-Fa-f]{6})"', text))


def test_palette_covers_exactly_the_affect_grid():
    from Affect.affect import _GRID
    grid_words = {w for band in _GRID.values() for w in band.values()}
    palette = _mood_map()
    assert grid_words <= set(palette), f"missing moods: {grid_words - set(palette)}"
    assert "neutral" in palette   # the documented default must exist


def test_index_page_wires_the_assets_and_stream():
    html = (TEMPLATES / "index.html").read_text(encoding="utf-8")
    for asset in ("mood.js", "state.js", "app.js", "app.css"):
        assert asset in html, f"index.html must reference {asset}"
    assert "ALPHA" in html          # the wordmark
    assert "assistant" not in html.lower() and "chatbot" not in html.lower()


def test_dev_page_still_reachable():
    client = server.app.test_client()
    assert client.get("/dev").status_code == 200


def test_index_route_serves_the_interface():
    client = server.app.test_client()
    body = client.get("/").get_data(as_text=True)
    assert "ALPHA" in body and "app.js" in body


@pytest.mark.skipif(not shutil.which("node"), reason="node not available")
def test_delta_assembler_builds_the_line():
    # app.js exposes assembleReply(deltas, done) for testability under node
    script = f"""
      globalThis.window = {{}};
      {(STATIC / "app.js").read_text(encoding="utf-8")}
      const out = assembleReply(["Hel","lo"], "Hello");
      console.log(out);
    """
    res = subprocess.run(["node", "-e", script], capture_output=True, text=True)
    assert res.returncode == 0, res.stderr
    assert res.stdout.strip() == "Hello"
```

- [ ] **Step 2: Run to verify it fails**

Run: `python -m pytest WebUI/tests/test_frontend.py -v`
Expected: FAIL — `mood.js`/`index.html` don't exist yet; `/dev` and `/` assertions fail.

- [ ] **Step 3: Create `WebUI/static/mood.js`**

```javascript
// The nine moods Alpha can feel (Affect/affect.py _GRID), each mapped to one
// deliberate accent color: warm = pleasant, blue = neutral, red = distress,
// muted at low arousal. Single source of truth for mood color.
const ALPHA_MOODS = {
  "excited":      "#E2603A",
  "pleased":      "#C98A2B",
  "content":      "#3E9C8B",
  "alert":        "#3B63C4",
  "neutral":      "#6A7481",
  "calm":         "#7EA4B0",
  "distressed":   "#C23B3B",
  "disappointed": "#8A7A5E",
  "gloomy":       "#4E5A6E"
};

function accentFor(word) {
  return ALPHA_MOODS[String(word || "").toLowerCase()] || ALPHA_MOODS["neutral"];
}

if (typeof module !== "undefined") { module.exports = { ALPHA_MOODS, accentFor }; }
```

- [ ] **Step 4: Create `WebUI/static/state.js`**

```javascript
// Maps Alpha's state to the presence-mark's animation class. The bars always
// animate; the class sets how (idle = low flat, listening = gentle, thinking =
// waveform, speaking = tall/driven).
const STATE_CLASS = {
  "idle":      "st-idle",
  "listening": "st-listening",
  "thinking":  "st-thinking",
  "speaking":  "st-speaking"
};

function stateClassFor(state) {
  return STATE_CLASS[String(state || "").toLowerCase()] || "st-idle";
}

if (typeof module !== "undefined") { module.exports = { STATE_CLASS, stateClassFor }; }
```

- [ ] **Step 5: Create `WebUI/static/app.css`**

```css
:root { --acc: #6A7481; --ink: #111; --mut: #b0b0b0; --line: #e6e6e6; }
* { box-sizing: border-box; }
body { margin: 0; background: #fff; color: var(--ink);
       font-family: "Helvetica Neue", Inter, Arial, sans-serif; }

/* instrument header */
.hdr { display: flex; align-items: center; gap: 16px;
       padding: 16px 22px 14px; border-bottom: 1px solid var(--ink); }
.bars { display: flex; align-items: flex-end; gap: 3px; height: 24px; }
.bars i { width: 4px; background: var(--acc); height: 30%; border-radius: 1px;
          transition: background .6s ease; animation: lev 1s ease-in-out infinite; }
.bars i:nth-child(1){animation-delay:0s}.bars i:nth-child(2){animation-delay:.13s}
.bars i:nth-child(3){animation-delay:.26s}.bars i:nth-child(4){animation-delay:.39s}
.bars i:nth-child(5){animation-delay:.52s}
@keyframes lev { 0%,100%{height:22%} 50%{height:100%} }
/* per-state motion */
.st-idle .bars i      { animation-duration: 0s; height: 22%; }
.st-listening .bars i { animation-duration: 2.2s; }
.st-thinking .bars i  { animation-duration: 1s; }
.st-speaking .bars i  { animation-duration: .5s; }
.wordmark { font-size: 15px; letter-spacing: .34em; font-weight: 700; }
.hdr .spacer { flex: 1; }
.state { font-size: 11px; letter-spacing: .26em; text-transform: uppercase; }
.mood { font-size: 11px; letter-spacing: .18em; text-transform: uppercase;
        color: var(--acc); font-weight: 600; transition: color .6s ease; }
.divdot { color: #cfcfcf; }

/* conversation: centered column, marginal thoughts */
.stream { padding: 26px 22px 8px; }
.turn { display: grid; grid-template-columns: 120px minmax(0, 440px); gap: 22px;
        margin: 0 auto 20px; max-width: 582px; }
.margin { text-align: right; }
.note { font-size: 10px; line-height: 1.6; color: var(--mut);
        font-family: "SF Mono", ui-monospace, monospace; margin-bottom: 10px; }
.note.tick { color: var(--acc); }
.who { font-size: 9px; letter-spacing: .2em; text-transform: uppercase;
       color: #9a9a9a; margin-bottom: 5px; }
.body { font-size: 15px; line-height: 1.6; white-space: pre-wrap; }
.body.you { font-weight: 600; }
.cursor { display: inline-block; width: 7px; height: 17px; background: var(--acc);
          vertical-align: -3px; margin-left: 2px; animation: blink .9s step-end infinite; }
@keyframes blink { 50% { opacity: 0; } }

/* composer */
.composer { border-top: 1px solid var(--line); padding: 14px 22px;
            display: flex; gap: 12px; }
.composer input { flex: 1; border: 0; font: inherit; font-size: 14px; outline: none; }
.composer button { border: 0; background: none; font-size: 10px; letter-spacing: .2em;
                   text-transform: uppercase; color: var(--acc); font-weight: 600;
                   cursor: pointer; }
.composer.busy input { color: #bbb; }
```

- [ ] **Step 6: Create `WebUI/static/app.js`**

```javascript
// Alpha's interface: subscribe to the mind's event stream, build the conversation,
// and let the header reflect state (bars) and mood (accent color).
function assembleReply(deltas, done) {
  // The reply_done payload is authoritative; deltas are the live-typing preview.
  return (done != null && done !== "") ? done : deltas.join("");
}

(function () {
  const stream = document.getElementById("stream");
  const root = document.documentElement;
  const app = document.getElementById("app");
  const stateEl = document.getElementById("state");
  const moodEl = document.getElementById("mood");

  let openReply = null;   // the Alpha turn currently being streamed, or null

  function turn(who) {
    const t = document.createElement("div"); t.className = "turn";
    const m = document.createElement("div"); m.className = "margin";
    const c = document.createElement("div");
    c.innerHTML = '<div class="who"></div><div class="body"></div>';
    c.querySelector(".who").textContent = who;
    t.appendChild(m); t.appendChild(c);
    stream.appendChild(t);
    window.scrollTo(0, document.body.scrollHeight);
    return { row: t, margin: m, body: c.querySelector(".body") };
  }

  function youSaid(text) {
    const t = turn("You"); t.body.classList.add("you"); t.body.textContent = text;
  }
  function ensureOpenReply() {
    if (!openReply) {
      openReply = turn("Alpha");
      openReply.cursor = document.createElement("span");
      openReply.cursor.className = "cursor";
      openReply.body.appendChild(openReply.cursor);
      openReply.acc = [];
    }
    return openReply;
  }
  function appendDelta(tok) {
    const r = ensureOpenReply();
    r.acc.push(tok);
    r.cursor.insertAdjacentText("beforebegin", tok);
    window.scrollTo(0, document.body.scrollHeight);
  }
  function finishReply(finalText) {
    const r = ensureOpenReply();
    r.body.textContent = assembleReply(r.acc, finalText);   // authoritative
    openReply = null;
  }
  function wholeLine(text) {   // an unsolicited 'said' (background musing)
    const t = turn("Alpha"); t.body.textContent = text;
  }
  function marginNote(text, tick) {
    // attach to the open reply's margin if any, else the last Alpha turn
    const target = openReply ? openReply.margin
      : (function () {
          const rows = stream.querySelectorAll(".turn");
          return rows.length ? rows[rows.length - 1].querySelector(".margin") : null;
        })();
    if (!target) return;
    const n = document.createElement("div");
    n.className = "note" + (tick ? " tick" : "");
    n.textContent = text;
    target.appendChild(n);
  }

  const es = new EventSource("/stream");
  es.addEventListener("reply_delta", e => appendDelta(JSON.parse(e.data)));
  es.addEventListener("reply_done", e => finishReply(JSON.parse(e.data)));
  es.addEventListener("said", e => wholeLine(JSON.parse(e.data)));
  es.addEventListener("thought", e => marginNote(JSON.parse(e.data), false));
  es.addEventListener("feeling", e => {
    const word = JSON.parse(e.data);
    root.style.setProperty("--acc", accentFor(word));
    moodEl.textContent = String(word).toUpperCase();
  });
  es.addEventListener("state", e => {
    const s = JSON.parse(e.data);
    app.className = stateClassFor(s);
    stateEl.textContent = String(s).toUpperCase();
  });

  const form = document.getElementById("composer");
  const input = document.getElementById("msg");
  form.addEventListener("submit", async ev => {
    ev.preventDefault();
    const msg = input.value.trim();
    if (!msg) return;
    youSaid(msg); input.value = "";
    const resp = await fetch("/send", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ message: msg })
    });
    if (resp.status === 409) {   // busy — restore the text, mark the composer
      input.value = msg; form.classList.add("busy");
      setTimeout(() => form.classList.remove("busy"), 800);
    }
  });
})();
```

- [ ] **Step 7: Create `WebUI/templates/index.html`**

```html
<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Alpha</title>
  <link rel="stylesheet" href="{{ url_for('static', filename='app.css') }}">
</head>
<body>
  <div id="app" class="st-idle">
    <header class="hdr">
      <div class="bars"><i></i><i></i><i></i><i></i><i></i></div>
      <div class="wordmark">ALPHA</div>
      <div class="spacer"></div>
      <div class="state" id="state">IDLE</div>
      <div class="divdot">·</div>
      <div class="mood" id="mood">NEUTRAL</div>
    </header>
    <main class="stream" id="stream"></main>
    <form class="composer" id="composer" autocomplete="off">
      <input id="msg" placeholder="Say something to Alpha…">
      <button type="submit">Send</button>
    </form>
  </div>
  <script src="{{ url_for('static', filename='mood.js') }}"></script>
  <script src="{{ url_for('static', filename='state.js') }}"></script>
  <script src="{{ url_for('static', filename='app.js') }}"></script>
</body>
</html>
```

- [ ] **Step 8: Point the routes at the new pages**

In `WebUI/server.py`, change the index route and add the dev route:

```python
@app.route("/")
def index():
    return render_template("index.html")


@app.route("/dev")
def dev():
    return render_template("dev.html")
```

- [ ] **Step 9: Run to verify the frontend tests pass**

Run: `python -m pytest WebUI/tests/test_frontend.py -v`
Expected: PASS (the Node assembler test is skipped if Node is absent; everything else passes).

- [ ] **Step 10: Manual smoke check (no automated browser)**

Run: `python -m WebUI.server` and open `http://127.0.0.1:5005/`.
Expected: the Swiss page loads; typing a message shows a `You` line, then Alpha's reply types itself out token by token; the header state word and bars change; the accent color shifts with mood; thoughts appear in the left margin. (Requires the model present. If absent, the page still loads and `/send` returns 503.) Stop the server with Ctrl-C.

- [ ] **Step 11: Commit**

```bash
git add WebUI/templates/index.html WebUI/static/app.css WebUI/static/app.js WebUI/static/mood.js WebUI/static/state.js WebUI/server.py WebUI/tests/test_frontend.py
git commit -m "feat(webui): Swiss frontend — streamed replies, level-bars presence mark, mood-accent palette"
```

---

## Final verification

- [ ] **Run the full suite**

Run: `python -m pytest -q`
Expected: all green except the known pre-existing live-model flake `LLMRunner/tests/test_llm_live.py::test_extractor_populates_graph` (unrelated to this phase).

- [ ] **Confirm the definition of done** (spec §9): streaming primitives added and non-streaming callers unchanged (T1); `_respond` streams with a blocking fallback (T2); `say()` reply_done vs said (T2); server drops double-said, adds heartbeat + busy-guard (T3); `GET /` serves the Swiss interface with streamed replies, animated mark, mood-accent palette, and `GET /dev` still serves the bare page (T4).

## Self-review notes (author)

- **Spec coverage:** §5 streaming LLM → T1; §5 `_respond` + §5 `say()` → T2; §5 server → T3; §5 frontend (index/app.css/app.js/mood.js/state.js) → T4. §4 palette → mood.js + drift-guard test (T4). §8 tests → each task's tests; integration test is opt-in and covered by the manual smoke check + existing integration harness. §7 error handling: fallback (T2), busy-guard/heartbeat (T3), unknown-mood default + assembler reconciliation (T4).
- **No placeholders:** every code and test block is concrete.
- **Type consistency:** `reply_delta`/`reply_done`/`said` names match across T2 (emit), T3 (server contract), T4 (handlers); `accentFor`/`stateClassFor`/`assembleReply` defined and used consistently; `_turn_lock`/`_HEARTBEAT_S` defined in T3 and referenced by its tests.

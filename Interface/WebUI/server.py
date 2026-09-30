"""Flask backend for Alpha's web interface.

Alpha is a synthetic mind; this server lets a browser watch it think and speak.
It registers a sink so every event the mind narrates (thought / feeling / state /
said / heard) fans out to each connected browser over Server-Sent Events, and
takes user messages by POST. The mind (Alpha.Brain) never knows a UI exists.
"""
from __future__ import annotations

import json
import logging
import os
import queue
import re
import threading

from flask import Flask, Response, jsonify, request, render_template

from Core import Alpha
from Core.config import setting

HOST = setting("ALPHA_WEB_HOST", "127.0.0.1", "Address the web interface listens on.")
PORT = setting("ALPHA_WEB_PORT", 5005, "Port of the web interface (chat at /, console at /console).")

log = logging.getLogger("alpha.web")

app = Flask(__name__)

from Interface.WebUI.console import bp as _console_bp  # noqa: E402  (the Mind Console)
app.register_blueprint(_console_bp)

# ---- pub/sub: one bounded queue per connected browser --------------------
_subscribers: set[queue.Queue] = set()
_sub_lock = threading.Lock()
_MAX_Q = setting("ALPHA_WEB_EVENT_QUEUE", 1000, "Events buffered per connected browser.")
_MAX_MSG = setting("ALPHA_WEB_MAX_MESSAGE_CHARS", 8000, "Longest message accepted from the browser.")
_HEARTBEAT_S = setting("ALPHA_WEB_HEARTBEAT_S", 15.0, "Seconds between keep-alive pings on the stream.")
_UPLOAD_MB = setting("ALPHA_READ_MAX_UPLOAD_MB", 20, "Largest document accepted from the chat upload (MB).")
_turn_lock = threading.Lock()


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
    return render_template("index.html")


@app.route("/dev")
def dev():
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


def _safe_name(filename: str) -> str:
    """A bare, harmless file name: no directories, no odd characters."""
    base = os.path.basename((filename or "").replace("\\", "/"))
    return re.sub(r"[^A-Za-z0-9._ ()-]", "_", base).strip(" .")


@app.route("/upload", methods=["POST"])
def upload():
    """Put a document in Alpha's library; it reads it in its own time."""
    from Core.paths import library_dir
    from Memory_Drive.Reading.sources import TYPES
    f = request.files.get("file")
    if f is None:
        return ("no file", 400)
    name = _safe_name(f.filename)
    stem, ext = os.path.splitext(name)
    if not stem or ext.lower() not in {t.lower() for t in TYPES}:
        return ("unsupported file type", 400)
    cap = _UPLOAD_MB * 1024 * 1024
    data = f.read(cap + 1)
    if len(data) > cap:
        return ("file too large", 413)
    folder = library_dir()
    path, i = os.path.join(folder, name), 1
    while os.path.exists(path):
        path = os.path.join(folder, f"{stem} ({i}){ext}")
        i += 1
    with open(path, "wb") as out:
        out.write(data)
    saved = os.path.basename(path)
    _publish("thought", f"a new document to read: {saved}")
    return jsonify({"saved": saved})


def _lookup_policy():
    """The live mind's web-learning switch, or the saved one when no mind runs."""
    pol = getattr(_brain, "lookup_policy", None)
    if pol is not None:
        return pol
    from Core.paths import state_path
    from Executive_Drive.Inquiry import EgressPolicy
    return EgressPolicy(state_path("web_learning.json"))


@app.route("/api/lookup", methods=["GET", "POST"])
def lookup_switch():
    """Web learning on or off: off keeps Alpha fully offline."""
    pol = _lookup_policy()
    if request.method == "POST":
        on = (request.get_json(silent=True) or {}).get("enabled")
        if not isinstance(on, bool):
            return ('expected {"enabled": true|false}', 400)
        pol.set_enabled(on)
        _publish("thought", "web learning on: I may look things up on Wikipedia" if on
                 else "web learning off: staying offline")
        return jsonify({"enabled": on})
    return jsonify({"enabled": bool(pol.enabled)})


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


if __name__ == "__main__":
    get_brain()  # boot the mind eagerly so its inner life streams right away
    app.run(host=HOST, port=PORT, threaded=True, debug=False)

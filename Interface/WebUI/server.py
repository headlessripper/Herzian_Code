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

from Core import Alpha

log = logging.getLogger("alpha.web")

app = Flask(__name__)

# ---- pub/sub: one bounded queue per connected browser --------------------
_subscribers: set[queue.Queue] = set()
_sub_lock = threading.Lock()
_MAX_Q = 1000
_MAX_MSG = 8000
_HEARTBEAT_S = 15.0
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
    app.run(host="127.0.0.1", port=5005, threaded=True, debug=False)

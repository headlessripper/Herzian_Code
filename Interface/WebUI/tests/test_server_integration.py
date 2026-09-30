import json
import time
import pytest

pytestmark = pytest.mark.integration


def test_send_produces_a_said_event_with_a_real_reply():
    """Heavy: builds the real headless Brain (loads models) and runs one turn."""
    from Interface.WebUI import server
    from Core import Alpha

    server._brain = None
    Alpha.set_event_sink(server._publish)
    import queue
    q = queue.Queue()
    with server._sub_lock:
        server._subscribers.add(q)

    client = server.app.test_client()
    assert client.post("/send", json={"message": "hello, who are you?"}).status_code == 202

    deltas, done = [], None
    deadline = time.time() + 120
    while time.time() < deadline and done is None:
        try:
            name, value = q.get(timeout=5)
        except Exception:
            continue
        if name == "reply_delta":
            deltas.append(value)
        elif name == "reply_done":
            done = value
    assert done, "expected a non-empty reply_done within the timeout"
    assert deltas, "expected at least one reply_delta before reply_done"

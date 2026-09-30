import json
import queue
import threading
import pytest

from Interface.WebUI import server


@pytest.fixture(autouse=True)
def _reset():
    # clean sink + subscribers + cached brain between tests
    from Core import Alpha
    with server._sub_lock:
        server._subscribers.clear()
    server._brain = None
    Alpha.set_event_sink(None)
    if server._turn_lock.locked():
        try:
            server._turn_lock.release()
        except RuntimeError:
            pass
    yield
    with server._sub_lock:
        server._subscribers.clear()
    server._brain = None
    Alpha.set_event_sink(None)
    if server._turn_lock.locked():
        try:
            server._turn_lock.release()
        except RuntimeError:
            pass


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


def test_send_runs_a_turn_and_does_not_publish_said(monkeypatch):
    # The worker must NOT synthesize a 'said' a real Brain narrates reply_delta/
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
    gen = resp.response            # the SSE generator (werkzeug yields bytes)
    first = next(gen)              # ": connected" preamble
    if isinstance(first, bytes):
        first = first.decode("utf-8")
    assert first.startswith(":")
    # nothing published; the next frame must be a heartbeat comment, not a hang
    beat = next(gen)
    if isinstance(beat, bytes):
        beat = beat.decode("utf-8")
    assert beat.startswith(":")    # an SSE comment line
    assert "ping" in beat
    gen.close()


def test_send_is_busy_guarded(monkeypatch):
    server._brain = FakeBrain()
    server._turn_lock.acquire()    # pretend a turn is already in flight
    try:
        client = server.app.test_client()
        assert client.post("/send", json={"message": "hi"}).status_code == 409
    finally:
        server._turn_lock.release()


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
    from Core import Alpha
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

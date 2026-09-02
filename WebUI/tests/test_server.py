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

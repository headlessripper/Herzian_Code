from types import SimpleNamespace

import pytest

from Interface.WebUI import server


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("ALPHA_STATE_DIR", str(tmp_path / "state"))
    server._brain = None
    yield server.app.test_client()
    server._brain = None


def test_switch_defaults_on_and_persists(client):
    assert client.get("/api/lookup").get_json() == {"enabled": True}
    assert client.post("/api/lookup", json={"enabled": False}).get_json() == {"enabled": False}
    assert client.get("/api/lookup").get_json() == {"enabled": False}
    assert client.post("/api/lookup", json={"enabled": "yes"}).status_code == 400


def test_switch_drives_the_live_mind_policy(client):
    seen = []
    pol = SimpleNamespace(enabled=False, set_enabled=lambda on: seen.append(on))
    server._brain = SimpleNamespace(lookup_policy=pol)
    client.post("/api/lookup", json={"enabled": True})
    assert seen == [True]


def test_console_lists_inquiries(client, tmp_path):
    from Executive_Drive.Inquiry import InquiryQueue
    (tmp_path / "state").mkdir()
    q = InquiryQueue(str(tmp_path / "state" / "inquiries.sqlite"))
    q.curious("tides")
    q.close()
    items = client.get("/api/console/inquiries").get_json()["items"]
    assert [i["subject"] for i in items] == ["tides"]

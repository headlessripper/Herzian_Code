import io

import pytest

from Interface.WebUI import server


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("ALPHA_LIBRARY_DIR", str(tmp_path / "lib"))
    monkeypatch.setenv("ALPHA_STATE_DIR", str(tmp_path / "state"))
    server._brain = None
    yield server.app.test_client()
    server._brain = None


def _up(client, name, data=b"hello"):
    return client.post("/upload", data={"file": (io.BytesIO(data), name)},
                       content_type="multipart/form-data")


def test_upload_saves_an_allowed_document(client, tmp_path):
    r = _up(client, "notes.md")
    assert r.status_code == 200 and r.get_json() == {"saved": "notes.md"}
    assert (tmp_path / "lib" / "notes.md").read_bytes() == b"hello"


def test_upload_never_overwrites(client):
    _up(client, "notes.md")
    assert _up(client, "notes.md").get_json() == {"saved": "notes (1).md"}


def test_upload_strips_path_parts(client, tmp_path):
    assert _up(client, "../../evil.md").get_json() == {"saved": "evil.md"}
    assert (tmp_path / "lib" / "evil.md").exists()


def test_upload_rejects_other_types_and_oversize(client, monkeypatch):
    assert _up(client, "run.exe").status_code == 400
    monkeypatch.setattr(server, "_UPLOAD_MB", 0)
    assert _up(client, "big.md").status_code == 413


def test_console_lists_the_ledger(client, tmp_path):
    from Memory_Drive.Reading import ReadingLedger, SourceItem
    (tmp_path / "state").mkdir()
    led = ReadingLedger(str(tmp_path / "state" / "reading.sqlite"))
    led.sync([SourceItem("a.md", "a", "1")])
    led.close()
    items = client.get("/api/console/reading").get_json()["items"]
    assert [i["id"] for i in items] == ["a.md"]


def test_read_now_needs_a_reading_mind(client):
    assert client.post("/api/console/reading/read").status_code == 503


def test_read_now_switches_a_reading_session_without_taking_the_job_slot(client):
    from types import SimpleNamespace
    server._brain = SimpleNamespace(reading=object(), reading_session=False)
    first = client.post("/api/console/reading/read")
    assert first.status_code == 200 and first.get_json() == {"session": True}
    assert client.post("/api/console/reading/read").get_json() == {"session": False}   # again: stop
    assert client.post("/api/console/reading/read").status_code == 200                  # never a 409
    assert client.get("/api/console/reading").get_json()["session"] is True

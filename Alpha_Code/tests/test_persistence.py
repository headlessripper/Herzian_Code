"""Sessions survive a sidecar restart; a run cut off by one is reported, not lost."""
import json
import os

from Alpha_Code.gym.theme import make_task
from Alpha_Code.journal import Journal
from Alpha_Code.server.backend import Backend

from .conftest import FakeCortex, FakeInternal, emb, write


def _backend(home):
    b = Backend(str(home), embedder=emb())
    b.cortex = lambda cid: FakeCortex([])
    b.internal = lambda: FakeInternal()
    return b


def test_sessions_come_back_after_a_restart(tmp_path):
    (tmp_path / "proj").mkdir()
    b = _backend(tmp_path / "home")
    sid = b.m_session_create("", str(tmp_path / "proj"), "llama-server", "default",
                             ["Never edit vendor/"])["id"]
    b.m_session_update(sid, title="My work", pinned=True)
    before = b.m_session_get(sid)
    b2 = _backend(tmp_path / "home")
    after = b2.m_session_get(sid)
    assert after["summary"]["title"] == "My work" and after["summary"]["pinned"] is True
    assert after["record"] == before["record"] and after["turns"] == before["turns"]
    assert after["mode"] == "default" and b2.sessions[sid].constraints == ["Never edit vendor/"]


def test_a_finished_run_keeps_its_turns_and_status(tmp_path):
    t = make_task(2, "B")
    write(tmp_path / "proj", t.files)
    b = _backend(tmp_path / "home")
    sid = b.m_session_create(t.statement, str(tmp_path / "proj"), "llama-server", "bypass")["id"]
    b.sessions[sid].thread.join(120)
    done = b.m_session_get(sid)
    b2 = _backend(tmp_path / "home")
    again = b2.m_session_get(sid)
    assert again["summary"]["status"] == done["summary"]["status"] != "running"
    assert again["turns"] == done["turns"] and again["turns"]


def test_a_run_cut_off_by_a_restart_is_reported_and_can_continue(tmp_path):
    t = make_task(2, "B")
    write(tmp_path / "proj", t.files)
    b = _backend(tmp_path / "home")
    sid = b.m_session_create("", str(tmp_path / "proj"), "llama-server", "default")["id"]
    s = b.sessions[sid]
    s.status = "waiting"                                     # as if the sidecar died mid-run, at an ask
    s._turn({"kind": "ask", "id": "turn-a1", "askId": "a1", "step": 3, "title": "run_command wants to run",
             "reason": "", "command": "pytest", "why": "", "always": False})
    j = Journal(b.journal_path(sid))
    j.write("act1", "write_file", "planned", path="pkg/render.py")
    j.write("act1", "write_file", "started", path="pkg/render.py")
    j.write("act0", "read_file", "done", path="pkg/palette.py")
    b2 = _backend(tmp_path / "home")
    got = b2.m_session_get(sid)
    assert got["summary"]["status"] == "failed" and "interrupted" in got["summary"]["detail"]
    ask = next(x for x in got["turns"] if x.get("askId") == "a1")
    assert ask["answered"] == "expired"
    note = got["turns"][-1]
    assert note["kind"] == "alpha" and "write_file pkg/render.py" in note["text"] and "palette" not in note["text"]
    b2.m_session_send(sid, t.statement)                       # continuing starts a fresh run
    b2.sessions[sid].thread.join(120)
    assert b2.m_session_get(sid)["summary"]["status"] in ("done", "review", "failed")
    assert "interrupted" not in b2.m_session_get(sid)["summary"].get("detail", "")


def test_deleting_a_session_removes_it_for_good(tmp_path):
    (tmp_path / "proj").mkdir()
    b = _backend(tmp_path / "home")
    sid = b.m_session_create("", str(tmp_path / "proj"), "x", "default")["id"]
    b.m_session_delete(sid)
    assert sid not in _backend(tmp_path / "home").sessions


def test_a_damaged_session_file_is_skipped_not_fatal(tmp_path):
    (tmp_path / "proj").mkdir()
    b = _backend(tmp_path / "home")
    sid = b.m_session_create("", str(tmp_path / "proj"), "x", "default")["id"]
    d = tmp_path / "home" / "sessions"
    (d / "broken.json").write_text("{not json", encoding="utf-8")
    (d / "partial.json").write_text(json.dumps({"id": "partial"}), encoding="utf-8")
    b2 = _backend(tmp_path / "home")
    assert sid in b2.sessions and "broken" not in b2.sessions and "partial" not in b2.sessions
    assert sorted(os.listdir(d)) == sorted(["broken.json", "partial.json", f"{sid}.json"])


def test_an_unknown_permission_mode_is_refused_at_create(tmp_path):
    import pytest
    from Alpha_Code.server.backend import RpcError
    (tmp_path / "proj").mkdir()
    b = _backend(tmp_path / "home")
    with pytest.raises(RpcError):
        b.m_session_create("x", str(tmp_path / "proj"), "llama-server", "ask")
    assert b.sessions == {}


def test_a_local_cortex_is_available_only_when_its_server_answers(tmp_path):
    import http.server
    import socket
    import threading

    class Health(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200 if self.path in ("/health", "/v1/models", "/models") else 404)
            self.end_headers()

        def log_message(self, *a):
            pass

    up = http.server.HTTPServer(("127.0.0.1", 0), Health)
    threading.Thread(target=up.serve_forever, daemon=True).start()
    s = socket.socket(); s.bind(("127.0.0.1", 0)); dead = s.getsockname()[1]; s.close()
    b = _backend(tmp_path / "home")
    b.settings["url.lmstudio"] = f"http://127.0.0.1:{up.server_address[1]}/v1"
    b.settings["url.vllm"] = f"http://127.0.0.1:{dead}/v1"
    refs = {r["id"]: r for r in b.m_cortex_list()}
    up.shutdown()
    assert refs["lmstudio"]["available"] is True and refs["vllm"]["available"] is False
    assert refs["vllm"]["detail"].endswith(f":{dead}/v1")

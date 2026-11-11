"""Alpha's commands in the Terminal pane: tests and shell runs both show, with their output,
and a pane opened later (or after a restart) gets what already ran."""
from Alpha_Code.gym.theme import make_task
from Alpha_Code.server.backend import Backend

from .conftest import FakeCortex, FakeInternal, emb, reply, write


def _backend(home, script):
    b = Backend(str(home), embedder=emb())
    b.cortex = lambda cid: FakeCortex(list(script))
    b.internal = lambda: FakeInternal()
    events = []
    b.emit = (lambda orig: (lambda ev, sid=None: (events.append(ev), orig(ev, sid))[1]))(b.emit)
    return b, events


def _run(tmp_path, script):
    t = make_task(2, "B")
    write(tmp_path / "proj", t.files)
    b, events = _backend(tmp_path / "home", script)
    sid = b.m_session_create(t.statement, str(tmp_path / "proj"), "llama-server", "bypass")["id"]
    b.sessions[sid].thread.join(120)
    return b, sid, events


def test_tests_and_commands_show_in_the_terminal_with_their_output(tmp_path):
    b, sid, events = _run(tmp_path, [reply("", [("run_tests", {}), ("run_command", {"command": "echo hello-term"})])])
    cmds = [e for e in events if e["type"] == "terminal.command"]
    outs = [e for e in events if e["type"] == "terminal.output"]
    assert any("pytest" in e["command"] for e in cmds) and any(e["command"] == "echo hello-term" for e in cmds)
    assert any("hello-term" in e["output"] for e in outs)
    assert {e["id"] for e in outs} <= {e["id"] for e in cmds}


def test_the_terminal_history_is_kept_and_survives_a_restart(tmp_path):
    b, sid, _ = _run(tmp_path, [reply("", [("run_command", {"command": "echo kept-line"})])])
    hist = b.m_terminal_history(sid)
    assert any(h["command"] == "echo kept-line" and "kept-line" in h["output"] and h["status"] in ("ok", "failed")
               for h in hist)
    b2, _ = _backend(tmp_path / "home", [])
    assert b2.m_terminal_history(sid) == hist

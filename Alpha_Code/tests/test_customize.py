"""Settings > Customize: adding an MCP server and writing a skill reach Alpha, not just the list."""
import os
import sys
import time

import pytest

from Alpha_Code.gym.theme import make_task
from Alpha_Code.server.backend import RpcError
from Alpha_Code.server.backend import Backend

from .conftest import FakeCortex, FakeInternal, emb, write

FAKE = os.path.join(os.path.dirname(__file__), "fake_mcp.py")


def _backend(home, cortex=None):
    b = Backend(str(home), embedder=emb())
    b.cortex = lambda cid: cortex or FakeCortex([])
    b.internal = lambda: FakeInternal()
    events = []
    b.emit = (lambda orig: (lambda ev, sid=None: (events.append(ev), orig(ev, sid))[1]))(b.emit)
    return b, events


def _wait(pred, s=30):
    end = time.time() + s
    while time.time() < end:
        if pred():
            return True
        time.sleep(0.1)
    return False


def test_an_added_mcp_server_starts_and_lists_its_tools(tmp_path):
    b, events = _backend(tmp_path / "home")
    c = b.m_connectors_add("Fake", sys.executable, [FAKE])
    assert c["kind"] == "mcp" and c["enabled"]
    find = lambda: next(x for x in b.m_connectors_list() if x["id"] == c["id"])
    assert _wait(lambda: find()["tools"] == ["echo"])
    assert any(e["type"] == "connectors.changed" for e in events)
    assert any(t.name == f"mcp__{c['id']}__echo" for t in b.mcp_tools())
    b2, _ = _backend(tmp_path / "home")
    assert any(x["id"] == c["id"] for x in b2.m_connectors_list())
    b.shutdown()


def test_a_server_that_will_not_start_says_why(tmp_path):
    b, _ = _backend(tmp_path / "home")
    c = b.m_connectors_add("Broken", os.path.join(str(tmp_path), "no-such-exe"))
    assert _wait(lambda: "failed to start" in next(x for x in b.m_connectors_list() if x["id"] == c["id"]).get("note", ""))


def test_adding_needs_a_name_and_a_command_and_remove_drops_it(tmp_path):
    b, _ = _backend(tmp_path / "home")
    with pytest.raises(RpcError):
        b.m_connectors_add("", "")
    c = b.m_connectors_add("Fake", sys.executable, [FAKE])
    b.m_connectors_remove(c["id"])
    assert all(x["id"] != c["id"] for x in b.m_connectors_list())
    with pytest.raises(RpcError):
        b.m_connectors_remove("builtin")


def test_an_enabled_skill_reaches_the_cortex_and_a_disabled_one_does_not(tmp_path):
    f = FakeCortex([])
    b, _ = _backend(tmp_path / "home", f)
    on = b.m_skills_create("commit-lf", "Commit with LF endings", "Always pass newline='\n' when writing source files.")
    off = b.m_skills_create("loud", "Shout", "WRITE EVERYTHING IN CAPITALS.")
    b.m_connectors_toggle(off["id"], False)
    assert {x["id"]: x["kind"] for x in b.m_connectors_list()}[on["id"]] == "skill"
    t = make_task(2, "B")
    write(tmp_path / "proj", t.files)
    sid = b.m_session_create(t.statement, str(tmp_path / "proj"), "llama-server", "bypass")["id"]
    b.sessions[sid].thread.join(120)
    system = f.seen[0][0]["content"]
    # the cortex sees the skills index (name and when to use it), never a whole skill; use_skill loads it
    assert "commit-lf" in system and "loud" not in system and "CAPITALS" not in system
    assert "newline='\n'" in b.skill_map()["commit-lf"]() and "loud" not in b.skill_map()

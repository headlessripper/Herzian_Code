"""Every Settings row the backend owns changes what Alpha does, not just what is saved."""
import pytest

from herzian.gym.theme import make_task
from herzian.instruments.permissions import Folder, PermissionGate
from herzian.server.backend import Backend, RpcError
from herzian.server.policy import parse_budgets, session_options

from .conftest import FakeCortex, FakeInternal, emb, reply, write


def _b(tmp_path, cortex=None):
    b = Backend(str(tmp_path / "home"), embedder=emb())
    f = cortex or FakeCortex([])
    b.cortex = lambda cid: f
    b.internal = lambda: FakeInternal()
    return b, f


def _proj(tmp_path):
    t = make_task(2, "B")
    write(tmp_path / "proj", t.files)
    return t, str(tmp_path / "proj")


def test_budgets_parse_steps_tokens_and_minutes():
    assert parse_budgets(["25 steps", "200k tokens", "30 min"]) == {"steps": 25, "tokens": 200_000, "minutes": 30}
    assert parse_budgets(["$5", "nonsense"]) == {}


def test_session_options_follow_the_settings():
    o = session_options({"code.budgets": ["12 steps"], "capabilities.webLearning": False, "capabilities.downloads": "off",
                         "capabilities.specialists": False, "alpha.remember": False, "alpha.instructions": "Be brief."})
    assert o["max_steps"] == 12 and o["learn"] is False and o["recall"] == "none"
    assert {"web_fetch", "pip_install", "npm_install", "spawn_subagent", "delegate"} <= o["denied"]
    assert "Be brief." in o["guidance"]


def test_instructions_and_budgets_reach_the_session(tmp_path):
    b, f = _b(tmp_path, FakeCortex([reply("", [("list_files", {})]) for _ in range(10)]))
    b.m_settings_set("alpha.instructions", "Always explain the why in one line.")
    b.m_settings_set("code.budgets", ["2 steps"])
    t, proj = _proj(tmp_path)
    sid = b.m_session_create(t.statement, proj, "llama-server", "bypass")["id"]
    b.sessions[sid].thread.join(120)
    assert "Always explain the why in one line." in f.seen[0][0]["content"]
    assert len(f.seen) <= 2 and b.m_session_get(sid)["mission"]["maxSteps"] == 2


def test_web_tools_are_withheld_when_web_learning_is_off(tmp_path):
    b, f = _b(tmp_path)
    b.m_settings_set("capabilities.webLearning", False)
    t, proj = _proj(tmp_path)
    sid = b.m_session_create(t.statement, proj, "llama-server", "bypass")["id"]
    b.sessions[sid].thread.join(120)
    assert "web_fetch" not in b.sessions[sid].proc.box.tools or not b.sessions[sid].proc.box._ok("web_fetch")


def test_bypass_needs_the_setting(tmp_path):
    b, _ = _b(tmp_path)
    (tmp_path / "p").mkdir()
    b.m_settings_set("code.allowBypass", False)
    with pytest.raises(RpcError):
        b.m_session_create("", str(tmp_path / "p"), "llama-server", "bypass")
    b.m_settings_set("code.allowBypass", True)
    assert b.m_session_create("", str(tmp_path / "p"), "llama-server", "bypass")["id"]


def test_allowed_and_always_ask_commands_shape_the_gate(tmp_path):
    g = PermissionGate(mode="default")
    g.set_folders([Folder(str(tmp_path), "run")])
    g.set_command_rules(allow=["pytest*"], ask=["git push*"])
    assert g.check("run_command", "run", str(tmp_path), "pytest -q").verdict == "allow"
    assert g.check("run_command", "run", str(tmp_path), "npm i").verdict == "ask"
    g.set_mode("bypass", by_user=True)
    assert g.check("run_command", "run", str(tmp_path), "git push origin main").verdict == "ask"


def test_default_cortex_is_the_settings_row(tmp_path):
    b, _ = _b(tmp_path)
    b.m_settings_set("code.defaultCortex", "ollama")
    assert b.default_cortex() == "ollama"
    (tmp_path / "p").mkdir()
    sid = b.m_session_create("", str(tmp_path / "p"), "llama-server", "default")["id"]
    b.m_cortex_switch(sid, "lmstudio", True)
    assert b.m_settings_get()["code.defaultCortex"] == "lmstudio"


def test_switching_everywhere_moves_every_session_and_the_default(tmp_path):
    b, _ = _b(tmp_path)
    (tmp_path / "p").mkdir()
    a = b.m_session_create("", str(tmp_path / "p"), "llama-server", "default")["id"]
    c = b.m_session_create("", str(tmp_path / "p"), "llama-server", "default")["id"]
    seen = []
    b.emit = lambda ev, *rest: seen.append(ev)
    r = b.m_cortex_switch(a, "lmstudio", everywhere=True)
    assert r["sessions"] == 2
    missions = {e["sessionId"]: e["mission"]["cortex"]["id"] for e in seen if e.get("type") == "mission"}
    assert missions == {a: "lmstudio", c: "lmstudio"}       # the top bar updates without a reload
    assert b._session(a).cortex_id == b._session(c).cortex_id == "lmstudio"
    assert b.default_cortex() == "lmstudio"
    b.m_cortex_switch(a, "ollama")                     # this session only
    assert b._session(a).cortex_id == "ollama" and b._session(c).cortex_id == "lmstudio"
    assert b.default_cortex() == "lmstudio"


def test_frontier_cortexes_wait_for_the_frontier_switch(tmp_path):
    b, _ = _b(tmp_path)
    b.m_settings_set("code.frontier", False)
    fr = [c for c in b.m_cortex_list() if c["where"] == "frontier"]
    assert fr and all(c["available"] is False and "Frontier" in c["note"] for c in fr)


def test_the_budgets_row_stores_steps_and_minutes_by_position():
    assert parse_budgets(["12", "30", "5"]) == {"steps": 12, "minutes": 30}
    assert parse_budgets(["", "", ""]) == {}


def test_a_job_is_told_its_capabilities_and_web_tools_turned_off_say_why(tmp_path):
    b, f = _b(tmp_path, FakeCortex([reply("", [("capability_search", {"need": "search the web for the docs"})]) for _ in range(3)]))
    b.m_settings_set("capabilities.webLearning", False)
    b.m_settings_set("code.budgets", ["2 steps"])
    t, proj = _proj(tmp_path)
    sid = b.m_session_create(t.statement, proj, "llama-server", "bypass")["id"]
    b.sessions[sid].thread.join(120)
    system = f.seen[0][0]["content"]
    assert "the tools in your list are only the ones loaded for this task" in system and "tools are exposed to you now" in system
    spec = next(s for s in f.seen_tools[0] if s["function"]["name"] == "capability_search") if hasattr(f, "seen_tools") else None
    box = b.sessions[sid].proc.box
    web = next(r for r in box.hci.index() if r.id == "web_fetch")
    assert web.state == "disabled" and "Settings > Capabilities" in web.reason
    assert spec is None or "shortlist" in spec["function"]["description"]
    assert b.m_capabilities_list()["counts"]["registered"] > 80

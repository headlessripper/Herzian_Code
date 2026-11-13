"""The permission gate: what an "always allow" answer may cover."""
import os

from Alpha_Code.instruments.permissions import Folder, PermissionGate


def _gate(tmp_path):
    proj = tmp_path / "proj"
    (proj / "src").mkdir(parents=True)
    g = PermissionGate(mode="default")
    g.set_folders([Folder(str(proj), "run")])
    return g, proj.resolve()


def test_always_on_the_project_folder_stays_inside_it(tmp_path):
    g, proj = _gate(tmp_path)
    d = g.check("run_tests", "run", str(proj), "pytest -q")
    assert d.verdict == "ask"
    rule = g.pending[d.ask_id].always
    assert rule == os.path.join(str(proj), "*")
    assert not rule.startswith(os.path.join(str(tmp_path), "*"))


def test_always_on_a_file_covers_its_folder_only(tmp_path):
    g, proj = _gate(tmp_path)
    d = g.check("write_file", "edit", str(proj / "src" / "a.py"))
    assert g.pending[d.ask_id].always == os.path.join(str(proj / "src"), "*")


def test_an_always_answer_never_reaches_outside_the_project(tmp_path):
    g, proj = _gate(tmp_path)
    d = g.check("run_tests", "run", str(proj), "pytest -q")
    g.answer(d.ask_id, "always")
    assert g.check("run_tests", "run", str(proj / "src"), "pytest -q").verdict == "allow"
    (tmp_path / "other").mkdir()
    assert g.check("run_tests", "run", str(tmp_path / "other"), "pytest -q").verdict == "deny"
    assert all(os.path.commonpath([rule.rstrip("*"), str(proj)]) == str(proj) for _, rule in g.always)


def test_free_folders_need_no_asking_but_plan_mode_still_holds(tmp_path):
    from Alpha_Code.instruments.permissions import Folder, PermissionGate
    home, other = tmp_path / "home", tmp_path / "elsewhere"
    home.mkdir(); other.mkdir()
    g = PermissionGate(mode="default")
    g.set_folders([Folder(str(home), "run"), Folder(str(other), "run")])
    g.set_free([str(home)])
    for perm in ("read", "edit", "run"):
        assert g.check("shell", perm, str(home / "a" / "b.py"), command="pytest").verdict == "allow"
    assert g.check("shell", "run", str(other / "x"), command="pytest").verdict == "ask"
    g.set_command_rules(ask=["rm *"])
    assert g.check("shell", "run", str(home), command="rm -rf build").verdict == "ask"
    g.set_mode("plan")
    assert g.check("edit", "edit", str(home / "b.py")).verdict == "deny"


def test_a_session_reaches_the_whole_computer_and_owns_the_user_folder(tmp_path, monkeypatch):
    from Alpha_Code.server.backend import Backend
    from .conftest import emb
    home = tmp_path / "me"; proj = home / "Test_Folder"; proj.mkdir(parents=True)
    monkeypatch.setenv("USERPROFILE", str(home)); monkeypatch.setenv("HOME", str(home))
    b = Backend(str(tmp_path / "ac"), embedder=emb())
    try:
        sid = b.m_session_create("", str(proj), "llama-server", "default")["id"]
        g = b.sessions[sid].gate
        assert g.check("edit", "edit", str(home / "notes" / "x.md")).verdict == "allow"
        anywhere = g.check("shell", "run", str(tmp_path / "other"), command="ls").verdict
        assert anywhere == "ask"                               # outside the user folder: reachable, asked first
        b.m_settings_set("code.fullAccessHome", False)
        assert g.check("edit", "edit", str(home / "notes" / "x.md")).verdict == "ask"
        b.m_settings_set("code.anywhere", False)
        assert g.check("shell", "run", str(tmp_path / "other"), command="ls").verdict == "deny"
    finally:
        b.shutdown()


def test_every_web_site_is_open_to_read_but_installs_still_ask():
    g = PermissionGate(mode="default")
    assert g.check("web_fetch", "network", command="https://example.org/page").verdict == "allow"
    assert g.check("wiki_search", "network", command="clocks").verdict == "allow"
    assert g.check("pip_install", "network", command="requests").verdict == "ask"

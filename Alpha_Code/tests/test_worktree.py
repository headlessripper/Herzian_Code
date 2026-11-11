"""Settings > Code > A worktree for every session: Alpha works on its own branch; your checkout
stays untouched until you put the changes on the ground."""
import os
import subprocess
import time

from Alpha_Code.server.backend import Backend

from .conftest import FakeCortex, FakeInternal, emb, reply


def _git(cwd, *a):
    return subprocess.run(["git", *a], cwd=cwd, capture_output=True, text=True, check=True).stdout.strip()


def _repo(tmp_path):
    p = tmp_path / "proj"
    p.mkdir()
    _git(p, "init", "-q", "-b", "main")
    _git(p, "config", "user.email", "t@example.com")
    _git(p, "config", "user.name", "T")
    (p / "a.txt").write_text("one\n", encoding="utf-8")
    _git(p, "add", "-A")
    _git(p, "commit", "-qm", "init")
    return p


def test_a_session_works_in_its_own_worktree_and_lands_on_your_checkout(tmp_path):
    proj = _repo(tmp_path)
    b = Backend(str(tmp_path / "home"), embedder=emb())
    f = FakeCortex([reply("", [("write_file", {"path": "b.txt", "content": "two\n"})])])
    b.cortex = lambda cid: f
    b.internal = lambda: FakeInternal()
    b.m_settings_set("code.worktree", True)
    b.m_settings_set("code.branchPrefix", "alpha")
    sid = b.m_session_create("add b.txt", str(proj), "llama-server", "bypass")["id"]
    s = b.sessions[sid]
    s.thread.join(120)
    full = b.m_session_get(sid)
    assert full["worktree"] != str(proj) and full["branch"] == f"alpha/{sid}"
    assert os.path.exists(os.path.join(full["worktree"], "b.txt")) and not (proj / "b.txt").exists()
    assert any(x["path"] == "b.txt" for x in b.m_changes_list(sid)["files"])
    b.m_changes_land(sid)
    assert (proj / "b.txt").read_text(encoding="utf-8") == "two\n"
    assert _git(proj, "rev-parse", "--abbrev-ref", "HEAD") == "main"


def test_without_the_setting_alpha_works_in_the_folder_itself(tmp_path):
    proj = _repo(tmp_path)
    b = Backend(str(tmp_path / "home"), embedder=emb())
    b.m_settings_set("code.worktree", False)
    sid = b.m_session_create("", str(proj), "llama-server", "default")["id"]
    assert b.m_session_get(sid)["worktree"] == str(proj)


def test_auto_archive_files_landed_sessions_after_a_day(tmp_path):
    proj = _repo(tmp_path)
    b = Backend(str(tmp_path / "home"), embedder=emb())
    b.m_settings_set("code.autoArchive", True)
    sid = b.m_session_create("", str(proj), "llama-server", "default")["id"]
    b.sessions[sid].landed = time.time() - 2 * 86400
    assert next(x for x in b.m_session_list()["sessions"] if x["id"] == sid)["archived"] is True


def test_this_pc_lists_projects_and_prunes_stale_worktrees(tmp_path):
    proj = _repo(tmp_path)
    b = Backend(str(tmp_path / "home"), embedder=emb())
    b.m_settings_set("code.worktree", True)
    sid = b.m_session_create("", str(proj), "llama-server", "default")["id"]
    ov = b.m_projects_overview()
    assert ov[0]["name"] == "proj" and ov[0]["branch"] == "main" and ov[0]["worktrees"][0]["sessionId"] == sid
    b.m_session_update(sid, archived=True)
    assert b.m_worktrees_prune() == {"removed": 1}
    assert b.m_session_get(sid)["worktree"] == str(proj)


def test_the_bridge_reads_this_computer(tmp_path):
    b = Backend(str(tmp_path / "home"), embedder=emb())
    info = b.m_system_info()
    assert info["host"] and info["cpu"]["cores"] > 0 and info["memory"].get("totalMb", 1) > 0
    assert any(t["name"] == "python" for t in info["toolchain"]) and info["alpha"]["sessions"] == 0

"""The project folder is where relative paths start, not a fence: attached files are read where they are, absolute
and ~ paths reach anywhere, and the person is asked before anything outside the allowed folders."""
from pathlib import Path

from herzian.instruments.cortex import ToolCall
from herzian.instruments.permissions import Folder, PermissionGate
from herzian.instruments.tools import ToolBox, ToolContext, Workspace


def _box(tmp_path, asked):
    repo = tmp_path / "repo"
    repo.mkdir()
    gate = PermissionGate(mode="default")
    gate.set_folders([Folder(str(repo), "run")])
    ws = Workspace(str(repo))
    return ToolBox(ToolContext(ws, gate, lambda req: asked.append(req.target) or "once")), ws


def test_an_attached_file_outside_the_project_is_read_by_its_name(tmp_path):
    elsewhere = tmp_path / "Downloads"
    elsewhere.mkdir()
    (elsewhere / "report.txt").write_text("quarterly numbers", encoding="utf-8")
    asked = []
    box, ws = _box(tmp_path, asked)
    ws.attach([str(elsewhere / "report.txt")])
    out = box.dispatch(ToolCall("c1", "read_file", {"path": "report.txt"}))
    assert "quarterly numbers" in out
    out = box.dispatch(ToolCall("c2", "read_file", {"path": str(elsewhere / "report.txt")}))
    assert "quarterly numbers" in out


def test_any_folder_can_be_listed_and_searched_by_absolute_path(tmp_path):
    other = tmp_path / "notes"
    other.mkdir()
    (other / "a.md").write_text("the key is blue", encoding="utf-8")
    asked = []
    box, _ = _box(tmp_path, asked)
    assert str(other / "a.md") in box.dispatch(ToolCall("c1", "list_files", {"folder": str(other)}))
    assert "the key is blue" in box.dispatch(ToolCall("c2", "grep", {"pattern": "blue", "folder": str(other)}))
    assert asked                                        # outside the allowed folders: the person was asked


def test_attaching_a_file_lets_it_be_read_without_asking(tmp_path):
    from herzian.server.session import Session
    f = tmp_path / "elsewhere" / "doc.txt"
    f.parent.mkdir()
    f.write_text("hi", encoding="utf-8")
    s = Session.__new__(Session)
    s.gate = PermissionGate(mode="default")
    s.gate.set_folders([Folder(str(tmp_path / "repo"), "run")])
    Session._grant_attached(s, [str(f)])
    assert s.gate.check("read_file", "read", str(f)).verdict == "allow"


def test_home_paths_expand(tmp_path, monkeypatch):
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    monkeypatch.setenv("HOME", str(tmp_path))
    ws = Workspace(str(tmp_path / "repo"))
    assert ws.path("~/x.txt") == (tmp_path / "x.txt").resolve()

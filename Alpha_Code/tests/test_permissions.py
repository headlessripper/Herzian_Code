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

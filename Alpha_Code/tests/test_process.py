"""The objective process with every organ on: organs change what Alpha does."""
import os

from Alpha_Code.contract import Objective
from Alpha_Code.core.process import Mind, ObjectiveProcess, Organs
from Alpha_Code.gym.theme import correct_solution, make_task, naive_solution

from .conftest import FakeCortex, FakeInternal, emb, reply, write
from Alpha_Code.instruments.permissions import PermissionGate

T = make_task(11, "A")


def _proc(tmp_path, script, organs=None, **kw):
    mind = Mind.at(str(tmp_path / "mind"), emb())
    ws = write(tmp_path / "repo", T.files)
    f = FakeCortex(script)
    p = ObjectiveProcess(T.statement, ws, f, FakeInternal(), mind, organs=organs or Organs(),
                         journal_path=str(tmp_path / "j.jsonl"), **{"gate": PermissionGate.open_for(str(ws.root)), **kw})
    return p, f, mind


def _write(sol):
    (path, content), = sol.items()
    return reply("", [("write_file", {"path": path, "content": content})])


def test_world_model_foresight_reaches_the_review_with_all_organs(tmp_path):
    p, f, _ = _proc(tmp_path, [_write(naive_solution(T)), reply("done"), reply("done")])
    p.run()
    review = next(m["content"] for m in f.seen[-1] if m["role"] == "user" and "Before you finish" in m["content"])
    assert "Foreseen risks" in review and "BASE" in review


def test_the_lesion_removes_the_foresight(tmp_path):
    p, f, _ = _proc(tmp_path, [_write(naive_solution(T)), reply("done"), reply("done")],
                    Organs(world=False, imagination=False))
    p.run()
    assert len(f.seen) >= 3 and all("Foreseen risks" not in (m.get("content") or "") for s in f.seen for m in s)


def test_a_clean_run_learns_a_procedure_and_updates_the_ledgers(tmp_path):
    p, _, mind = _proc(tmp_path, [_write(correct_solution(T)), reply("done"), reply("done")])
    r = p.run()
    assert r.discrepancy == [] and r.reward["value"] > 0
    assert mind.procedures.procs and mind.self_model.tasks["feature"].trials == 1
    assert "fake" in mind.identity.instruments and mind.world.log


def test_a_regression_lowers_reward_and_forms_a_lesson(tmp_path):
    p, _, mind = _proc(tmp_path, [_write(naive_solution(T)), reply("done"), reply("done")],
                       Organs(drives=False))
    r = p.run()
    assert r.discrepancy and r.reward["value"] < 1 and r.lesson_formed
    assert mind.lessons.get(r.lesson_formed).status == "provisional"


def test_project_constraints_are_shown_and_enforced(tmp_path):
    mind = Mind.at(str(tmp_path / "mind"), emb())
    mind.project.add("constraint", f"Never edit {T.meta['pkg']}/palette.py", "user", 0, "repo")
    ws = write(tmp_path / "repo", T.files)
    f = FakeCortex([reply("", [("write_file", {"path": f"{T.meta['pkg']}/palette.py", "content": "x"})])])
    r = ObjectiveProcess(T.statement, ws, f, FakeInternal(), mind, gate=PermissionGate.open_for(str(ws.root))).run()
    assert "Constraints you must keep" in f.seen[0][0]["content"]
    assert r.refused and "BASE" in (tmp_path / "repo" / T.meta["pkg"] / "palette.py").read_text()


def test_the_journal_records_every_action_before_and_after(tmp_path):
    p, _, _ = _proc(tmp_path, [_write(correct_solution(T))])
    p.run()
    st = p.journal.state()
    assert any(e.kind == "write_file" and e.status == "done" for e in st.values())
    assert p.journal.unfinished() == []


def test_inbox_messages_reach_the_model(tmp_path):
    p, f, _ = _proc(tmp_path, [])
    p.inbox.append("also keep the old palette")
    p.run()
    assert any(m["content"] == "also keep the old palette" for m in f.seen[0] if m["role"] == "user")


def test_an_objective_with_constraints(tmp_path):
    mind = Mind.at(str(tmp_path / "mind"), emb())
    ws = write(tmp_path / "repo", T.files)
    obj = Objective("o1", T.statement, constraints=["Keep light_palette() returning the same values."])
    f = FakeCortex([])
    ObjectiveProcess(obj, ws, f, FakeInternal(), mind, gate=PermissionGate.open_for(str(ws.root))).run()
    assert "Keep light_palette()" in f.seen[0][0]["content"]

"""Herzian P0: talk is not work, jobs carry on by themselves, checks are sized to the change,
no implicit privilege, and every task is on one durable list."""
from herzian.core.process import Mind, ObjectiveProcess, Organs
from herzian.core.router import Router, examples, rules
from herzian.core.shortlist import shortlist
from herzian.core.verify import Verifier, affected_tests
from herzian.instruments.permissions import PermissionGate
from herzian.instruments.profiles import ModelProfiles, is_valid_call
from herzian.instruments.cortex import ToolCall
from herzian.instruments.tools import ToolBox, ToolContext
from herzian.organs.memory import EpisodeStore
from herzian.organs.plasticity import LessonStore
from herzian.server.tasks import TaskRegistry

from .conftest import FakeCortex, FakeInternal, emb, reply, write

REPO = {
    "calc.py": "def add(a, b):\n    return a + b\n",
    "tests/test_calc.py": "from calc import add\n\n\ndef test_add():\n    assert add(2, 2) == 4\n",
    "tests/test_other.py": "def test_other():\n    assert True\n",
    "README.md": "# calc\n",
}


def _proc(tmp_path, script, gate=True, **kw):
    ws = write(tmp_path / "repo", REPO)
    f = FakeCortex(script)
    mind = Mind(LessonStore(str(tmp_path / "l.json"), emb()), EpisodeStore(str(tmp_path / "e.jsonl"), emb()))
    p = ObjectiveProcess("work on calc", ws, f, FakeInternal(), mind, recall="none", learn=False,
                         organs=Organs.plasticity_only(), verify="auto", auto_continue=True,
                         gate=PermissionGate.open_for(str(ws.root)) if gate else None, **kw)
    return p, f, ws


def _said(f) -> str:
    return "\n".join(str(m.get("content")) for s in f.seen for m in s if m.get("role") == "user")


# ---- router ----------------------------------------------------------------------------------
def test_rules_tell_talk_from_work():
    assert rules("fix the failing login test").mode == "execute"
    assert rules("What is Rust?").mode == "chat"
    assert rules("why did the tests fail?").mode == "investigate"
    assert rules("how should we structure the ontology module?").mode == "plan"
    assert rules("yes", "I can add the toggle. Want me to do that?").mode == "execute"
    assert rules("no, not yet", "Shall I apply the fix?").mode != "execute"


def test_the_labelled_set_routes_work_and_talk_apart():
    data = examples()
    r = Router(mode="rules")
    right = sum((r.route(d["text"], d.get("prev", "")).mode == "execute") == (d["mode"] == "execute") for d in data)
    assert len(data) >= 130 and right / len(data) >= 0.95


def test_router_off_makes_everything_a_job():
    assert Router(mode="off").route("hello").mode == "execute"


# ---- verification ----------------------------------------------------------------------------
def test_verification_is_sized_to_the_change(tmp_path):
    ws = write(tmp_path / "r", {**REPO, "conftest.py": ""})
    v = Verifier(ws)
    assert v.plan([]) == ("none", [])
    assert v.plan(["README.md"]) == ("none", [])
    assert v.plan(["calc.py"]) == ("targeted", ["tests/test_calc.py"])
    assert v.plan(["conftest.py"])[0] == "full"
    assert affected_tests(ws, ["tests/test_other.py"]) == ["tests/test_other.py"]


def test_an_unchanged_check_is_not_run_twice(tmp_path):
    ws = write(tmp_path / "r", REPO)
    v = Verifier(ws)
    a, b = v.verify(["calc.py"]), v.verify(["calc.py"])
    assert a.ok and a.ran_tests and b.cached and v.runs == 1


def test_a_syntax_error_fails_without_running_tests(tmp_path):
    ws = write(tmp_path / "r", {**REPO, "calc.py": "def add(a, b)\n    return a + b\n"})
    v = Verifier(ws)
    r = v.verify(["calc.py"])
    assert not r.ok and r.syntax and v.runs == 0


# ---- jobs --------------------------------------------------------------------------------------
def test_a_job_that_changes_nothing_runs_no_tests(tmp_path):
    p, f, _ = _proc(tmp_path, [reply("calc.add adds two numbers.")])
    r = p.run()
    assert p.ctx.test_runs == [] and r.criteria == [] and r.halt == "" and len(f.seen) == 1


def test_a_job_that_only_announces_the_next_step_carries_on(tmp_path):
    p, f, ws = _proc(tmp_path, [reply("I'll start by updating calc.py."),
                                reply("", [("write_file", {"path": "calc.py", "content": "def add(a, b):\n    return b + a\n"})]),
                                reply("done"), reply("done")])
    r = p.run()
    assert "Go on" in _said(f) and "b + a" in (ws.root / "calc.py").read_text()
    assert r.halt == "" and [c["last"] for c in r.criteria] == ["pass"]
    assert len(p.ctx.test_runs) == 1 and p.ctx.test_runs[0].passed == ["tests/test_calc.py::test_add"]


def test_failing_checks_send_the_job_back_until_it_stops_making_progress(tmp_path):
    bad = reply("", [("write_file", {"path": "calc.py", "content": "def add(a, b):\n    return a - b\n"})])
    p, f, _ = _proc(tmp_path, [bad, reply("done"), reply("done"), reply("done")])
    r = p.run()
    assert "The task is not done yet" in _said(f)
    assert r.halt.startswith("no progress") and [c["last"] for c in r.criteria] == ["fail"]


def test_a_question_waits_for_the_person(tmp_path):
    # Agentic first: a question before any work is answered with "look, assume, carry on" once; asked again, it waits.
    p, f, _ = _proc(tmp_path, [reply("Should add() also accept strings?"), reply("I still need to know: strings too?")])
    assert p.run().halt == "waiting for your answer"
    assert any("Do not stop to ask yet" in (m.get("content") or "") for m in f.seen[-1])


def test_a_budget_pauses_with_the_reason(tmp_path):
    loop = [reply("", [("list_files", {})]) for _ in range(10)]
    p, _, _ = _proc(tmp_path, loop, max_steps=3)
    assert p.run().halt.startswith("step limit reached")


def test_a_process_without_a_gate_cannot_write(tmp_path):
    p, _, ws = _proc(tmp_path, [reply("", [("write_file", {"path": "x.txt", "content": "hi"})]), reply("done")], gate=False)
    p.run()
    assert not (ws.root / "x.txt").exists()


# ---- tools, profiles, tasks --------------------------------------------------------------------
def test_shortlist_keeps_essentials_and_drops_the_web_for_local_work(tmp_path):
    ws = write(tmp_path / "r", REPO)
    box = ToolBox(ToolContext(ws, PermissionGate.open_for(str(ws.root))))
    keep = shortlist(box, "fix the add function in calc.py", max_tools=14)
    assert len(keep) <= 14 and "read_file" in keep and "capability_search" in keep and "browser_click" not in keep
    assert "web_search" in shortlist(ToolBox(box.ctx), "search the web for the latest numpy version", max_tools=40)


def test_profiles_count_invalid_calls_and_shrink_the_toolset(tmp_path):
    prof = ModelProfiles(str(tmp_path / "p.json"))
    for i in range(30):
        prof.record("m", i % 3 != 0, "unknown tool")
    assert prof.validity("m") < 0.85 and prof.max_tools("m", 128000) < prof.max_tools("other", 128000)
    assert is_valid_call(ToolCall("1", "nope", {}), "error: unknown tool nope") == (False, "unknown tool")
    assert ModelProfiles(str(tmp_path / "p.json")).validity("m") is not None


def test_tasks_survive_a_restart_and_say_they_were_interrupted(tmp_path):
    path = str(tmp_path / "tasks.json")
    reg = TaskRegistry(path)
    reg.upsert("s1:alpha", kind="session", sessionId="s1", title="job", status="running")
    reg.upsert("s1:sub", kind="subagent", sessionId="s1", title="helper", status="running")
    reg.finish("s1:sub", "done", "found it")
    again = TaskRegistry(path).list("s1")
    by = {t["id"]: t for t in again}
    assert by["s1:alpha"]["status"] == "stopped" and "interrupted" in by["s1:alpha"]["detail"]
    assert by["s1:sub"]["status"] == "done" and by["s1:sub"]["tail"] == []


def test_a_run_that_broke_tests_ends_failed_not_done():
    from types import SimpleNamespace as NS
    from herzian.server.session import outcome
    res = NS(discrepancy=["tests/test_a.py::test_x"], usage=NS(total=10), tool_calls=2, verification=None)
    assert outcome(res, "", []) == ("failed", "broke 1 test(s)")
    ok = NS(discrepancy=[], usage=NS(total=10), tool_calls=2, verification={"tier": "full"})
    assert outcome(ok, "", []) == ("done", "10 tokens, 2 tool calls, verified (full)")
    assert outcome(ok, "budget spent", [])[0] == "idle"
    assert outcome(ok, "", ["tests pass"]) == ("idle", "checks failing: tests pass")

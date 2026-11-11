"""Alpha's own mind (Core.mind.AlphaMind) is the one pathway every job goes through: recall before,
the cycle's learning after, told memory from what the person types, sleep and the morning summary."""
import time

from Alpha_Code.gym.theme import make_task
from Alpha_Code.server.backend import Backend, sleep_due
from Alpha_Code.server.engine import Engine, mentions_of

from .conftest import FakeCortex, FakeInternal, emb, reply, write


def _engine(tmp_path) -> Engine:
    e = Engine(str(tmp_path), emb()).start()
    assert e.ready.wait(60) and not e.error
    return e


def _b(tmp_path, replies=None):
    b = Backend(str(tmp_path / "home"), embedder=emb())
    f = FakeCortex(replies or [])
    b.cortex = lambda cid: f
    b.internal = lambda: FakeInternal()
    b.engine.start()
    assert b.engine.ready.wait(60)
    return b, f


def test_a_job_is_one_cycle_that_moves_feeling_and_is_remembered(tmp_path):
    e = _engine(tmp_path)
    before = e.state()
    rec = e.experience("Fix quoted newlines in read_csv", "csvio", "done", "3/3 checks", ["edit_file", "run_tests"])
    assert rec["action"] == "code_task" and rec["outcome"] == "assisted"
    after = e.state()
    assert after["memories"] > before["memories"] and after["concepts"] > 0
    assert after["cycles"][0]["objective"].startswith("Fix quoted newlines")
    bad = e.experience("Fix quoted newlines again", "csvio", "failed")
    assert bad["outcome"] == "code_task_failed" and bad["rpe"] < rec["rpe"]


def test_recall_brings_what_was_told_into_the_guidance(tmp_path):
    e = _engine(tmp_path)
    e.told("Always use LF line endings in csvio", "csvio")
    g = e.guidance("make the csv writer use the right line endings", "csvio")
    assert "Always use LF line endings in csvio" in g and g.startswith("What this brings to mind")


def test_per_account_memory_keeps_people_apart(tmp_path):
    e = _engine(tmp_path)
    e.told("My deploy key lives in vault path secret/ops", "ops", person="Phone")
    e.told("Deploy with the blue-green script", "ops", person="")
    mine = e.recall("deploy ops", person="")["memories"]
    assert "Deploy with the blue-green script" in mine and not any("vault" in m for m in mine)
    assert any("vault" in m for m in e.recall("deploy ops", person=None)["memories"])


def test_sleep_fades_links_merges_and_reports(tmp_path):
    e = _engine(tmp_path)
    for i in range(3):
        e.told(f"The parser handles quoted fields case {i}", "csvio")
    rep = e.sleep()
    assert rep["slept"] and rep["after"]["observations"] == rep["before"]["observations"]
    assert e.state()["lastSleep"]["at"] == rep["at"]


def test_graph_concepts_reach_the_memory_canvas(tmp_path):
    b, _ = _b(tmp_path)
    b.engine.told("csvio reads quoted newlines with read_csv", "csvio")
    g = b.m_memory_graph("all")
    concepts = [n for n in g["nodes"] if n["id"].startswith("g:")]
    assert any(n["label"] == "read_csv" for n in concepts)
    why = b.m_memory_why(next(n["id"] for n in concepts if n["label"] == "read_csv"))
    assert why and why[0]["source"] == "told" and "read_csv" in why[0]["text"]


def test_a_session_job_goes_through_the_mind(tmp_path):
    b, f = _b(tmp_path, [reply("", [("list_files", {})]) for _ in range(6)])
    b.m_settings_set("code.budgets", ["2 steps"])
    b.engine.told("The importer must keep CRLF out of output files", "proj")
    t = make_task(2, "B")
    write(tmp_path / "proj", t.files)
    sid = b.m_session_create(t.statement + " Keep CRLF out of output files.", str(tmp_path / "proj"), "llama-server", "bypass")["id"]
    b.sessions[sid].thread.join(120)
    assert "The importer must keep CRLF out of output files" in f.seen[0][0]["content"]      # perceive
    st = b.m_alpha_mind()
    assert st["cycles"] and st["cycles"][0]["action"] == "code_task"                         # reflect
    assert st["feeling"] is not None and st["sleepOn"] is True


def test_typed_messages_become_told_memory(tmp_path):
    b, _ = _b(tmp_path)
    (tmp_path / "p").mkdir()
    sid = b.m_session_create("", str(tmp_path / "p"), "llama-server", "default")["id"]
    b.sessions[sid].proc = None
    b.sessions[sid].start = lambda *a, **k: None
    b.m_session_send(sid, "The staging database is read-only on Fridays")
    assert any("read-only on Fridays" in m for m in b.engine.recall("staging database Fridays")["memories"])


def test_sleep_clock_and_morning_summary(tmp_path):
    at = lambda h, m: time.struct_time((2026, 11, 12, h, m, 0, 3, 316, -1))
    assert sleep_due(at(2, 5), "2:00", None) and not sleep_due(at(1, 59), "2:00", None)
    assert not sleep_due(at(2, 5), "2:00", "2026-11-12") and sleep_due(at(14, 30), "2:30 pm", None)
    b, _ = _b(tmp_path)
    seen = []
    b._emit = lambda ev, sid=None: seen.append(ev)
    b.m_settings_set("alpha.sleepAt", "2:00")
    b.sleep_tick(at(2, 10))
    assert b.sleep_log["date"] == "2026-11-12" or b.sleep_log.get("last")
    b.sleep_log["date"] = "2026-11-12"
    b.sleep_tick(at(7, 30))
    morning = [e for e in seen if e.get("type") == "notify" and e.get("kind") == "morning"]
    assert len(morning) == 1 and "Slept at" in morning[0]["body"]
    b.sleep_tick(at(8, 0))
    assert len([e for e in seen if e.get("kind") == "morning"]) == 1


def test_mentions_are_names_not_filler():
    assert mentions_of("Fix the read_csv parser for quoted newlines", ["csvio"])[:3] == ["csvio", "read_csv", "parser"]


def test_the_jobs_inner_feeling_flows_back_into_alphas_one_affect(tmp_path):
    e = _engine(tmp_path)
    v0, a0 = e.mood()
    calm = e.experience("Tidy the README", "docs", "done")
    e2 = _engine(tmp_path / "b")
    tense = e2.experience("Tidy the README", "docs", "done", inner=(-0.9, 0.95))
    assert tense["valence"] < calm["valence"] and tense["arousal"] > calm["arousal"]
    assert e.name(0.8, 0.9) != e.name(-0.8, 0.9)
    assert isinstance(v0, float) and isinstance(a0, float)


def test_a_session_streams_its_feeling_and_ends_in_alphas_affect(tmp_path):
    b, _ = _b(tmp_path, [reply("", [("run_tests", {})]) for _ in range(4)])
    seen = []
    b._emit = lambda ev, sid=None: seen.append(ev)
    b.m_settings_set("code.budgets", ["2 steps"])
    t = make_task(3, "A")
    write(tmp_path / "proj", t.files)
    sid = b.m_session_create(t.statement, str(tmp_path / "proj"), "llama-server", "bypass")["id"]
    b.sessions[sid].thread.join(120)
    minds = [e for e in seen if e.get("type") == "alpha.mind"]
    live = [e for e in minds if e["outcome"] == "working"]
    assert live and all(isinstance(e["feeling"], str) and "valence" in e for e in live)
    assert minds[-1]["outcome"] != "working" and minds[-1]["valence"] is not None

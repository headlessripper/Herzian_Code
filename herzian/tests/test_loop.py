from Core.system_msg import msg

from herzian.core.loop import run_objective
from herzian.gym.theme import make_task, naive_solution
from herzian.organs.memory import Episode, EpisodeStore
from herzian.organs.plasticity import LessonStore

from .conftest import FakeCortex, FakeInternal, emb, reply, write
from herzian.instruments.permissions import PermissionGate

T = make_task(1, "A")


def _stores(tmp_path):
    return LessonStore(str(tmp_path / "l.json"), emb()), EpisodeStore(str(tmp_path / "e.jsonl"), emb())


def _naive_script():
    (path, content), = naive_solution(T).items()
    return [reply("", [("write_file", {"path": path, "content": content})]), reply("done"), reply("done")]


def _go(tmp_path, cortex, recall="none", learn=True, stores=None, **kw):
    lessons, episodes = stores or _stores(tmp_path)
    ws = write(tmp_path / "repo", T.files)
    return run_objective(T.statement, ws, cortex, FakeInternal(), recall=recall, learn=learn,
                         lessons=lessons, episodes=episodes, **kw), lessons, episodes


def test_lessons_mode_shows_matched_lessons_and_none_mode_does_not(tmp_path):
    lessons, episodes = _stores(tmp_path)
    scope = T.statement + "\n" + "\n".join(sorted(T.files))
    lessons.add_provisional({"situation": "s", "mistake": "m", "rule": "r", "check": "c"}, scope, {"episode": "e0"})
    f1, f2 = FakeCortex([]), FakeCortex([])
    _go(tmp_path / "a", f1, "lessons", False, (lessons, episodes))
    _go(tmp_path / "b", f2, "none", False, (lessons, episodes))
    assert "Lessons from your own past experience" in f1.seen[0][0]["content"]
    assert "Lessons from" not in f2.seen[0][0]["content"]


def test_episodes_mode_injects_at_most_memory_chars(tmp_path):
    lessons, episodes = _stores(tmp_path)
    episodes.add(Episode("ep1", T.statement * 5, "repo", [], {}, [], ["x"], "regressed", {}, "now"))
    f = FakeCortex([])
    _go(tmp_path, f, "episodes", False, (lessons, episodes), memory_chars=200)
    sys_text = f.seen[0][0]["content"]
    assert "Past episodes" in sys_text and len(sys_text) <= len(msg("alpha_code/coder")) + 2 + 200


def test_a_regression_forms_a_provisional_lesson_with_provenance(tmp_path):
    r, lessons, _ = _go(tmp_path, FakeCortex(_naive_script()))
    assert T.trap_test in r.discrepancy and r.lesson_formed
    l = lessons.get(r.lesson_formed)
    assert l.status == "provisional" and l.provenance["episode"] == r.episode.id


def test_no_learning_when_learn_is_false(tmp_path):
    r, lessons, _ = _go(tmp_path, FakeCortex(_naive_script()), learn=False)
    assert r.lesson_formed is None and lessons.all() == []


def test_budget_stops_the_loop(tmp_path):
    f = FakeCortex([reply("", [("list_files", {})], tokens=25_000)])
    _go(tmp_path, f)
    assert len(f.seen) == 1


def test_review_pass_runs_exactly_once(tmp_path):
    f = FakeCortex([reply("done"), reply("done"), reply("done")])
    _go(tmp_path, f)
    assert len(f.seen) == 2


def test_tool_errors_go_back_to_the_model(tmp_path):
    f = FakeCortex([reply("", [("write_file", {"path": "../x", "content": "y"})])])
    _go(tmp_path, f)
    assert any(m["role"] == "tool" and m["content"].startswith("error:") for m in f.seen[1])


def test_a_lesson_that_held_gains_support(tmp_path):
    lessons, episodes = _stores(tmp_path)
    scope = T.statement + "\n" + "\n".join(sorted(T.files))
    l = lessons.add_provisional({"situation": "s", "mistake": "m", "rule": "r", "check": "c"}, scope, {"episode": "e0"})
    r, _, _ = _go(tmp_path, FakeCortex([]), "lessons", False, (lessons, episodes))
    assert r.lessons_applied == [l.id] and lessons.get(l.id).evidence["supporting"] == [r.episode.id]


def _same_error(n):
    return [reply("", [("write_file", {"path": "../x", "content": "y"})]) for _ in range(n)]


def test_a_repeated_failure_is_named_to_the_model(tmp_path):
    f = FakeCortex(_same_error(3))
    _go(tmp_path, f, max_steps=40, budget_tokens=10**6)
    tool_msgs = [m["content"] for m in f.seen[-1] if m["role"] == "tool"]
    assert "failed the same way" in tool_msgs[-1] and "failed the same way" not in tool_msgs[0]


def test_the_same_failure_over_and_over_stops_the_run(tmp_path):
    f = FakeCortex(_same_error(40))
    res, _, _ = _go(tmp_path, f, max_steps=40, budget_tokens=10**6)
    assert len(f.seen) <= 5
    assert res.stuck.startswith("the same action kept failing")


def test_the_job_signals_start_from_the_given_mood_and_report_each_shift(tmp_path):
    from herzian.core.process import Mind, ObjectiveProcess, Organs
    lessons, episodes = _stores(tmp_path)
    ws = write(tmp_path / "repo", T.files)
    (path, content), = naive_solution(T).items()
    f = FakeCortex([reply("", [("write_file", {"path": path, "content": content})]),
                    reply("", [("run_tests", {})]), reply("done"), reply("done")])
    seen = []
    p = ObjectiveProcess(T.statement, ws, f, FakeInternal(), Mind(lessons, episodes), recall="none", learn=False,
                         organs=Organs(), emit=seen.append, mood=(-0.4, 0.7), gate=PermissionGate.open_for(str(ws.root)))
    assert (p.health.valence, p.risk.level) == (-0.4, 0.7)
    p.run()
    felt = [e.body for e in seen if e.kind == "signals"]               # affect was retired for health and risk
    assert felt and set(felt[-1]) == {"health", "risk"}
    assert p.inner() == (felt[-1]["health"], felt[-1]["risk"])
    assert ObjectiveProcess(T.statement, ws, f, FakeInternal(), Mind(lessons, episodes), recall="none", learn=False,
                            organs=Organs.plasticity_only(), mood=(-0.4, 0.7)).health.valence == 0.0

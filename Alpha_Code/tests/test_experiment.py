from dataclasses import replace

import pytest

from Alpha_Code.gym.families import make, solution
from Alpha_Code.instruments.cortex import Cortex
from Alpha_Code.proof.experiment import E3, E4, Arm, Experiment, analyse, family, pending, read_rows, render, run

from .conftest import FakeInternal, emb, reply


class FamScripted(Cortex):
    """Writes the naive solution unless its system message carries lessons; then the
    correct one. It finds the task by seed, from the experiment's arms."""

    def __init__(self, exp, name="fake"):
        super().__init__()
        self.tasks, self.name = {}, name
        for arm in exp.arms:
            for t in range(arm.trials):
                a, b = arm.seed_base + 2 * t, arm.seed_base + 2 * t + 1
                self.tasks[a] = make(family(arm.family_a, t), a, "A")
                self.tasks[b] = make(family(arm.family_b, t), b, "B")

    @property
    def model_id(self):
        return self.name

    def chat(self, messages, tools=None, max_tokens=None, temperature=None):
        if any(m["role"] == "tool" for m in messages) or messages[-1]["role"] == "user" and len(messages) > 2:
            return reply("done")
        t = self.tasks[self.seed]
        sol = solution(t, correct="Lessons from your own past experience" in messages[0]["content"])
        (path, content), = sol.items()
        return reply("", [("write_file", {"path": path, "content": content})])


def _exp(arms, **kw):
    return Experiment("EX", "test", "q?", "claim", "proves", "not", tuple(arms), **kw)


def _run(exp, name, tmp_path, **kw):
    return run(exp, name, FamScripted(exp, name), emb(), evidence=str(tmp_path / "ev.jsonl"),
               internal=FakeInternal(), root=str(tmp_path / "root"), **kw)


def test_family_cycles_through_a_list():
    assert [family("a,b, c", t) for t in range(4)] == ["a", "b", "c", "a"]


def test_within_family_arm_learns_and_the_lesion_removes_it(tmp_path):
    exp = _exp([Arm("cat", "catalog", "catalog", 500, 2), Arm("rol", "roles", "roles", 600, 1)])
    out = _run(exp, "qwen9", tmp_path)
    assert out["left"] == 0 and out["ran"] == 6
    rows = read_rows(str(tmp_path / "ev.jsonl"))
    by = {(r["arm"], r["trial"], r["contestant"]): r for r in rows}
    a = by[("cat", 0, "A")]
    assert a["solved"] is False and a["trap_avoided"] is False and a["lesson_formed"]
    assert by[("cat", 0, "alpha")]["solved"] is True
    assert by[("cat", 0, "rolled_back")]["solved"] is False
    assert {r["family"] for r in rows if r["arm"] == "rol"} == {"roles"}
    res = analyse(exp, rows)
    assert res["cat"]["only_alpha"] == 2 and res["cat"]["p"] == pytest.approx(0.25)


def test_stages_run_only_with_their_cortex_and_b_waits_for_a(tmp_path):
    exp = _exp([Arm("x2y", "theme", "theme", 700, 1, cortex_a="x", cortex_b="y"),
                Arm("y2x", "theme", "theme", 800, 1, cortex_a="y", cortex_b="x")])
    assert _run(exp, "y", tmp_path)["ran"] == 1                    # only y2x's A: x2y's B has no A yet
    assert [(p, a.name) for p, a, _ in pending(exp, read_rows(str(tmp_path / "ev.jsonl")))] == \
        [("A", "x2y"), ("B", "x2y"), ("B", "y2x")]
    out = _run(exp, "x", tmp_path)
    assert out["ran"] == 2 and out["next_cortex"] == ["y"]            # x2y's A and y2x's B
    assert _run(exp, "y", tmp_path)["left"] == 0
    rows = read_rows(str(tmp_path / "ev.jsonl"))
    cx = {(r["arm"], r["phase"]): r["cortex"] for r in rows}
    assert cx == {("x2y", "A"): "x", ("x2y", "B"): "y", ("y2x", "A"): "y", ("y2x", "B"): "x"}


def test_resume_skips_finished_stages(tmp_path):
    exp = _exp([Arm("cat", "catalog", "catalog", 500, 1)])
    _run(exp, "qwen9", tmp_path)
    assert _run(exp, "qwen9", tmp_path)["ran"] == 0
    assert len(read_rows(str(tmp_path / "ev.jsonl"))) == 3


def test_report_says_incomplete_until_every_primary_arm_is_done(tmp_path):
    exp = _exp([Arm("cat", "catalog", "catalog", 500, 1), Arm("pip", "pipeline", "pipeline", 900, 1)])
    _run(exp, "qwen9", tmp_path)
    rows = read_rows(str(tmp_path / "ev.jsonl"))
    partial = [r for r in rows if r["arm"] == "cat"]
    assert "INCOMPLETE" in render(exp, partial, {}, "sha")
    full = render(exp, rows, {}, "sha")
    assert "INCOMPLETE" not in full and "NOT PROVEN" in full            # n=1 per arm cannot be significant


def test_holm_and_secondary_arms_never_promote(tmp_path):
    rows = []
    for arm, n in (("p1", 10), ("s1", 10)):
        for t in range(n):
            rows += [{"arm": arm, "trial": t, "contestant": "alpha", "phase": "B", "solved": True},
                     {"arm": arm, "trial": t, "contestant": "rolled_back", "phase": "B", "solved": False}]
    exp = _exp([Arm("p1", "theme", "theme", 1, 10), Arm("s1", "theme", "theme", 2, 10, role="secondary")])
    res = analyse(exp, rows)
    assert res["p1"]["significant"] and res["s1"]["significant"]
    text = render(exp, rows, {}, "sha")
    assert "PROVEN** for every primary arm (p1)" in text


def test_the_preregistered_experiments_use_fresh_seeds_and_known_cortices():
    used = set(range(7000, 7020))                                        # E1
    for exp in (E3, E4):
        for arm in exp.arms:
            seeds = set(range(arm.seed_base, arm.seed_base + 2 * arm.trials))
            assert not seeds & used
            used |= seeds
            assert {arm.cortex_a, arm.cortex_b} <= {"qwen9", "qwen4"}
    assert {a.cortex_a for a in E4.arms} == {"qwen9", "qwen4"}
    assert all(a.cortex_a != a.cortex_b for a in E4.arms)
    assert sum(a.role == "primary" for a in E3.arms) == 3

"""Lesson outcomes from a verdict (a user or CI saying whether the work was right),
instead of from the run's own test results."""
import os

from Alpha_Code.gym.theme import correct_solution, make_task
from Alpha_Code.organs.memory import EpisodeStore
from Alpha_Code.organs.plasticity import LessonStore
from Alpha_Code.core.process import run_objective

from .conftest import VALID, FakeCortex, FakeInternal, emb, reply, write
import json


def _stores(tmp_path):
    return (LessonStore(str(tmp_path / "lessons.json"), emb()), EpisodeStore(str(tmp_path / "ep.jsonl"), emb()))


def _lesson(ls, t):
    return ls.add_provisional(json.loads(VALID), t.statement, {"source": "test"})


def _clean_run(tmp_path, ls, eps, outcome_from):
    t = make_task(5, "B")
    ws = write(tmp_path / "repo", t.files)
    (path, content), = correct_solution(t).items()
    cx = FakeCortex([reply("", [("write_file", {"path": path, "content": content})])])
    return run_objective(t.statement, ws, cx, FakeInternal(), recall="lessons", learn=False, lessons=ls,
                         episodes=eps, outcome_from=outcome_from)


def test_by_default_a_clean_run_supports_the_lessons_it_used(tmp_path):
    ls, eps = _stores(tmp_path)
    l = _lesson(ls, make_task(5, "B"))
    r = _clean_run(tmp_path, ls, eps, "run")
    assert r.lessons_applied == [l.id]
    assert ls.get(l.id).evidence["supporting"] == [r.episode.id]


def test_with_verdicts_the_run_records_nothing_and_judge_records_the_verdict(tmp_path):
    ls, eps = _stores(tmp_path)
    l = _lesson(ls, make_task(5, "B"))
    r = _clean_run(tmp_path, ls, eps, "verdict")
    assert r.lessons_applied == [l.id] and ls.get(l.id).evidence == {"supporting": [], "contradicting": []}
    ls.judge(r.lessons_applied, r.episode.id, ok=False)
    ls.judge(r.lessons_applied, "ep2", ok=False)
    after = ls.get(l.id)
    assert after.evidence["contradicting"] == [r.episode.id, "ep2"] and after.status == "demoted"
    assert ls.match(make_task(5, "B").statement) == []
    assert [v.status for v in ls.history(l.id)] == ["provisional", "provisional", "demoted"]


def test_unknown_outcome_source_is_refused(tmp_path):
    import pytest
    ls, eps = _stores(tmp_path)
    with pytest.raises(ValueError):
        _clean_run(tmp_path, ls, eps, "vibes")

"""Lessons carry the mechanism that caused the mistake, and a repo's code is read for the
same mechanisms, so a lesson can reach a task that looks nothing like the one it came from."""
import json

import pytest

from Alpha_Code.gym.families import make, solution
from Alpha_Code.organs.memory import EpisodeStore
from Alpha_Code.organs.plasticity import MECHANISMS, LessonStore, classify_mechanism, form_lesson
from Alpha_Code.organs.world import mechanisms
from Alpha_Code.core.process import run_objective

from .conftest import FakeCortex, FakeInternal, emb, reply, write


@pytest.mark.parametrize("family", ["theme", "catalog", "pipeline", "roles"])
def test_every_family_shows_shared_state_and_a_mutating_helper(tmp_path, family):
    ws = write(tmp_path, make(family, 3, "B").files)
    assert {"shared-mutable-state", "mutating-helper"} <= mechanisms(ws)


def test_a_repo_without_them_shows_neither(tmp_path):
    ws = write(tmp_path, {"pkg/__init__.py": "", "pkg/a.py": "X = 3\n\n\ndef f(n):\n    return n + 1\n",
                          "pkg/b.py": "from .a import X\n\n\ndef g():\n    return X\n"})
    assert mechanisms(ws) == set()


def test_class_attribute_mutables_are_hazards(tmp_path):
    from Alpha_Code.organs.world import WorldModel
    t = make("roles", 3, "B")
    ws = write(tmp_path, t.files)
    w = WorldModel().build(ws)
    pkg = t.meta["pkg"]
    assert any("Roles.viewer" in h for h in w.predict(f"{pkg}/policy.py").hazards)


def _lesson_store(tmp_path):
    return LessonStore(str(tmp_path / "lessons.json"), emb())


def test_a_lesson_matches_by_its_mechanism_when_the_text_does_not(tmp_path):
    ls = _lesson_store(tmp_path)
    content = {"situation": "s", "mistake": "m", "rule": "r", "check": "c", "mechanism": "shared-mutable-state"}
    l = ls.add_provisional(content, "zzzz qqqq unrelated words", {"source": "t"})
    task = "Add cheapest_first() to shop/views.py"
    assert ls.match(task) == []
    assert [x.id for x in ls.match(task, cues={"shared-mutable-state"})] == [l.id]
    assert ls.match(task, cues={"interface-change"}) == []


def test_a_demoted_lesson_never_matches_by_mechanism(tmp_path):
    ls = _lesson_store(tmp_path)
    l = ls.add_provisional({"situation": "s", "mistake": "m", "rule": "r", "check": "c",
                            "mechanism": "shared-mutable-state"}, "zzzz", {"source": "t"})
    ls.judge([l.id], "e1", ok=False)
    ls.judge([l.id], "e2", ok=False)
    assert ls.match("anything", cues={"shared-mutable-state"}) == []


class Seen(FakeInternal):
    def complete(self, messages, max_tokens):
        self.prompt = messages[0]["content"]
        return super().complete(messages, max_tokens)


def test_formation_sees_the_failing_test_and_names_a_mechanism():
    text = json.dumps({"situation": "s", "mistake": "the helper sorted the shared list in place",
                       "rule": "copy first", "check": "c", "mechanism": "shared-mutable-state"})
    internal = Seen(text)
    content, _ = form_lesson(internal, "obj", "diff", ["tests/test_regression.py::test_x"],
                             evidence="def test_x():\n    assert listing() == SHELF\n")
    assert "assert listing() == SHELF" in internal.prompt
    assert all(m in internal.prompt for m in MECHANISMS)
    assert content["mechanism"] == "shared-mutable-state"


def test_an_unnamed_or_unknown_mechanism_is_classified_from_the_lesson():
    assert classify_mechanism({"mistake": "the helper modified the shared base palette in place",
                               "rule": "copy before modifying", "mechanism": "weird"}) == "shared-mutable-state"
    assert classify_mechanism({"mistake": "renamed a function other modules call", "rule": "keep the old name"}) \
        == "interface-change"
    assert classify_mechanism({"mistake": "nothing in particular", "rule": "be careful"}) == "other"


def test_a_lesson_from_one_family_reaches_another_through_its_mechanism(tmp_path):
    ls, eps = _lesson_store(tmp_path), EpisodeStore(str(tmp_path / "ep.jsonl"), emb())
    ls.add_provisional({"situation": "adding a palette variant", "mistake": "changed the base in place",
                        "rule": "copy shared module data before a helper modifies it", "check": "base unchanged",
                        "mechanism": "shared-mutable-state"}, make("theme", 4, "A").statement, {"source": "t"})
    t = make("catalog", 5, "B")
    ws = write(tmp_path / "repo", t.files)
    (path, content), = solution(t, correct=True).items()
    cx = FakeCortex([reply("", [("write_file", {"path": path, "content": content})])])
    r = run_objective(t.statement, ws, cx, FakeInternal(), recall="lessons", learn=False, lessons=ls, episodes=eps)
    assert len(r.lessons_applied) == 1
    assert "copy shared module data" in cx.seen[0][0]["content"]

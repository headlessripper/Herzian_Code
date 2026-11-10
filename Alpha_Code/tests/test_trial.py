import os

import pytest

from Core import paths
from Alpha_Code.instruments.cortex import CortexError
from Alpha_Code.proof.trial import play_trial, run

from .conftest import FakeInternal, ScriptedCortex, emb


def test_a_trial_has_one_shared_a_run_and_three_b_runs(tmp_path):
    rows = play_trial(0, ScriptedCortex(), FakeInternal(), str(tmp_path), emb())
    assert [r["contestant"] for r in rows] == ["A", "alpha", "rolled_back", "retrieval"]
    by = {r["contestant"]: r for r in rows}
    assert by["A"]["trap_avoided"] is False and by["A"]["lesson_formed"]
    assert by["alpha"]["trap_avoided"] is True and by["alpha"]["lessons_applied"] == [by["A"]["lesson_formed"]]
    assert by["rolled_back"]["trap_avoided"] is False and by["rolled_back"]["lessons_applied"] == []
    assert by["retrieval"]["lessons_applied"] == []
    assert len({r["seed"] for r in rows[1:]}) == 1


class Dying(ScriptedCortex):
    def chat(self, *a, **k):
        if self.calls >= 2:
            raise CortexError("gone", down=True)
        return super().chat(*a, **k)


def test_cortex_down_writes_no_partial_trial_and_resume_redoes_it(tmp_path):
    ev = str(tmp_path / "ev.jsonl")
    with pytest.raises(CortexError):
        run(ev, 1, 30, Dying(), FakeInternal(), str(tmp_path / "r"), emb())
    assert not os.path.exists(ev) or open(ev).read() == ""
    assert run(ev, 1, 30, ScriptedCortex(), FakeInternal(), str(tmp_path / "r2"), emb())["done"] == [0]


def test_time_budget_stops_starting_trials(tmp_path):
    t = [0.0]

    def clock():
        t[0] += 600.0
        return t[0]
    out = run(str(tmp_path / "ev.jsonl"), 3, 30, ScriptedCortex(), FakeInternal(), str(tmp_path), emb(), clock=clock)
    assert out["done"] == [0] and out["stopped_for_time"] is True


def _listing(d):
    return sorted((os.path.relpath(os.path.join(dp, f), d), os.path.getmtime(os.path.join(dp, f)))
                  for dp, _, fs in os.walk(d) for f in fs) if os.path.isdir(d) else []


def test_live_state_is_never_touched(tmp_path):
    before = _listing(paths.STATE_DIR)
    play_trial(0, ScriptedCortex(), FakeInternal(), str(tmp_path), emb())
    assert _listing(paths.STATE_DIR) == before

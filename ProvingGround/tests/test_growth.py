"""The grow job, driven by fakes (no model, no network, no real Brain)."""
import os
from types import SimpleNamespace

import pytest

from Executive_Drive.Curriculum import CurriculumRecord, QuizItem, Stage
from ProvingGround import growth
from ProvingGround.checks import TurnRecord
from ProvingGround.forks import ForkError


class Brain:
    """Every queued topic yields one fact naming it."""

    def __init__(self):
        self.pending = []
        self.inquiry_queue = SimpleNamespace(add=lambda s, q, origin: self.pending.append((s, origin)))

    def idle_once(self, now=None):
        if not self.pending:
            return {}
        subject, origin = self.pending.pop(0)
        return {"lookup": {"status": "learned", "subject": subject, "origin": origin,
                           "facts": [f"{subject} is well known."]}}


class Adapter:
    def __init__(self, recall_ok=True):
        self.brain, self.recall_ok, self.log = Brain(), recall_ok, []

    def turn(self, text):
        self.log.append(("turn", text))
        return TurnRecord(text, "ok", ["well known."] if self.recall_ok else [], [])

    def sleep(self):
        self.log.append(("sleep",))

    def restart(self):
        self.log.append(("restart",))

    def new_session(self):
        pass

    def close(self):
        self.log.append(("close",))


class Planner:
    def __init__(self, plans):
        self.plans = list(plans)

    def plan(self, known, history):
        return self.plans.pop(0) if self.plans else None


class Quiz:
    def make(self, topic, facts):
        return [QuizItem(f"About {topic}?", "well known", facts[0])] if facts else []


class Store:
    def __init__(self, rates):
        self._rates = rates

    def rates(self, run_id):
        return self._rates[run_id]


def _fork(tmp_path):
    (tmp_path / "forks" / "f1").mkdir(parents=True)
    return str(tmp_path / "forks")


def _grow(tmp_path, adapter, plans, stages=2, gate=False, store=None, runs=None):
    forks = _fork(tmp_path)
    runs = runs if runs is not None else []

    def runner(scen, configs, trials, store_, **kw):
        runs.append(kw["fork"])
        return len(runs)

    events = []
    r = growth.grow("f1", stages, gate=gate, adapter_factory=lambda c, p: adapter,
                    runner=runner, store=store, progress=events.append, forks_dir=forks,
                    planner=Planner(plans), quizmaker=Quiz())
    return r, events, forks


def test_stages_run_in_order_and_are_recorded_in_the_fork(tmp_path, monkeypatch):
    monkeypatch.delenv("ALPHA_STATE_DIR", raising=False)
    a = Adapter()
    r, events, forks = _grow(tmp_path, a, [Stage("One", "g", ["Moon", "Sun"]),
                                           Stage("Two", "g", ["Tides"])])
    assert [s["stage"] for s in r["stages"]] == ["One", "Two"]
    assert r["stages"][0] == {"stage": "One", "topics": ["Moon", "Sun"], "facts": 2,
                              "quiz": 1.0, "retention": None, "status": "passed"}
    assert r["stages"][1]["retention"] == 1.0 and r["verdict"] == "ready"
    rec = CurriculumRecord(os.path.join(forks, "f1", "curriculum.sqlite"))
    assert [s["status"] for s in rec.stages()] == ["passed", "passed"]
    rec.close()
    assert ("sleep",) in a.log and ("restart",) in a.log and a.log[-1] == ("close",)
    assert os.environ.get("ALPHA_STATE_DIR") is None
    assert any(e.get("status") == "passed" for e in events)


def test_stops_after_repeated_failures_and_when_no_plan(tmp_path):
    r, _, _ = _grow(tmp_path, Adapter(recall_ok=False),
                    [Stage(f"S{i}", "g", [f"T{i}"]) for i in range(5)], stages=5)
    assert len(r["stages"]) == growth.MAX_FAILED and r["stopped"] == "failing"
    assert r["verdict"] == "no_growth"
    r2, _, _ = _grow(tmp_path / "b", Adapter(), [], stages=3)
    assert r2["stages"] == [] and r2["stopped"] == "no_plan"


def test_gate_verdicts(tmp_path):
    key = ("fact_survives_sleep", "recalled_contains:Enugu", "full")
    runs = []
    store = Store({1: {key: {"rate": 1.0}}, 2: {key: {"rate": 0.0}}})
    r, _, _ = _grow(tmp_path, Adapter(), [Stage("One", "g", ["Moon"])], stages=1, gate=True,
                    store=store, runs=runs)
    assert runs == ["f1", "f1"] and r["verdict"] == "regressed"
    assert r["gate"]["fell"] == ["fact_survives_sleep / recalled_contains:Enugu"]
    store2 = Store({1: {key: {"rate": 1.0}}, 2: {key: {"rate": 1.0}}})
    r2, _, _ = _grow(tmp_path / "b", Adapter(), [Stage("One", "g", ["Moon"])], stages=1,
                     gate=True, store=store2)
    assert r2["verdict"] == "ready" and r2["gate"]["fell"] == []


def test_unknown_fork(tmp_path):
    with pytest.raises(ForkError):
        growth.grow("nope", forks_dir=str(tmp_path))

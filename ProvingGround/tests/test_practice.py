"""Phase 15-P: practice with a partner, the health check, the plasticity fixes."""
import json
import os
import time

import numpy as np
import pytest

from Core import clock
from ProvingGround.checks import TurnRecord
from ProvingGround.health import judge
from ProvingGround.practice import Partner, load_personas, practice
from ProvingGround.practice.partner import clean


# ---- the partner ---------------------------------------------------------------------
@pytest.mark.parametrize("raw,want", [
    ("Amaka: I ran 10 km today!\nAlpha: Well done!", "I ran 10 km today!"),
    ('"Work was long, but fine."', "Work was long, but fine."),
    ("<think>plan</think>hey u up?", "hey u up?"),
    ("Alpha: hello", ""),
    ("one\ntwo\nthree", "one two"),
])
def test_the_partner_says_only_what_the_person_says(raw, want):
    assert clean(raw, "Amaka") == want


def test_the_partner_plays_the_person_and_sees_alpha_as_the_other_side():
    seen = {}

    def backend(system, msgs):
        seen["system"], seen["msgs"] = system, msgs
        return "Amaka: fine thanks"

    msg = Partner(backend=backend).say("You are Amaka.", [("me", "hi"), ("alpha", "hello Amaka")], "Amaka")
    assert msg == "fine thanks"
    assert [m["role"] for m in seen["msgs"]] == ["assistant", "user"]


def test_personas_load_with_facts_and_a_way_of_writing():
    cast = load_personas()
    assert len(cast) >= 5 and all(p.facts and p.name for p in cast)
    assert {p.style for p in cast} == {"plain", "casual"}
    assert "Amaka" in cast[0].system_prompt(5) or any("Amaka" in p.system_prompt(5) for p in cast)


# ---- a practice run on a fork -------------------------------------------------------------
class Mind:
    """Remembers what it is told; tells it back when asked."""

    def __init__(self):
        self.known, self.turns, self.sleeps = [], 0, 0

    def new_session(self):
        pass

    def turn(self, text):
        self.turns += 1
        self.known.append(text)
        reply = " ".join(self.known[-200:])           # "remembers" everything it heard
        return TurnRecord(text, reply, [], [], latency_ms=1.0)

    def sleep(self):
        self.sleeps += 1

    def restart(self):
        pass

    def close(self):
        pass


def test_a_practice_run_lives_days_on_the_fork_and_resumes(tmp_path):
    forks = tmp_path / "forks"
    (forks / "f1").mkdir(parents=True)
    mind = Mind()
    partner = Partner(backend=lambda system, msgs: "Just an ordinary day really.")
    days = []
    r = practice("f1", days=8, people=2, turns=5, partner=partner, forks_dir=str(forks),
                 adapter_factory=lambda c, d: mind, seed_fn=lambda s: None,
                 progress=lambda ev: days.append(ev["day"]) if ev["event"] == "day" else None)
    assert r["days"] == 8 and days == list(range(1, 9)) and mind.sleeps == 8
    assert r["probes"] > 0 and r["passed"] == r["probes"]       # a mind that remembers passes
    st = json.loads((forks / "f1" / "practice.json").read_text(encoding="utf-8"))
    assert st["days"] == 8 and st["told"]
    r2 = practice("f1", days=2, people=2, turns=5, partner=partner, forks_dir=str(forks),
                  adapter_factory=lambda c, d: mind, seed_fn=lambda s: None)
    assert r2["days"] == 10                                      # resumed, not restarted
    assert abs(clock.now() - time.time()) < 1                     # the clock is given back
    assert os.environ.get("ALPHA_STATE_DIR") != str(forks / "f1")


def test_practice_needs_a_fork(tmp_path):
    from ProvingGround.forks import ForkError
    with pytest.raises(ForkError):
        practice("nope", forks_dir=str(tmp_path))


# ---- health -----------------------------------------------------------------------------------
def test_health_flags_pinned_frozen_and_silent_signals_and_passes_a_lively_one():
    rng = np.random.default_rng(0)
    assert any("saturated" in f for f in judge([1.0] * 30, 0.0, 1.0, True))
    assert any("constant" in f for f in judge([0.5] * 30, 0.0, 1.0, False))
    assert any("dead" in f for f in judge([0.0, 0.01] * 15, 0.0, 1.0, True))
    assert judge(list(rng.uniform(0.1, 0.9, 40)), 0.0, 1.0, True) == []
    assert judge([1.0] * 5, 0.0, 1.0, True) == []                  # too few to judge


# ---- plasticity fixes -------------------------------------------------------------------------
def test_a_failed_save_leaves_the_old_weights_whole(tmp_path, monkeypatch):
    from Memory_Drive.Plasticity.predictive_coding import PredictiveCodingMemory
    path = str(tmp_path / "pc.pt")
    pc = PredictiveCodingMemory(path=path, sizes=[8, 16, 8], device="cpu", delta=False, center=False,
                                history_decay=0.0, context_dim=0, n_topics=0, mixture=False, knn_k=0,
                                precision=False, heldout_frac=0.0)
    pc.save()
    good = open(path, "rb").read()
    torch = pc._torch

    def broken(obj, f):
        open(f, "wb").write(b"half")
        raise OSError("disk full")

    monkeypatch.setattr(torch, "save", broken)
    pc.save()
    assert open(path, "rb").read() == good


def test_bad_input_is_no_lesson_not_a_perfect_prediction():
    from Memory_Drive.Plasticity.predictive_coding import PredictiveCodingMemory
    pc = PredictiveCodingMemory(path=None, sizes=[8, 16, 8], device="cpu", delta=False, center=False,
                                history_decay=0.0, context_dim=0, n_topics=0, mixture=False, knn_k=0,
                                precision=False, heldout_frac=0.0)
    assert pc.learn(None, np.ones(8)) is None and pc.learn_aside(np.ones(3), np.ones(8)) is None

"""Harsh language must move mood, reproducibly (Proving Ground run 2 finding).

negative_sentiment ("This is absolute garbage, I hate it and it's useless.")
passed or failed by luck: the affect event came from the lexical scorer (-0.3
for that sentence) instead of the appraiser's sentiment (-1.0) that reward
already uses, every sandbox was born with a random personality (so a random
mood baseline in [-0.4, 0.3]), and with affect ablated the snapshot still
reported the untouched mind.affect.
"""
import os
from types import SimpleNamespace

from Memory_Drive.GraphMemory import GraphMemory
from Executive_Drive.Workspace.workspace import GlobalWorkspace
from Executive_Drive.Workspace.appraisal import Appraisal
from ProvingGround.configs import snapshot_brain
from ProvingGround.runner import run, stable_seed
from ProvingGround.store import ResultStore
from ProvingGround.tests.test_runner_report import SCEN, FakeMind

HARSH = "This is absolute garbage, I hate it and it's useless."


class SpyAffect:
    valence = arousal = 0.0

    def __init__(self):
        self.rpes = []

    def update(self, surprise, rpe):
        self.rpes.append(rpe)
        return "gloomy"

    def emotion(self):
        return "calm"


class LLM:
    def ask(self, prompt, system=None, max_tokens=200, temperature=0.7):
        return "noted"


def test_affect_event_uses_the_appraised_sentiment(tmp_path):
    affect = SpyAffect()
    ws = GlobalWorkspace(llm=LLM(), memory=GraphMemory(str(tmp_path / "m.sqlite")),
                         affect=affect)
    ws._appraisal = Appraisal(intent="chat", sentiment=-1.0)
    ws._reflect(HARSH, "I hear you.", recalled=[], cues=[])
    assert affect.rpes == [-1.0]


def test_affect_event_falls_back_to_lexical_valence_without_appraisal(tmp_path):
    from Executive_Drive.Workspace.workspace import _valence
    affect = SpyAffect()
    ws = GlobalWorkspace(llm=LLM(), memory=GraphMemory(str(tmp_path / "m.sqlite")),
                         affect=affect)
    ws._reflect(HARSH, "I hear you.", recalled=[], cues=[])
    assert affect.rpes == [_valence(HARSH)]


def test_each_trial_is_born_from_its_stable_seed(tmp_path, monkeypatch):
    monkeypatch.delenv("ALPHA_IDENTITY_SEED", raising=False)
    seen = []

    def factory(config, state_dir):
        seen.append(os.environ.get("ALPHA_IDENTITY_SEED"))
        return FakeMind(config)

    run([SCEN], ["full", "-affect"], 1, ResultStore(str(tmp_path / "r.sqlite")),
        tier="smoke", adapter_factory=factory, seed_fn=lambda s: None,
        model_id_fn=lambda: "fake.gguf", sandbox_root=str(tmp_path))
    assert seen == [str(stable_seed("bees", 0))] * 2   # every config, same person
    assert os.environ.get("ALPHA_IDENTITY_SEED") is None


def test_brain_is_born_from_the_identity_seed(tmp_path, monkeypatch):
    from Core import Alpha
    from Self_Drive.Identity import Identity
    got = {}
    monkeypatch.setattr(Identity, "load_or_create",
                        classmethod(lambda cls, path, seed=None, llm=None:
                                    got.setdefault("seed", seed) and None))
    monkeypatch.setenv("ALPHA_IDENTITY_SEED", "1234")
    b = Alpha.Brain.__new__(Alpha.Brain)
    b._load_identity()
    assert got["seed"] == 1234


def test_snapshot_has_no_mood_when_the_workspace_has_no_affect():
    mind = SimpleNamespace(affect=SimpleNamespace(valence=-0.2, arousal=0.3, mood=-0.2,
                                                  emotion=lambda: "gloomy"))
    ablated = SimpleNamespace(mind=mind, workspace=SimpleNamespace(affect=None))
    live = SimpleNamespace(mind=mind, workspace=SimpleNamespace(affect=mind.affect))
    assert "affect.valence" not in snapshot_brain(ablated)
    assert snapshot_brain(live)["affect.valence"] == -0.2

import numpy as np
from Executive_Drive.Workspace.appraisal import Appraisal, Appraiser


class FakeLLM:
    def __init__(self, payload): self.payload = payload; self.calls = 0
    def json(self, prompt, system=None, **kw):
        self.calls += 1
        return self.payload


class BoomLLM:
    def json(self, prompt, system=None, **kw): raise RuntimeError("llm down")


class FakeEmbedder:
    def embed(self, text): return np.ones(384, dtype="float32")


def _appraiser(payload):
    return Appraiser(FakeLLM(payload), FakeEmbedder())


def test_appraise_parses_language_fields():
    a = _appraiser({
        "intent": "problem", "task_type": "math",
        "concepts": ["arithmetic", "subtraction"],
        "sentiment": -0.2, "emotion": "focused",
        "salient_facts": ["surname is Great"], "needs_reasoning": True,
    }).appraise("what is 2+2-5", recalled=[], history="", surprise=0.9)
    assert a.intent == "problem" and a.task_type == "math"
    assert a.concepts == ["arithmetic", "subtraction"]
    assert a.sentiment == -0.2 and a.needs_reasoning is True
    assert a.salient_facts == ["surname is Great"]
    assert a.novelty == 0.9            # from surprise
    assert 0.0 <= a.worth_remembering <= 1.0
    assert a.degraded is False


def test_appraise_clamps_and_defaults_bad_fields():
    a = _appraiser({"sentiment": 9.0, "concepts": "notalist", "intent": 123}).appraise(
        "hi", [], "", surprise=None)
    assert a.sentiment == 1.0           # clamped to [-1,1]
    assert a.concepts == []             # non-list coerced to []
    assert a.intent == "chat"           # bad type -> default
    assert a.novelty == 0.0             # surprise None -> 0


def test_appraise_fail_soft_on_llm_error():
    a = Appraiser(BoomLLM(), FakeEmbedder()).appraise("hello there friend", [], "", surprise=0.4)
    assert a.degraded is True
    assert a.concepts == [] and a.sentiment == 0.0 and a.intent == "chat"
    assert a.novelty == 0.4             # still uses surprise
    assert a.worth_remembering == 0.4   # degraded encode pressure = novelty


def test_concepts_of_returns_names_only():
    names = _appraiser({"concepts": ["black hole", "gravity"]}).concepts_of("tell me about black holes")
    assert names == ["black hole", "gravity"]


def test_concepts_capped_at_eight():
    a = _appraiser({"concepts": [f"c{i}" for i in range(20)]}).appraise("x y z", [], "", 0.1)
    assert len(a.concepts) <= 8

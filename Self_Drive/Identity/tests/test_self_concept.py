from Self_Drive.Identity.self_concept import unfold


class _Ident:
    name = "Eliolruel"
    def describe(self, temperament=True):
        return "Eliolruel - grounded and practical\n  traits: agreeableness high\n  leads with: benevolence"


class FakeJSONLLM:
    def __init__(self, data):
        self.data = data
        self.calls = []
    def json(self, prompt, system=None, **kw):
        self.calls.append((prompt, system))
        return self.data


class BoomLLM:
    def json(self, *a, **k):
        raise RuntimeError("model down")


def test_unfold_returns_self_fields():
    llm = FakeJSONLLM({
        "persona": "I am Eliolruel, warm and grounded.",
        "manner": "gentle and plain-spoken",
        "self_narrative": "I care most about the people close to me.",
    })
    out = unfold(_Ident(), llm)
    assert out["persona"].startswith("I am Eliolruel")
    assert out["manner"] == "gentle and plain-spoken"
    assert "close to me" in out["self_narrative"]
    # the genome description was fed to the model
    assert "Eliolruel" in llm.calls[0][0]


def test_unfold_fails_soft_to_empty():
    assert unfold(_Ident(), BoomLLM()) == {}


def test_unfold_tolerates_partial_json():
    out = unfold(_Ident(), FakeJSONLLM({"persona": "just this"}))
    assert out["persona"] == "just this"
    assert out["manner"] == ""
    assert out["self_narrative"] == ""

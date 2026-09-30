from Core import Alpha


def test_name_category_returns_short_noun(monkeypatch):
    class FakeLLM:
        def ask(self, prompt, system=None, **kw):
            return "Mathematics."
    label = Alpha._name_category(["addition", "subtraction"], FakeLLM())
    assert label == "mathematics"        # lowercased, trimmed, single token-ish


def test_name_category_failsoft_on_error():
    class BoomLLM:
        def ask(self, *a, **k):
            raise RuntimeError("no model")
    assert Alpha._name_category(["a", "b"], BoomLLM()) == ""

from Executive_Drive.Imagination.imagination import Simulator, Prediction


class FakeWM:
    class _P:
        next_state = "assisted"
        confidence = 0.8
    def predict(self, state, action):
        return self._P()


class FakeLLM:
    def __init__(self, reply):
        self.reply = reply
    def ask(self, prompt, system=None, **kw):
        return self.reply


class BoomLLM:
    def ask(self, *a, **k):
        raise RuntimeError("down")


def test_foresee_uses_world_model():
    p = Simulator().foresee("greet", "respond", world_model=FakeWM())
    assert p.outcome == "assisted" and p.confidence == 0.8 and p.source == "world_model"


def test_foresee_neutral_without_world_model():
    p = Simulator().foresee("greet", "respond", world_model=None)
    assert isinstance(p, Prediction) and p.source == "default"


def test_consequence_check_returns_note():
    note = Simulator().consequence_check("you're wrong", "No I'm not, you're stupid.",
                                         FakeLLM("This may upset the user."))
    assert note and "upset" in note


def test_consequence_check_fails_soft():
    assert Simulator().consequence_check("hi", "hello", BoomLLM()) is None

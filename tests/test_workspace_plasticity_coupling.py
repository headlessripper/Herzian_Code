"""The learned surprise must gate salience/encoding through _reflect, and the
whole coupling must stay inert when no predictor is wired."""
from Executive_Drive.Workspace.workspace import GlobalWorkspace


class _StubPredictor:
    """A PredictiveMemory stub returning a fixed surprise."""
    def __init__(self, surprise):
        self._s = surprise
        self.saved = 0
    def predict(self, cue):
        return cue
    def learn(self, cue, target):
        return self._s
    def save(self):
        self.saved += 1


class _RecordingSalience:
    def __init__(self):
        self.calls = []
    def assess(self, user_text, recalled, feeling=None, surprise=None):
        self.calls.append(surprise)
        from Memory_Drive.Working.salience import SalienceGate
        return SalienceGate().assess(user_text, recalled, feeling, surprise=surprise)


def _ws(predictor=None, salience=None):
    # Construct with only the pieces _reflect's plastic path needs; everything
    # else stays None so the other _reflect blocks no-op.
    ws = GlobalWorkspace.__new__(GlobalWorkspace)
    ws.salience = salience or _RecordingSalience()
    ws.predictor = predictor
    ws._last_cue = None
    ws.affect = None
    ws.drives = None
    ws.user_model = None
    ws.self_model = None
    ws.reasoning_policy = None
    ws._reasoning_choice = None
    ws.episodic = None
    ws.memory = None
    ws.narrate = lambda *a, **k: None
    # _embed_turn returns a deterministic non-None vector so learn() is reached
    import numpy as np
    ws._embed_turn = lambda text: np.ones(4, dtype=np.float32)
    return ws


def test_learned_surprise_reaches_salience_from_second_turn():
    sal = _RecordingSalience()
    ws = _ws(predictor=_StubPredictor(0.9), salience=sal)
    ws._reflect("first turn here", "reply", recalled=[], cues=[])   # sets _last_cue
    ws._reflect("second turn here", "reply", recalled=[], cues=[])  # learns -> surprise
    assert sal.calls[0] is None      # turn 1: no prior cue, heuristic path
    assert sal.calls[1] == 0.9       # turn 2: learned surprise flows in


def test_no_predictor_passes_none_surprise():
    sal = _RecordingSalience()
    ws = _ws(predictor=None, salience=sal)
    ws._reflect("a turn of words", "reply", recalled=[], cues=[])
    assert sal.calls == [None]       # inert: heuristic path preserved

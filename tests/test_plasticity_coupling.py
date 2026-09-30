import numpy as np
from Executive_Drive.Workspace.workspace import GlobalWorkspace
from Memory_Drive.Plasticity.plasticity import FastWeightMemory


class _Emb:
    def __init__(self, dim=16):
        self._dim = dim
    def embed(self, text):
        rng = np.random.default_rng(abs(hash(text)) % (2**32))
        v = rng.standard_normal(self._dim).astype(np.float32)
        return v / (np.linalg.norm(v) + 1e-8)


class _Memory:
    """Minimal stand-in for the GraphMemory the workspace holds."""
    def __init__(self):
        self.embedder = _Emb()
    def checkpoint(self):
        pass


class _Affect:
    def __init__(self):
        self.surprises = []
        self.valence = 0.0
        self.arousal = 0.0
    def update(self, surprise=0.0, rpe=0.0):
        self.surprises.append(surprise)
        return "neutral"
    def emotion(self):
        return "neutral"


class _Salience:
    def assess(self, *a, **k):
        class _R:
            worth_encoding = False
            reason = ""
        return _R()


def _ws(predictor=None, affect=None):
    return GlobalWorkspace(
        llm=None, memory=_Memory(), affect=affect, salience=_Salience(),
        predictor=predictor,
    )


def test_no_predictor_uses_heuristic():
    af = _Affect()
    ws = _ws(predictor=None, affect=af)
    ws._reflect("hello", "hi there", recalled=[], cues=["hello"])
    assert af.surprises == [1.0]            # not recalled -> heuristic 1.0


def test_predictor_feeds_learned_surprise():
    af = _Affect()
    ws = _ws(predictor=FastWeightMemory(eta=0.5), affect=af)
    # first turn: no previous cue -> still heuristic
    ws._reflect("alpha beta", "ok", recalled=["x"], cues=["alpha"])
    assert af.surprises[-1] == 0.3
    # second turn: a previous cue now exists -> learned surprise (untrained = 1.0)
    ws._reflect("gamma delta", "ok", recalled=["x"], cues=["gamma"])
    assert af.surprises[-1] == 1.0          # learned, not the 0.3 heuristic
    # repeat the same transition several times -> learned surprise falls below 1.0
    for _ in range(5):
        ws._last_cue = ws._embed_turn("gamma delta")
        ws._reflect("gamma delta", "ok", recalled=["x"], cues=["gamma"])
    assert af.surprises[-1] < 0.5


def test_embed_failure_falls_back_to_heuristic():
    af = _Affect()
    ws = _ws(predictor=FastWeightMemory(), affect=af)
    ws.memory.embedder = None               # break embedding
    ws._reflect("hello", "hi", recalled=[], cues=["hello"])
    assert af.surprises[-1] == 1.0          # fell back to heuristic, no raise

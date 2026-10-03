"""Phase 13: the predictor's guess and the learned retriever are memory queries."""
from types import SimpleNamespace

import numpy as np

from Executive_Drive.Workspace.workspace import GlobalWorkspace


def _unit(i, n=8):
    v = np.zeros(n, dtype=np.float32)
    v[i] = 1.0
    return v


class Memory:
    """Three memories on three axes; the turn embeds on axis 0."""
    texts = {"cats purr": _unit(0), "the sea is salty": _unit(1), "bees make honey": _unit(2)}

    def __init__(self):
        self.embedder = SimpleNamespace(embed=lambda t: self.texts.get(t, _unit(0)))

    def recall_by_vector(self, vec, k=3, min_sim=0.0):
        v = np.asarray(vec, dtype=np.float32)
        hits = sorted(((float(np.dot(e, v) / (np.linalg.norm(v) or 1)), t) for t, e in self.texts.items()),
                      reverse=True)
        return [(i, t, s) for i, (s, t) in enumerate(hits[:k]) if s >= min_sim]


class Predictor:
    cue_dim, context_dim = 8, 0

    def __init__(self, skill, n=50):
        self.skill, self.n = skill, n

    def heldout_skill(self):
        return None if self.skill is None else {"skill_copy": self.skill, "n": self.n}

    def predict(self, cue, context=None):
        return _unit(1)                       # "this is going to the sea"


class Head:
    def __init__(self, ready=True):
        self.ready, self.lessons = ready, []

    def predict(self, turn):
        return _unit(2)

    def learn(self, turn, mem):
        self.lessons.append((turn, mem))


def _ws(skill=0.2, anticipate=True, retriever=None):
    ws = GlobalWorkspace.__new__(GlobalWorkspace)
    ws.memory, ws.predictor = Memory(), Predictor(skill)
    ws.anticipate, ws.retriever, ws._last_ctx = anticipate, retriever, None
    ws.narrate = lambda kind, text: None
    return ws


def test_anticipation_fetches_where_the_conversation_is_heading():
    assert _ws()._predictive_recall("hello", []) == ["the sea is salty"]


def test_anticipation_never_duplicates_what_was_recalled():
    assert _ws()._predictive_recall("hello", ["the sea is salty"]) == []


def test_anticipation_waits_until_the_predictor_has_earned_it():
    assert _ws(skill=-0.5)._predictive_recall("hello", []) == []
    few = _ws()
    few.predictor.n = 3                               # skill on 3 samples is not evidence
    assert few._predictive_recall("hello", []) == []
    assert _ws(skill=None)._predictive_recall("hello", []) == []


def test_ablated_anticipation_adds_nothing():
    assert _ws(anticipate=False)._predictive_recall("hello", []) == []


def test_a_ready_retriever_adds_its_memory_and_an_unready_one_does_not():
    assert _ws(anticipate=False, retriever=Head())._predictive_recall("hello", []) == ["bees make honey"]
    assert _ws(anticipate=False, retriever=Head(ready=False))._predictive_recall("hello", []) == []


def test_a_useful_turn_teaches_the_retriever_the_closest_recalled_memory():
    head = Head()
    ws = _ws(anticipate=False, retriever=head)
    ws._predictive_recall("hello", [])
    ws._teach_retriever(["the sea is salty", "cats purr"])
    assert len(head.lessons) == 1 and np.allclose(head.lessons[0][1], _unit(0))

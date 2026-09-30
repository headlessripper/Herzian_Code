"""Verifies the Phase 5 pieces compose the way Brain wires them, without booting the
GUI/audio: a wanderer dreams over a graph and integrates it, and a regulator dampens an
extreme feeling on a real AffectiveState."""

import random
from Memory_Drive.GraphMemory import GraphMemory
from Executive_Drive.Imagination.wandering import Wanderer
from Emotion_Drive.Regulation.regulation import EmotionRegulator
from Emotion_Drive.Affect.affect import AffectiveState


class FakeLLM:
    def ask(self, prompt, system=None, **kw):
        return "I wonder if these two things rhyme somehow."


def test_dream_integrates_into_graph(tmp_path):
    mem = GraphMemory(str(tmp_path / "m.sqlite"))
    mem.remember("the tide comes in", mentions=["tide"])
    mem.remember("a song i heard", mentions=["song"])
    w = Wanderer(mem, rng=random.Random(1))
    dream = w.wander(FakeLLM())
    assert dream is not None
    w.integrate(dream)
    assert mem.edge_strength(dream.a, dream.b, "wondered") > 0.0


def test_regulator_calms_extreme_but_not_ordinary():
    reg = EmotionRegulator()
    hot = AffectiveState(valence=-0.9, arousal=0.95)
    assert reg.regulate(hot) is not None
    assert hot.valence > -0.9 and hot.arousal < 0.95
    calm = AffectiveState(valence=0.1, arousal=0.3)
    assert reg.regulate(calm) is None

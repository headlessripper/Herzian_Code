from Emotion_Drive.Regulation.regulation import EmotionRegulator


class FakeAffect:
    def __init__(self, valence=0.0, arousal=0.1, mood=0.0, arousal_baseline=0.1):
        self.valence = valence; self.arousal = arousal
        self.mood = mood; self.arousal_baseline = arousal_baseline


def test_extreme_negative_is_reappraised_upward():
    a = FakeAffect(valence=-0.9, mood=0.0)
    strat = EmotionRegulator().regulate(a)
    assert strat is not None and "reapprais" in strat
    assert a.valence > -0.9  # pulled toward baseline/mood


def test_high_arousal_is_soothed_down():
    a = FakeAffect(arousal=0.95, arousal_baseline=0.1)
    strat = EmotionRegulator().regulate(a)
    assert strat is not None and "sooth" in strat
    assert a.arousal < 0.95


def test_ordinary_feeling_is_left_alone():
    a = FakeAffect(valence=0.2, arousal=0.4)
    v, ar = a.valence, a.arousal
    assert EmotionRegulator().regulate(a) is None
    assert a.valence == v and a.arousal == ar  # untouched


def test_none_affect_is_safe():
    assert EmotionRegulator().regulate(None) is None

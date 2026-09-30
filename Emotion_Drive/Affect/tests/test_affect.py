"""Tests for Affect emotions that shift with prediction error."""

from Emotion_Drive.Affect import (
    AffectiveState,
    arousal_baseline_from_traits,
    mood_baseline_from_traits,
)
from Self_Drive.Identity.traits import BigFive


def test_positive_rpe_lifts_valence_negative_drops():
    a = AffectiveState()
    a.update(surprise=0.2, rpe=0.8)
    assert a.valence > 0
    good = a.valence
    b = AffectiveState()
    b.update(surprise=0.2, rpe=-0.8)
    assert b.valence < 0
    assert good > b.valence


def test_surprise_raises_arousal():
    calm = AffectiveState()
    calm.update(surprise=0.0, rpe=0.0)
    jolt = AffectiveState()
    jolt.update(surprise=1.0, rpe=0.0)
    assert jolt.arousal > calm.arousal


def test_emotion_labels_match_quadrants():
    a = AffectiveState()
    # good + surprising -> excited
    a.update(surprise=1.0, rpe=1.0)
    assert a.emotion() == "excited"
    # bad + surprising -> distressed
    b = AffectiveState()
    b.update(surprise=1.0, rpe=-1.0)
    assert b.emotion() == "distressed"


def test_feelings_relax_toward_baseline():
    a = AffectiveState()
    a.update(surprise=1.0, rpe=1.0)   # spike positive/high arousal
    peak_v, peak_a = a.valence, a.arousal
    for _ in range(30):               # then nothing happens
        a.update(surprise=0.0, rpe=0.0)
    # Arousal returns toward its low baseline; valence relaxes toward mood.
    assert a.arousal < peak_a
    assert a.arousal <= 0.2
    assert abs(a.valence - a.mood) < abs(peak_v - a.mood)


def test_sustained_good_experience_drifts_mood_up():
    a = AffectiveState()
    start_mood = a.mood
    for _ in range(50):
        a.update(surprise=0.3, rpe=0.6)
    assert a.mood > start_mood


def test_personality_sets_reactivity_and_baseline():
    # An extravert vs a neurotic profile.
    extravert = BigFive(openness=50, conscientiousness=50, extraversion=90, agreeableness=60, neuroticism=15)
    neurotic = BigFive(openness=50, conscientiousness=50, extraversion=30, agreeableness=50, neuroticism=90)
    assert mood_baseline_from_traits(extravert) > mood_baseline_from_traits(neurotic)
    assert arousal_baseline_from_traits(neurotic) > arousal_baseline_from_traits(extravert)


def test_neurotic_reacts_harder_to_bad_news():
    steady = AffectiveState().configure(reward_sensitivity=0.7, threat_sensitivity=0.5,
                                        mood_baseline=0.1, arousal_baseline=0.1)
    fragile = AffectiveState().configure(reward_sensitivity=0.7, threat_sensitivity=1.1,
                                         mood_baseline=-0.1, arousal_baseline=0.2)
    steady.update(surprise=0.5, rpe=-0.7)
    fragile.update(surprise=0.5, rpe=-0.7)
    assert fragile.valence < steady.valence  # feels the loss more


def test_configure_from_identity_end_to_end():
    from Self_Drive.Identity import Identity
    idn = Identity.generate(seed=7809431429342032228)  # high-N individual
    a = AffectiveState().configure(
        reward_sensitivity=idn.temperament.reward_sensitivity,
        threat_sensitivity=idn.temperament.threat_sensitivity,
        mood_baseline=mood_baseline_from_traits(idn.traits),
        arousal_baseline=arousal_baseline_from_traits(idn.traits),
    )
    assert -1.0 <= a.mood <= 0.3
    assert a.describe()  # doesn't crash


if __name__ == "__main__":
    import pytest
    raise SystemExit(pytest.main([__file__, "-q"]))

import time

from Emotion_Drive.Arousal.volatility import HIGH, VolatilityMonitor
from Self_Drive.SelfModel.user_model import UserModel


def test_steady_surprise_stays_calm_and_a_jump_raises_volatility():
    v = VolatilityMonitor()
    for s in [0.30, 0.35, 0.28, 0.33, 0.31, 0.36, 0.29, 0.32, 0.34, 0.30]:
        v.update(s)
    assert v.level < 0.1 and not v.high
    for s in [0.95, 0.97, 0.93]:
        v.update(s)
    assert v.high and v.risen_at is not None
    for _ in range(15):
        v.update(0.32)
    assert v.level < HIGH


def test_ordinary_variation_never_trips_it():
    import random
    rng, v = random.Random(0), VolatilityMonitor()
    for _ in range(200):
        v.update(0.4 + rng.uniform(-0.15, 0.15))
    assert not v.high


def test_it_survives_a_restart(tmp_path):
    p = str(tmp_path / "vol.json")
    v = VolatilityMonitor(p)
    for s in [0.3] * 8 + [0.95] * 3:
        v.update(s)
    v.save()
    w = VolatilityMonitor.load(p)
    assert abs(w.level - v.level) < 1e-9 and w.risen_at == v.risen_at


def test_the_model_of_you_is_held_loosely_when_things_changed():
    um = UserModel()
    t0 = time.time() - 100
    um._add("name", "Chidi", now=t0)
    um._add("name", "Chidi", now=t0 + 1)                     # confirmed
    um._add("fact", "teaches maths", now=t0 + 2)
    assert "Chidi" in um.summary()
    loose = um.summary(uncertain=True, changed_at=t0 + 50)
    assert "Chidi" not in loose and "teaches maths" in loose
    assert loose.splitlines()[0] != um.summary().splitlines()[0]  # a different, cautious header
    um._add("name", "Chidi", now=t0 + 60)                    # heard again since the change
    assert "Chidi" in um.summary(uncertain=True, changed_at=t0 + 50)

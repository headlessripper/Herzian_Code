"""Volatility-adaptive learning rate (Yu & Dayan 2005; Behrens et al. 2007):
learning speeds up only for prediction errors larger than the situation's usual
ones (unexpected uncertainty: the world changed), not for the noise it always
has (expected uncertainty: risk). Plain Pearce-Hall, driven by raw |RPE|,
chased the Iowa gambling task's rare big losses and did worse than a fixed rate."""
import random

from Executive_Drive.WorldModel.value import ValueSystem


def test_rate_starts_at_the_base_and_fixed_mode_never_moves():
    v = ValueSystem(alpha=0.2, gamma=0.0, adaptive=True)
    assert v.rate("s") == 0.2
    f = ValueSystem(alpha=0.2, gamma=0.0, adaptive=False)
    for _ in range(5):
        f.update("s", "a", -1.0, "s")
    assert f.rate("s") == 0.2


def test_steady_noise_keeps_the_rate_near_base_but_a_change_raises_it():
    v, rng = ValueSystem(alpha=0.2, gamma=0.0, adaptive=True), random.Random(0)
    for _ in range(200):                              # risky but unchanging: 80/20
        v.update("s", "a", 1.0 if rng.random() < 0.8 else -1.0, "s")
    steady = v.rate("s")
    assert steady < 0.3                               # noise is not mistaken for change
    for _ in range(4):
        v.update("s", "a", -1.0, "s")                 # the world flips
    assert v.rate("s") > steady + 0.1


def test_adaptive_relearns_a_reversal_faster():
    def trials_to_flip(adaptive):
        v = ValueSystem(alpha=0.15, gamma=0.0, adaptive=adaptive)
        for _ in range(40):
            v.update("s", "A", 1.0, "s")
            v.update("s", "B", -1.0, "s")
        for t in range(1, 60):
            v.update("s", "A", -1.0, "s")
            v.update("s", "B", 1.0, "s")
            if v.best_action("s", ["A", "B"])[0] == "B":
                return t
        return 60
    assert trials_to_flip(True) < trials_to_flip(False)


def test_the_rate_stays_in_bounds_and_never_below_base():
    from Executive_Drive.WorldModel.value import ALPHA_BOUNDS
    v = ValueSystem(alpha=0.3, gamma=0.0, adaptive=True)
    for r in [-50.0, 40.0] * 10 + [1.0] * 30:
        v.update("s", "a", r, "s")
        assert 0.3 <= v.rate("s") <= ALPHA_BOUNDS[1]

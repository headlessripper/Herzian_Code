"""Surprise-adaptive learning rate (Pearce-Hall associability): a reversal's
burst of prediction error speeds learning up; a stable world calms it down."""
from Executive_Drive.WorldModel.value import ValueSystem


def test_rate_starts_at_the_base_and_fixed_mode_never_moves():
    v = ValueSystem(alpha=0.2, gamma=0.0, adaptive=True)
    assert v.rate("s") == 0.2
    f = ValueSystem(alpha=0.2, gamma=0.0, adaptive=False)
    for _ in range(5):
        f.update("s", "a", -1.0, "s")
    assert f.rate("s") == 0.2


def test_surprise_raises_the_rate_and_predictability_lowers_it():
    v = ValueSystem(alpha=0.2, gamma=0.0, adaptive=True)
    for _ in range(30):
        v.update("s", "a", 1.0, "s")                 # fully predictable
    calm = v.rate("s")
    assert calm < 0.2
    for _ in range(3):
        v.update("s", "a", -1.0, "s")                # the world flips
    assert v.rate("s") > 0.2 > calm


def test_adaptive_relearns_a_reversal_faster():
    def trials_to_flip(adaptive):
        v = ValueSystem(alpha=0.15, gamma=0.0, adaptive=adaptive)
        for _ in range(40):
            v.update("s", "A", 1.0, "s")
            v.update("s", "B", -1.0, "s")
        for t in range(1, 60):                       # now B is good, A bad
            v.update("s", "A", -1.0, "s")
            v.update("s", "B", 1.0, "s")
            if v.best_action("s", ["A", "B"])[0] == "B":
                return t
        return 60
    assert trials_to_flip(True) < trials_to_flip(False)


def test_the_rate_stays_in_bounds():
    from Executive_Drive.WorldModel.value import ALPHA_BOUNDS
    v = ValueSystem(alpha=0.5, gamma=0.0, adaptive=True)
    for r in [-50.0, 40.0] * 10:
        v.update("s", "a", r, "s")
        assert ALPHA_BOUNDS[0] <= v.rate("s") <= ALPHA_BOUNDS[1]

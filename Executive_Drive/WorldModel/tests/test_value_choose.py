import random

from Executive_Drive.WorldModel.value import ValueSystem


def _vs():
    v = ValueSystem(alpha=1.0, gamma=0.0, adaptive=False)   # exact Q values for choice tests
    v.update("s", "a", 2.0, "s")
    v.update("s", "b", 0.0, "s")
    return v


def test_zero_temperature_is_greedy():
    v = _vs()
    assert all(v.choose("s", ["a", "b"], 0, random.Random(i)) == "a" for i in range(20))


def test_softmax_follows_values():
    v, rng = _vs(), random.Random(1)
    share = sum(v.choose("s", ["a", "b"], 1.0, rng) == "a" for _ in range(4000)) / 4000
    assert 0.84 < share < 0.92          # e^2 / (e^2 + 1) = 0.881


def test_bonus_shifts_choice_and_best_action_is_unchanged():
    v, rng = _vs(), random.Random(2)
    share_b = sum(v.choose("s", ["a", "b"], 0.5, rng, bonus={"b": 3.0}) == "b"
                  for _ in range(2000)) / 2000
    assert share_b > 0.8
    assert v.best_action("s", ["a", "b"]) == ("a", 2.0)
    assert v.choose("s", [], 1.0, rng) is None

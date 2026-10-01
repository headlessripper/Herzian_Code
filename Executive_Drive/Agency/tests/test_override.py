"""HabitOverride: the prefrontal veto on a habit that stopped paying."""
from dataclasses import replace

from Executive_Drive.Agency.override import HabitOverride
from Self_Drive.Identity import Identity

TEMP = Identity.generate(seed=11).temperament


def test_failure_suppresses_and_success_releases():
    o = HabitOverride(gain=1.0, release=0.5)
    assert o.gate("wcst", "colour") == 1.0
    o.observe("wcst", "colour", -0.6)
    assert o.gate("wcst", "colour") < 0.5 and o.gate("wcst", "shape") == 1.0
    o.observe("wcst", "colour", -2.0)
    assert o.gate("wcst", "colour") == 0.0                 # fully vetoed, never negative
    o.observe("wcst", "colour", +0.8)
    assert o.gate("wcst", "colour") == 0.5                 # released by half


def test_the_override_cuts_card_sort_perseveration_and_adaptive_value_speeds_reversal():
    from ProvingGround.cognition.contestants import OrganContestant, play
    from ProvingGround.cognition.tasks import CardSort, Reversal

    def mean(task_cls, metric, **kw):
        vals = []
        for s in range(8):
            c = OrganContestant(TEMP, seed=s, **kw)
            vals.append(play(task_cls(seed=s), c)[metric])
            c.close()
        return sum(vals) / len(vals)

    assert (mean(CardSort, "perseverative_errors", override=True)
            < mean(CardSort, "perseverative_errors", override=False))
    assert (mean(Reversal, "trials_to_criterion", adaptive=True)
            < mean(Reversal, "trials_to_criterion", adaptive=False))

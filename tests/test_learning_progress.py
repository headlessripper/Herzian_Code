import random

from Motivation_Drive.Drives.drives import DriveSystem
from Motivation_Drive.Drives.progress import LearningProgress


def _feed(lp, rng, n=30):
    for i in range(n):
        lp.observe(0, max(0.05, 0.9 - 0.025 * i), ["beekeeping"])     # error falling: learnable
        lp.observe(1, 0.85 + rng.uniform(-0.1, 0.1), ["static"])      # error high, never falls: noise


def test_a_learnable_topic_beats_noise():
    lp, rng = LearningProgress(), random.Random(0)
    for i in range(12):
        lp.observe(0, 0.9 - 0.04 * i, ["beekeeping", "hives"])
        lp.observe(1, 0.85 + rng.uniform(-0.1, 0.1), ["static"])
    subject, interest = lp.best()
    assert subject == "beekeeping" and interest > lp.interest(1)


def test_feared_subjects_are_never_chosen():
    lp = LearningProgress()
    for i in range(12):
        lp.observe(0, 0.9 - 0.04 * i, ["football"])
    assert lp.best(exclude=lambda s: s == "football") is None


def test_drives_spark_from_interest_and_fall_back_without_it():
    d = DriveSystem(rng=random.Random(0))
    d.observe(0.1, interacted=True, subject="hello", interest=0.6, interest_subject="beekeeping")
    assert d.spark_subject == "beekeeping"
    d2 = DriveSystem(rng=random.Random(0))
    d2.observe(0.9, interacted=True, subject="volcanoes")
    assert d2.spark_subject == "volcanoes"                          # unchanged behaviour


def test_it_survives_a_restart(tmp_path):
    p = str(tmp_path / "lp.json")
    lp = LearningProgress(p)
    for i in range(5):
        lp.observe(2, 0.8 - 0.1 * i, ["bees"])
    lp.save()
    assert LearningProgress.load(p).interest(2) == lp.interest(2)

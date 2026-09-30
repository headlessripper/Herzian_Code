import random
from Motivation_Drive.Drives.drives import DriveSystem, _is_substantive


def _ds():
    return DriveSystem(rng=random.Random(0))


def test_substantive_helper():
    assert _is_substantive("combustion")
    assert not _is_substantive("feeling")   # trivial/filler
    assert not _is_substantive("hi")        # too short
    assert not _is_substantive("")          # blank
    assert not _is_substantive("today")     # trivial


def test_substantive_subject_sparks_and_seed_is_constrained():
    ds = _ds()
    ds.observe(novelty=1.0, interacted=True, subject="combustion")
    imp = ds.reflex(now=10_000_000_000.0)  # far past any cooldown
    assert imp is not None
    assert "combustion" in imp.seed
    assert "do not introduce any new topic" in imp.seed.lower()


def test_trivial_subject_does_not_spark():
    ds = _ds()
    ds.observe(novelty=1.0, interacted=True, subject="feeling")
    assert ds.reflex(now=10_000_000_000.0) is None


def test_blank_subject_does_not_spark_even_on_high_novelty():
    ds = _ds()
    ds.observe(novelty=1.0, interacted=True, subject="")
    assert ds.reflex(now=10_000_000_000.0) is None


def test_low_novelty_does_not_spark():
    ds = _ds()
    ds.observe(novelty=0.2, interacted=True, subject="combustion")
    assert ds.reflex(now=10_000_000_000.0) is None

from Memory_Drive.Episodic.forgetting import ForgettingCurve


def test_retention_decreases_with_age():
    fc = ForgettingCurve()
    now = 1_000_000.0
    fresh = fc.retention(strength=1.0, last_accessed=now, now=now)
    old = fc.retention(strength=1.0, last_accessed=now - fc.base_halflife * 3, now=now)
    assert fresh > 0.99
    assert old < fresh


def test_stronger_memory_retains_better():
    fc = ForgettingCurve()
    now = 1_000_000.0
    age = fc.base_halflife
    weak = fc.retention(strength=1.0, last_accessed=now - age, now=now)
    strong = fc.retention(strength=3.0, last_accessed=now - age, now=now)
    assert strong > weak


def test_should_prune_requires_all_three_conditions():
    fc = ForgettingCurve(base_halflife=100.0, floor=0.2, min_age=1000.0, keep_recalls=1)
    now = 1_000_000.0
    faded_old_unrecalled = dict(strength=1.0, last_accessed=now - 100_000.0, recall_count=0, now=now)
    assert fc.should_prune(**faded_old_unrecalled) is True
    # any single condition failing -> keep
    assert fc.should_prune(strength=1.0, last_accessed=now - 100.0, recall_count=0, now=now) is False   # too recent (age)
    assert fc.should_prune(strength=1.0, last_accessed=now - 100_000.0, recall_count=5, now=now) is False  # recalled often
    assert fc.should_prune(strength=3.0, last_accessed=now - 100.0, recall_count=0, now=now) is False    # still strong/recent

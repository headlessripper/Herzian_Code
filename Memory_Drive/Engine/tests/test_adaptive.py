from Memory_Drive.Engine.adaptive import AdaptiveThreshold, ThresholdStore


def test_useful_samples_below_threshold_lower_it():
    t = AdaptiveThreshold("encode", initial=0.5, lo=0.1, hi=0.9, lr=0.2)
    start = t.value
    for _ in range(20):
        t.observe(sample=0.3, useful=True)   # useful stuff sits below -> lower the bar
    assert t.value < start and t.value >= 0.1


def test_useless_samples_above_threshold_raise_it():
    t = AdaptiveThreshold("encode", initial=0.5, lo=0.1, hi=0.9, lr=0.2)
    start = t.value
    for _ in range(20):
        t.observe(sample=0.7, useful=False)  # junk sits above -> raise the bar
    assert t.value > start and t.value <= 0.9


def test_bounds_and_fail_soft_on_bad_sample():
    t = AdaptiveThreshold("x", 0.5, 0.1, 0.9)
    t.observe(sample=None, useful=True)      # bad input ignored
    assert t.value == 0.5


def test_store_roundtrip(tmp_path):
    p = str(tmp_path / "th.json")
    s = ThresholdStore(p)
    t = s.get("encode", 0.5, 0.1, 0.9)
    t.observe(0.2, True); s.save()
    s2 = ThresholdStore(p)
    assert abs(s2.get("encode", 0.5, 0.1, 0.9).value - t.value) < 1e-9

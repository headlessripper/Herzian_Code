from Motivation_Drive.Drives.drives import DriveSystem, Impulse


def test_tick_raises_boredom_and_social():
    d = DriveSystem()
    before = d._levels["social"]
    d.tick(600)  # ten minutes pass
    assert d._levels["social"] > before
    assert d._levels["boredom"] > 0.0


def test_high_novelty_sparks_curiosity_about_subject():
    d = DriveSystem()
    d.observe(novelty=1.0, interacted=True, subject="combustion")
    assert d._spark_subject == "combustion"
    assert d._levels["curiosity"] >= 0.85
    assert d._levels["social"] == 0.0  # interaction fully sates social need


def test_low_novelty_does_not_spark_curiosity():
    d = DriveSystem()
    d.observe(novelty=0.1, interacted=True, subject="weather")
    assert d._spark_subject is None
    assert d.reflex(now=0.0) is None


def test_curiosity_reflex_fires_same_turn_with_subject():
    d = DriveSystem()
    d.observe(novelty=1.0, interacted=True, subject="combustion")
    imp = d.reflex(now=100.0)
    assert imp is not None and imp.kind == "curiosity" and "combustion" in imp.seed
    # consumed: an immediate second reflex does not re-fire
    assert d.reflex(now=100.0) is None


def test_impulse_ignores_curiosity():
    d = DriveSystem()
    d._levels["curiosity"] = 1.0
    d._spark_subject = "x"
    assert d.impulse(now=0.0) is None  # curiosity is a same-turn reflex, not a loop impulse


def test_wants_reports_strongest_drive():
    d = DriveSystem()
    d._levels.update({"curiosity": 0.95, "boredom": 0.1, "social": 0.1})
    assert "curious" in d.wants().lower()
    d2 = DriveSystem()
    d2._levels.update({"curiosity": 0.0, "boredom": 0.0, "social": 0.0})
    assert d2.wants() == ""  # nothing pressing


def test_impulse_fires_boredom_social_then_respects_cooldown():
    d = DriveSystem()
    d._levels["social"] = 1.0
    imp = d.impulse(now=1000.0)
    assert isinstance(imp, Impulse) and imp.kind == "social" and imp.seed
    # immediately after, the same drive is on cooldown -> no repeat (min cooldown >> 1s)
    d._levels["social"] = 1.0
    assert d.impulse(now=1000.0 + 1) is None


def test_cooldown_is_randomized_and_bounded():
    import random
    from Motivation_Drive.Drives.drives import COOLDOWN_MIN, COOLDOWN_MAX
    d = DriveSystem(rng=random.Random(0))  # seeded -> deterministic randomized gap
    d._levels["social"] = 1.0
    d.impulse(now=0.0)                      # fires; sets a randomized cooldown_until
    until = d._cooldown_until["social"]
    assert COOLDOWN_MIN <= until <= COOLDOWN_MAX   # within the human range, not fixed
    d._levels["social"] = 1.0
    assert d.impulse(now=until - 1) is None        # still cooling down
    d._levels["social"] = 1.0
    assert d.impulse(now=until + 1) is not None    # allowed once past the random gap


def test_save_and_load_round_trip(tmp_path):
    path = str(tmp_path / "drives.json")
    d = DriveSystem(path=path)
    d._levels["boredom"] = 0.7
    d.save()
    reloaded = DriveSystem.load(path)
    assert abs(reloaded._levels["boredom"] - 0.7) < 1e-9


def test_load_missing_file_neutral(tmp_path):
    d = DriveSystem.load(str(tmp_path / "nope.json"))
    assert set(d._levels) == {"curiosity", "boredom", "social"}


# ---- appraisal path (Task 4) -------------------------------------------------

def test_drives_decay_toward_baseline():
    d = DriveSystem()
    for k in d._levels: d._levels[k] = 1.0
    d.decay_step()                            # new: pull toward baseline
    assert all(v < 1.0 for v in d._levels.values())


def test_observe_prefers_appraised_concept_over_subject():
    d = DriveSystem()
    d.observe(novelty=1.0, interacted=True, subject="weather", concept="combustion")
    assert d._spark_subject == "combustion"

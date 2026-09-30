"""Tests for the Identity package determinism, uniqueness, realism, persistence."""

import os
import tempfile

from Self_Drive.Identity import BigFive, Identity, TRAITS, apply_to_mind
from Self_Drive.Identity.traits import _CORR, _cholesky


def test_seed_is_the_genome_deterministic():
    a = Identity.generate(seed=12345)
    b = Identity.generate(seed=12345)
    assert a.name == b.name
    assert a.traits.as_dict() == b.traits.as_dict()
    assert a.values == b.values
    assert a.temperament.as_dict() == b.temperament.as_dict()


def test_each_identity_is_unique():
    names = set()
    profiles = set()
    for s in range(40):
        idn = Identity.generate(seed=s)
        names.add(idn.name)
        profiles.add(tuple(sorted(idn.traits.as_dict().items())))
    # No two seeds should collapse to the same personality; names mostly distinct.
    assert len(profiles) == 40
    assert len(names) >= 35


def test_traits_in_range_and_populated():
    idn = Identity.generate(seed=7)
    for t in TRAITS:
        v = getattr(idn.traits, t)
        assert 0.0 <= v <= 100.0


def test_correlation_matrix_is_positive_definite():
    # Cholesky only succeeds on an SPD matrix; a failure would raise/NaN.
    L = _cholesky(_CORR)
    assert L[0][0] > 0 and L[4][4] > 0


def test_traits_show_expected_correlation_sign():
    # Over many draws, Conscientiousness and Neuroticism should correlate
    # negatively (the Stability factor), matching the encoded matrix.
    import statistics
    cs, ns = [], []
    for s in range(400):
        t = Identity.generate(seed=s).traits
        cs.append(t.conscientiousness)
        ns.append(t.neuroticism)
    # crude Pearson
    mc, mn = statistics.mean(cs), statistics.mean(ns)
    cov = sum((c - mc) * (n - mn) for c, n in zip(cs, ns)) / len(cs)
    sc = statistics.pstdev(cs) or 1
    sn = statistics.pstdev(ns) or 1
    r = cov / (sc * sn)
    assert r < 0, f"expected negative C~N correlation, got {r:.2f}"


def test_values_sum_to_one_and_lead_with_something():
    idn = Identity.generate(seed=3)
    assert abs(sum(idn.values.values()) - 1.0) < 1e-6
    assert idn.describe()  # doesn't crash
    lead = idn.tagline
    assert "driven by" in lead


def test_temperament_params_in_sane_ranges():
    for s in range(30):
        tm = Identity.generate(seed=s).temperament
        assert 0.03 <= tm.exploration <= 0.75
        assert 0.4 <= tm.reward_sensitivity <= 1.0
        assert 0.05 <= tm.learning_rate <= 0.6
        assert 0.80 <= tm.discount <= 0.97
        assert 2 <= tm.planning_horizon <= 5
        assert 0.95 <= tm.memory_retention <= 0.995


def test_conscientiousness_drives_planning_horizon():
    # Higher C should never plan shorter than lower C (monotone mapping).
    low = BigFive(50, 5, 50, 50, 50)
    high = BigFive(50, 95, 50, 50, 50)
    from Self_Drive.Identity.temperament import Temperament
    assert Temperament.from_traits(high).planning_horizon >= Temperament.from_traits(low).planning_horizon
    assert Temperament.from_traits(high).discount >= Temperament.from_traits(low).discount


def test_persistence_born_once_round_trip():
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
        path = os.path.join(d, "id.json")
        first = Identity.load_or_create(path, seed=99)
        assert os.path.exists(path)
        again = Identity.load_or_create(path)  # no seed: must be the SAME person
        assert again.seed == first.seed
        assert again.name == first.name
        assert again.traits.as_dict() == first.traits.as_dict()


def test_system_prompt_is_in_character():
    idn = Identity.generate(seed=21)
    sp = idn.system_prompt()
    assert idn.name in sp
    assert "generic assistant" in sp  # explicitly told not to be one


def test_apply_to_mind_pushes_temperament_into_loop():
    # A tiny fake mind with the attributes AlphaMind exposes.
    class V: alpha = 0.3; gamma = 0.9
    class P: gamma = 0.9; horizon = 3
    class R: persona = None
    class M: pass
    m = M(); m.value = V(); m.planner = P(); m.llm_reasoner = R()
    idn = Identity.generate(seed=5)
    apply_to_mind(idn, m)
    assert m.value.alpha == idn.temperament.learning_rate
    assert m.planner.horizon == idn.temperament.planning_horizon
    assert m.identity is idn
    # Persona is threaded into action selection, not just the reply voice.
    assert m.llm_reasoner.persona == idn.system_prompt()
    assert idn.name in m.llm_reasoner.persona


if __name__ == "__main__":
    import pytest
    raise SystemExit(pytest.main([__file__, "-q"]))

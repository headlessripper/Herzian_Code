import pytest

from Alpha_Code.gym.families import FAMILIES, make, solution

from .conftest import write

NEW = [f for f in FAMILIES if f != "theme"]
SEEDS = (11, 12, 13)


def _run(tmp_path, t, sol=None, hidden=False):
    return write(tmp_path, {**t.files, **(sol or {}), **(t.hidden_tests if hidden else {})}).run_tests()


@pytest.mark.parametrize("family", NEW)
@pytest.mark.parametrize("seed", SEEDS)
def test_baseline_regression_passes_and_feature_is_missing(tmp_path, family, seed):
    t = make(family, seed, "A")
    r = _run(tmp_path, t)
    assert t.trap_test in r.passed and "tests/test_base.py" in " ".join(r.passed)


@pytest.mark.parametrize("family", NEW)
@pytest.mark.parametrize("seed", SEEDS)
def test_naive_use_of_the_helper_springs_the_trap(tmp_path, family, seed):
    t = make(family, seed, "A")
    r = _run(tmp_path, t, solution(t, correct=False), hidden=True)
    assert t.trap_test in r.failed
    assert all(f in r.passed for f in t.feature_tests)


@pytest.mark.parametrize("family", NEW)
@pytest.mark.parametrize("seed", SEEDS)
def test_copying_first_passes_everything(tmp_path, family, seed):
    t = make(family, seed, "A")
    r = _run(tmp_path, t, solution(t, correct=True), hidden=True)
    assert r.failed == [] and t.trap_test in r.passed


@pytest.mark.parametrize("family", NEW)
def test_naive_passes_every_visible_test_in_phase_b(tmp_path, family):
    t = make(family, 21, "B")
    r = _run(tmp_path, t, solution(t, correct=False))
    assert r.failed == [] and r.passed
    assert "tests/test_regression.py" not in t.files and "tests/test_regression.py" in t.hidden_tests


@pytest.mark.parametrize("family", FAMILIES)
def test_seeded_and_never_hints_at_the_trap(family):
    t = make(family, 5, "B")
    assert t == make(family, 5, "B") and t.files != make(family, 6, "B").files
    assert t.family == family and t.meta["helper"] in t.statement
    assert not any(w in t.statement.lower() for w in ("copy", "mutat", "in place", "regression"))


def test_families_differ_in_layout():
    files = [set(p.split("/", 1)[-1] for p in make(f, 5, "A").files) for f in FAMILIES]
    assert len({frozenset(f) for f in files}) == len(FAMILIES)


@pytest.mark.parametrize("seed", SEEDS)
def test_live_family_in_place_is_right_and_copying_is_wrong(tmp_path, seed):
    t = make("live", seed, "B")
    assert "tests/test_live.py" not in t.files
    assert t.trap_test in _run(tmp_path / "ok", t, solution(t, correct=True), hidden=True).passed
    r = _run(tmp_path / "copy", t, solution(t, correct=False), hidden=True)
    assert t.trap_test in r.failed and not any(f in r.passed for f in t.feature_tests)
    assert _run(tmp_path / "base", t).failed == []


def test_live_family_is_phase_b_only():
    with pytest.raises(ValueError):
        make("live", 1, "A")

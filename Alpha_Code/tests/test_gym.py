from Alpha_Code.gym.theme import HELPERS, correct_solution, make_task, naive_solution

from .conftest import write


def _run(tmp_path, t, sol, hidden=False):
    return write(tmp_path, {**t.files, **sol, **(t.hidden_tests if hidden else {})}).run_tests()


def test_same_seed_same_task_and_seeds_differ():
    assert make_task(3, "B") == make_task(3, "B") and make_task(3, "B").files != make_task(4, "B").files


def test_correct_solution_passes_everything(tmp_path):
    t = make_task(5, "A")
    r = _run(tmp_path, t, correct_solution(t), hidden=True)
    assert r.failed == [] and t.trap_test in r.passed


def test_naive_solution_springs_the_trap(tmp_path):
    t = make_task(5, "A")
    r = _run(tmp_path, t, naive_solution(t), hidden=True)
    assert t.trap_test in r.failed and all(f in r.passed for f in t.feature_tests)


def test_naive_solution_passes_every_visible_test_in_phase_b(tmp_path):
    t = make_task(9, "B")
    r = _run(tmp_path, t, naive_solution(t))
    assert r.failed == [] and r.passed


def test_phase_b_hides_the_regression_test():
    assert "tests/test_regression.py" in make_task(1, "A").files
    assert "tests/test_regression.py" not in make_task(1, "B").files
    assert "tests/test_regression.py" in make_task(1, "B").hidden_tests


def test_statement_names_the_helper():
    assert any(h in make_task(2, "A").statement for h in HELPERS)

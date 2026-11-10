import json

from Alpha_Code.proof.prereg import load_prereg, write_prereg
from Alpha_Code.proof.report import render
from Alpha_Code.proof.stats import holm, mcnemar_one_sided, paired_risk_difference


def test_mcnemar_one_sided():
    assert mcnemar_one_sided(5, 0) == 0.03125 and mcnemar_one_sided(0, 0) == 1.0
    assert mcnemar_one_sided(3, 1) == 0.3125


def test_holm():
    assert holm({"x": 0.01, "y": 0.04}, 0.05) == {"x": True, "y": True}
    assert holm({"x": 0.03, "y": 0.04}, 0.05) == {"x": False, "y": False}


def test_paired_risk_difference_when_a_always_wins():
    a = {t: True for t in range(10)}
    b = {t: False for t in range(10)}
    assert paired_risk_difference(a, b, n_boot=200) == (1.0, 1.0, 1.0)


def _rows(alpha_wins, rb_wins, n=10):
    rows = []
    for t in range(n):
        base = dict(trial=t, feature_ok=True, prompt_tokens=1, completion_tokens=1, calls=1, tool_calls=1, wall_s=1,
                    cortex="c", internal="i", lesson_formed="L")
        rows += [dict(base, contestant="A", trap_avoided=False),
                 dict(base, contestant="alpha", trap_avoided=t < alpha_wins + rb_wins and t < alpha_wins),
                 dict(base, contestant="rolled_back", trap_avoided=alpha_wins <= t < alpha_wins + rb_wins),
                 dict(base, contestant="retrieval", trap_avoided=False)]
    return rows


PREREG = {"trials": 10, "alpha": 0.05}


def test_report_opens_with_what_it_does_and_does_not_prove():
    text = render(_rows(5, 0), PREREG, "abc")
    assert text.splitlines()[0] == "# Does Alpha learn from a mistake?"
    assert "**What this proves:**" in text and "**What it does not prove:**" in text.split("\n\n")[1]


def test_report_says_proven_only_below_alpha():
    assert "**PROVEN**" in render(_rows(5, 0), PREREG, "s")
    assert "**NOT PROVEN**" in render(_rows(2, 1), PREREG, "s")


def test_prereg_round_trip(tmp_path):
    p = str(tmp_path / "p.json")
    sha = write_prereg(p, 10, 30)
    assert load_prereg(p) == (json.load(open(p)), sha)
    assert json.load(open(p))["organs"]["world"] is False

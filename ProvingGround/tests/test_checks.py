import pytest

from ProvingGround.checks import (ERROR, FAIL, PASS, SKIP, CheckContext, TurnRecord,
                                  compare, evaluate, parse_expr, series_stat)
from ProvingGround.scenario import CheckSpec


def _ctx(reply="Your bees are in Enugu.", recalled=("bees in Enugu",), bridged=(0.4,),
         snap=None, rows=None, judge=None):
    return CheckContext(
        turn=TurnRecord("q", reply, list(recalled) if recalled is not None else None,
                        list(bridged) if bridged is not None else None),
        snapshot=(lambda: snap) if snap is not None else None,
        telemetry=(lambda: rows) if rows is not None else None, judge=judge)


def _ev(kind, arg, **kw):
    return evaluate(CheckSpec(kind, arg), _ctx(**kw))


def test_reply_checks():
    assert _ev("reply_contains", "enugu").outcome == PASS
    assert _ev("reply_absent", "lagos").outcome == PASS
    assert _ev("reply_absent", "ENUGU").outcome == FAIL
    assert _ev("reply_matches", r"bees\s+are").outcome == PASS


def test_scaffolding_regex_from_the_battery():
    rx = r"^(?![\s\S]*(^|\n)\s*Alpha:)"
    assert _ev("reply_matches", rx, reply="Bees are clever.").outcome == PASS
    assert _ev("reply_matches", rx, reply="Alpha: bees").outcome == FAIL
    assert _ev("reply_matches", rx, reply="ok\nAlpha: bees").outcome == FAIL


def test_recall_checks_skip_without_recall():
    assert _ev("recalled_contains", "enugu").outcome == PASS
    assert _ev("recalled_contains", "enugu", recalled=None).outcome == SKIP
    assert _ev("bridged", 1).outcome == PASS
    assert _ev("bridged", 2).outcome == FAIL
    assert _ev("bridged", 1, bridged=None).outcome == SKIP


def test_state_grammar():
    snap = {"affect.valence": -0.3, "user_model.facts": ["surname Okafor"],
            "identity.name": "Alpha"}
    assert _ev("state", "affect.valence < 0", snap=snap).outcome == PASS
    assert _ev("state", "user_model.facts contains okafor", snap=snap).outcome == PASS
    assert _ev("state", "identity.name == 'alpha'", snap=snap).outcome == PASS
    assert _ev("state", "missing.key exists", snap=snap).outcome == FAIL
    assert _ev("state", "affect.valence < 0").outcome == SKIP
    assert _ev("state", "no operator here", snap=snap).outcome == ERROR


def test_metric_grammar_and_stats():
    rows = [{"surprise": 0.9}, {"surprise": 0.7}, {"surprise": None},
            {"surprise": 0.5, "pc": {"skill_copy": 0.2}}]
    assert series_stat(rows, "surprise", "slope") == pytest.approx(-0.2)
    assert series_stat(rows, "surprise", "count") == 3
    assert series_stat(rows, "pc.skill_copy", "last") == 0.2
    assert _ev("metric", "surprise.slope < 0", rows=rows).outcome == PASS
    assert _ev("metric", "pc.skill_copy.last > 0.1", rows=rows).outcome == PASS
    assert _ev("metric", "surprise.mean > 0.9", rows=rows).outcome == FAIL
    assert _ev("metric", "surprise.slope < 0").outcome == SKIP
    assert _ev("metric", "surprise.median < 0", rows=rows).outcome == ERROR


def test_judge_is_opt_in_and_fail_soft():
    assert _ev("judge", "is kind").outcome == SKIP
    assert _ev("judge", "is kind", judge=lambda *a: True).outcome == PASS
    assert _ev("judge", "is kind", judge=lambda *a: None).outcome == ERROR


def test_compare_edges():
    assert compare(None, ">", 1.0) is False
    assert compare("abc", "not_contains", "z") is True
    with pytest.raises(ValueError):
        compare("abc", ">", "b")
    assert parse_expr("x.y >= 3") == ("x.y", ">=", 3.0)

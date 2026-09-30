import os

import pytest

from ProvingGround.scenario import ScenarioError, load_dir, parse

SCEN_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "scenarios")


def _ok(**over):
    d = {"id": "x", "tier": "smoke", "sessions": [
        {"turns": [{"user": "hi", "checks": [{"reply_contains": "hi"}]}]}]}
    d.update(over)
    return d


def test_parse_minimal():
    s = parse(_ok())
    assert s.id == "x" and s.sessions[0].turns[0].checks[0].name == "reply_contains:hi"


@pytest.mark.parametrize("bad", [
    {"id": None},
    {"tier": "nightly"},
    {"sessions": []},
    {"sessions": [{"turns": []}]},
    {"sessions": [{"between": ["nap"], "turns": [{"user": "a"}]}]},
    {"sessions": [{"turns": [{"user": ""}]}]},
    {"sessions": [{"turns": [{"user": "a", "checks": [{"vibes": 1}]}]}]},
    {"sessions": [{"turns": [{"user": "a", "checks": [{"a": 1, "b": 2}]}]}]},
    {"sessions": [{"turns": [{"user": "a", "checks": [{"state": ""}]}]}]},
])
def test_parse_rejects(bad):
    with pytest.raises(ScenarioError):
        parse(_ok(**bad))


def test_between_accepts_a_single_string():
    s = parse(_ok(sessions=[{"turns": [{"user": "a"}]},
                            {"between": "sleep", "turns": [{"user": "b"}]}]))
    assert s.sessions[1].between == ["sleep"]


def test_shipped_battery_is_valid_and_parseable():
    from ProvingGround.checks import parse_expr
    scenarios = load_dir(SCEN_DIR)
    assert len(scenarios) >= 8
    for s in scenarios:
        for c in s.checks():
            if c.kind in ("state", "metric"):
                parse_expr(c.arg)            # every expression is well-formed
    smoke = load_dir(SCEN_DIR, tier="smoke")
    full = load_dir(SCEN_DIR, tier="full")
    assert {s.id for s in smoke} <= {s.id for s in full}   # full is a superset


def test_duplicate_ids_rejected(tmp_path):
    for n in ("a.yaml", "b.yaml"):
        (tmp_path / n).write_text("id: same\nsessions:\n  - turns:\n      - user: hi\n")
    with pytest.raises(ScenarioError):
        load_dir(str(tmp_path))


def test_repeated_check_is_labelled_by_position():
    s = parse(_ok(sessions=[
        {"turns": [{"user": "a", "checks": [{"state": "affect.mood < 0"}]}]},
        {"between": ["restart"], "turns": [{"user": "b", "checks": [{"state": "affect.mood < 0"},
                                                                    {"reply_contains": "x"}]}]}]))
    names = [c.name for c in s.checks()]
    assert names == ["state:affect.mood < 0 @s1t1", "state:affect.mood < 0 @s2t1",
                     "reply_contains:x"]

from tools.capability_probe import capability_delta


def test_delta_scores_help_neutral_hurt():
    on = {"a": True, "b": True, "c": False}
    off = {"a": False, "b": True, "c": True}
    d = capability_delta(on, off)
    assert d == {"a": 1, "b": 0, "c": -1}


def test_delta_ignores_unmatched_keys():
    assert capability_delta({"a": True}, {}) == {"a": 0}

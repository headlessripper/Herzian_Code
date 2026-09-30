from Self_Drive.SelfModel.self_model import SelfModel


class _Ident:
    name = "Alpha"
    self_narrative = "I value learning."


def test_confidence_scales_with_recall():
    sm = SelfModel()
    assert sm.assess([]).level == "low"
    assert sm.assess(["a", "b"]).level == "medium"
    assert sm.assess(["a", "b", "c"]).level == "high"


def test_hedging_hint_only_when_low():
    sm = SelfModel()
    assert sm.hedging_hint(sm.assess([])) is not None            # low -> hedge
    assert sm.hedging_hint(sm.assess(["a", "b", "c"])) is None    # high -> no hedge


def test_record_and_recent_trend_in_introspect():
    sm = SelfModel()
    for _ in range(3):
        sm.record(sm.assess([]))  # several low-confidence turns
    text = sm.introspect(_Ident(), feeling="curious")
    assert "Alpha" in text
    assert "curious" in text
    assert "uncertain more often than not" in text  # confidence trend, not narrative


def test_introspect_without_identity():
    sm = SelfModel()
    text = sm.introspect(None, feeling=None)
    assert isinstance(text, str) and text  # never blank / never raises

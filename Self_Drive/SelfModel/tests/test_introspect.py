from Self_Drive.SelfModel.self_model import SelfModel, Confidence


class FakeIdentity:
    name = "Zephyr"
    self_narrative = "I am a blend of curious openness and a touch of neuroticism."


def test_introspect_never_contains_self_narrative():
    sm = SelfModel()
    out = sm.introspect(FakeIdentity(), feeling="content")
    assert "Zephyr" in out
    assert "content" in out
    assert FakeIdentity.self_narrative not in out
    assert "blend of curious openness" not in out


def test_introspect_handles_missing_identity_and_feeling():
    sm = SelfModel()
    out = sm.introspect(None, feeling=None)
    assert "Alpha" in out  # falls back to default name, no crash

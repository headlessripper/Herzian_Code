from Cognition.salience import SalienceGate


def test_explicit_memory_cue_encodes():
    g = SalienceGate()
    assert g.assess("my name is Nate", recalled=[], feeling="calm").worth_encoding


def test_high_arousal_encodes():
    g = SalienceGate()
    # "distressed" is an activating emotion the affect system actually emits
    s = g.assess("the meeting got moved again", recalled=["meeting"], feeling="distressed")
    assert s.worth_encoding


def test_affect_activating_words_encode():
    g = SalienceGate()
    for word in ("excited", "alert", "distressed"):
        s = g.assess("the launch window slipped once more", recalled=["launch"], feeling=word)
        assert s.worth_encoding, word


def test_non_affect_words_do_not_trigger_high_arousal():
    g = SalienceGate()
    # words the affect system never emits must not gate encoding on their own
    s = g.assess("the meeting got moved again", recalled=["meeting"], feeling="angry")
    assert not s.worth_encoding


def test_novel_input_encodes():
    g = SalienceGate()
    s = g.assess("tell me about quantum tunnelling", recalled=[], feeling="calm")
    assert s.worth_encoding


def test_familiar_low_arousal_not_encoded():
    g = SalienceGate()
    s = g.assess("how are you doing today", recalled=["greeting", "mood"], feeling="calm")
    assert not s.worth_encoding


def test_too_short_not_encoded():
    g = SalienceGate()
    assert not g.assess("ok sure", recalled=[], feeling="calm").worth_encoding

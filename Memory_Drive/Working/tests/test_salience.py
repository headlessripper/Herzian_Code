from Memory_Drive.Working.salience import SalienceGate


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


def test_no_surprise_arg_is_unchanged_recall_path():
    g = SalienceGate()
    # nothing recalled, no surprise arg -> the old "novel (nothing recalled)" path
    s = g.assess("tell me about quantum tunnelling", recalled=[], feeling="calm")
    assert s.worth_encoding and s.reason == "novel (nothing recalled)"
    # familiar with recall, no surprise arg -> not encoded
    s2 = g.assess("how are you doing today", recalled=["greeting"], feeling="calm")
    assert not s2.worth_encoding


def test_high_surprise_encodes_with_surprising_reason():
    g = SalienceGate()
    s = g.assess("some ordinary sentence here", recalled=["x"], feeling="calm", surprise=0.8)
    assert s.worth_encoding
    assert s.reason == "surprising (0.80)"


def test_low_surprise_does_not_encode():
    g = SalienceGate()
    s = g.assess("some ordinary sentence here", recalled=[], feeling="calm", surprise=0.1)
    assert not s.worth_encoding
    assert s.reason == "unsurprising (0.10)"


def test_explicit_cue_wins_over_low_surprise():
    g = SalienceGate()
    s = g.assess("my name is Nate", recalled=[], feeling="calm", surprise=0.05)
    assert s.worth_encoding and s.reason.startswith("explicit cue")


def test_high_arousal_wins_over_low_surprise():
    g = SalienceGate()
    s = g.assess("the launch window slipped once more", recalled=["launch"],
                 feeling="distressed", surprise=0.05)
    assert s.worth_encoding and s.reason.startswith("high arousal")


# ---- appraisal path (Task 4) -------------------------------------------------

def test_salience_reads_worth_remembering_over_cues():
    g = SalienceGate()
    s = g.assess("totally uneventful line", recalled=[], worth_remembering=0.9, encode_threshold=0.5)
    assert s.worth_encoding is True and "0.9" in s.reason
    s2 = g.assess("i love pizza", recalled=[], worth_remembering=0.1, encode_threshold=0.5)
    assert s2.worth_encoding is False        # low judged pressure beats the old cue match

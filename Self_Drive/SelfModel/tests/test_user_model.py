from Self_Drive.SelfModel.user_model import UserModel


def test_note_captures_self_disclosure():
    um = UserModel()
    um.note("my name is Nate")
    um.note("my name is Nate")          # confirm a name needs repetition to be surfaced
    um.note("i like cognitive science")
    s = um.summary()
    assert "Nate" in s
    assert "cognitive science" in s


def test_trivial_line_adds_nothing():
    um = UserModel()
    um.note("what time is it")
    assert um.summary() == "" or "know" in um.summary().lower()
    assert um._facts == []


def test_dedupe():
    um = UserModel()
    um.note("my name is Nate")
    um.note("my name is Nate")
    assert len(um._facts) == 1


def test_save_and_load_round_trip(tmp_path):
    path = str(tmp_path / "user.json")
    um = UserModel(path=path)
    um.note("i live in Lagos")
    um.save()
    reloaded = UserModel.load(path)
    assert "Lagos" in reloaded.summary()


def test_load_missing_file_starts_empty(tmp_path):
    um = UserModel.load(str(tmp_path / "nope.json"))
    assert um._facts == []


def test_transient_statements_not_captured():
    um = UserModel()
    um.note("i'm a little confused right now")
    um.note("i have a question about this")
    assert um._facts == []


# ---- stale-identity-bleed fixes (2026-09-02) --------------------------------

def test_name_extraction_trims_rambling():
    """The whole rambling utterance must not be stored as the 'name' only the name.
    This is the exact bug: 'Hi my name is Samuel, nice to meet you...' got stored whole."""
    um = UserModel()
    um.note("Hi my name is Samuel, nice to meet you how are you feeling today")
    name_rec = next(r for r in um._facts if r["kind"] == "name")
    assert name_rec["text"] == "Samuel"


def test_summary_is_soft_not_assertive():
    """summary() must frame facts as a loose impression the mind should not recite,
    not as an authoritative 'What you know about the user' block a weak model parrots."""
    um = UserModel()
    um.note("i like cognitive science")
    s = um.summary()
    assert "What you know about the user" not in s
    assert "recite" in s.lower()
    assert "cognitive science" in s


def test_newer_name_supersedes_older():
    """A new name replaces a stale one instead of both accumulating and confusing the model."""
    um = UserModel()
    um.note("my name is Samuel")
    um.note("my name is Nate")
    names = [r for r in um._facts if r["kind"] == "name"]
    assert len(names) == 1
    assert names[0]["text"] == "Nate"


def test_single_mention_name_is_withheld():
    """A name disclosed once is held but NOT surfaced over-trusting one self-disclosure
    is what let a stranger's test name brand every future user, which the weak model recited."""
    um = UserModel()
    um.note("my name is Samuel")
    assert um.summary() == ""                       # not injected into the prompt
    assert any(r["kind"] == "name" for r in um._facts)  # but still remembered internally


def test_confirmed_name_is_surfaced_plainly():
    """Once a name is confirmed (mentioned again) it may be surfaced and held plainly."""
    um = UserModel()
    um.note("my name is Nate")
    um.note("my name is Nate")
    s = um.summary()
    assert "their name is Nate" in s


def test_stale_facts_decay():
    """Facts not refreshed within the TTL age out, so ancient test data can't persist forever."""
    um = UserModel(ttl_seconds=100)
    um.note("my name is Samuel", now=0.0)
    um.note("my name is Samuel", now=0.0)            # confirm so it would surface if fresh
    assert "Samuel" in um.summary(now=50.0)
    assert um.summary(now=1000.0) == ""             # aged out


def test_backward_compatible_load_old_flat_format(tmp_path):
    """Old {"facts": ["...string..."], "updated": ts} files still load and summarize."""
    import json
    path = str(tmp_path / "user.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"facts": ["i live in Lagos"], "updated": 1788333350.0}, f)
    um = UserModel.load(path)
    assert "Lagos" in um.summary(now=1788333350.0)


def test_fail_soft_on_corrupt_record():
    """A malformed record must never crash note()/summary()."""
    um = UserModel()
    um._facts = [None, {"text": None}, "not-a-dict", 123]
    # Should not raise
    um.summary()
    um.note("my name is Nate")
    um.note("my name is Nate")          # confirm so it surfaces past the name gate
    assert "Nate" in um.summary()


# ---- appraisal path (Task 4) -------------------------------------------------

def test_user_model_notes_appraised_facts():
    um = UserModel()
    um.note("whatever phrasing", facts=["surname is Great", "lives in Lagos"])
    blob = um.summary().lower()
    assert "great" in blob and "lagos" in blob

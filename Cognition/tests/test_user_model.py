from Cognition.user_model import UserModel


def test_note_captures_self_disclosure():
    um = UserModel()
    um.note("my name is Nate")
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

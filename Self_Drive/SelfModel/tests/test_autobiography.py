from Self_Drive.SelfModel.autobiography import Autobiography, Chapter


class FakeLLM:
    def __init__(self, reply="Today I talked with Nate about the mind; I felt engaged."):
        self.reply = reply
    def ask(self, prompt, system=None, **kw):
        return self.reply


class BoomLLM:
    def ask(self, *a, **k):
        raise RuntimeError("model down")


def test_write_chapter_appends_and_returns():
    ab = Autobiography()
    ch = ab.write_chapter(["[user] hi | [alpha] hello"], "curious", FakeLLM())
    assert isinstance(ch, Chapter)
    assert "Nate" in ch.text
    assert ab.self_story().strip().endswith("engaged.")


def test_write_chapter_no_episodes_is_noop():
    ab = Autobiography()
    assert ab.write_chapter([], "calm", FakeLLM()) is None
    assert ab.self_story() == ""


def test_write_chapter_fails_soft():
    ab = Autobiography()
    assert ab.write_chapter(["something happened here"], "calm", BoomLLM()) is None
    assert ab._chapters == []


def test_distill_narrative():
    ab = Autobiography()
    ab.write_chapter(["a moment"], "calm", FakeLLM())
    narr = ab.distill_narrative(FakeLLM("I am someone who values quiet reflection."))
    assert "reflection" in narr


def test_save_and_load_round_trip(tmp_path):
    path = str(tmp_path / "auto.json")
    ab = Autobiography(path=path)
    ab.write_chapter(["a moment"], "calm", FakeLLM())
    reloaded = Autobiography.load(path)
    assert reloaded.self_story().strip().endswith("engaged.")

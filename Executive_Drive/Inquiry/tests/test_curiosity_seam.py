from Memory_Drive.GraphMemory import GraphMemory
from Motivation_Drive.Drives.drives import DriveSystem, Impulse
from Executive_Drive.Workspace.workspace import GlobalWorkspace


class Spy:
    def __init__(self):
        self.calls, self.spoke = [], 0

    def curious(self, subject, question=None, awaiting=False):
        self.calls.append((subject, question, awaiting))

    def user_spoke(self):
        self.spoke += 1


class Drives:
    def __init__(self, imp=None, spark=None):
        self.imp, self.spark_subject = imp, spark

    def reflex(self):
        return self.imp


class LLM:
    def __init__(self, follow="Do tides ever stop?"):
        self.follow = follow

    def ask(self, prompt, system=None, **kw):
        return self.follow


def _ws(tmp_path, drives, llm=None):
    ws = GlobalWorkspace(llm=llm or LLM(), memory=GraphMemory(str(tmp_path / "m.sqlite")),
                         drives=drives, inquiry=Spy())
    return ws, ws.inquiry


def test_asked_question_waits_for_the_user(tmp_path):
    ws, spy = _ws(tmp_path, Drives(Impulse("curiosity", "seed", subject="tides")))
    out = ws._maybe_wonder("Tides are caused by the Moon.")
    assert out.endswith("Do tides ever stop?")
    assert spy.calls == [("tides", "Do tides ever stop?", True)]


def test_filtered_question_is_looked_up_at_once(tmp_path):
    ws, spy = _ws(tmp_path, Drives(Impulse("curiosity", "seed", subject="tides")), LLM(follow=""))
    ws._maybe_wonder("Tides are caused by the Moon.")
    assert spy.calls == [("tides", None, False)]


def test_spark_held_by_cooldown_is_looked_up(tmp_path):
    ws, spy = _ws(tmp_path, Drives(imp=None, spark="tidal locking"))
    ws._maybe_wonder("ok")
    assert spy.calls == [("tidal locking", None, False)]


def test_no_inquiry_seam_is_unchanged(tmp_path):
    ws = GlobalWorkspace(llm=LLM(), memory=GraphMemory(str(tmp_path / "m.sqlite")),
                         drives=Drives(Impulse("curiosity", "seed", subject="tides")))
    assert ws.inquiry is None
    assert ws._maybe_wonder("Tides.").endswith("Do tides ever stop?")


def test_reflex_carries_its_subject_and_spark_is_visible():
    d = DriveSystem()
    d.observe(novelty=1.0, interacted=True, subject="combustion")
    assert d.spark_subject == "combustion"
    imp = d.reflex(now=10**9)
    assert imp is not None and imp.subject == "combustion"


def test_a_new_turn_tells_the_queue_the_user_spoke(tmp_path):
    ws, spy = _ws(tmp_path, None)
    ws.process("hello there")
    assert spy.spoke == 1

from Emotion_Drive.Affect.affect import AffectiveState
from Emotion_Drive.Affect.aversion import AversionMemory


def test_one_hurtful_turn_marks_and_safe_returns_extinguish_it():
    a = AversionMemory()
    a.observe(["football", "opinions"], sentiment=-0.9)
    assert a.fear(["football"]) == 1.0 and a.feared("football")
    a.observe(["weather"], sentiment=0.2)
    assert a.fear(["football"]) == 1.0                        # other topics leave it alone
    for _ in range(3):
        a.observe(["football"], sentiment=0.4)
    assert a.fear(["football"]) < 0.2 and not a.feared("football")


def test_mild_negativity_is_not_hurt():
    a = AversionMemory()
    a.observe(["traffic"], sentiment=-0.3)
    assert a.fear(["traffic"]) == 0.0


def test_affect_shift_makes_it_wary():
    s = AffectiveState()
    v, ar = s.valence, s.arousal
    s.shift(-0.3, 0.3)
    assert s.valence < v and s.arousal > ar


def test_it_survives_a_restart(tmp_path):
    p = str(tmp_path / "av.json")
    a = AversionMemory(p)
    a.observe(["spiders"], sentiment=-0.95)
    a.save()
    assert AversionMemory.load(p).fear(["Spiders"]) == 1.0


def test_the_workspace_braces_before_replying(tmp_path):
    from Executive_Drive.Workspace.appraisal import Appraisal
    from Executive_Drive.Workspace.workspace import GlobalWorkspace
    from Memory_Drive.GraphMemory import GraphMemory

    class FakeLLM:
        def __init__(self, affect):
            self.affect, self.valence_at_reply = affect, None

        def ask(self, prompt, system=None, **kw):
            self.valence_at_reply = self.affect.valence      # how it felt while answering
            return "ok"

    class FakeAppraiser:
        def appraise(self, user_text, recalled, history, surprise=None):
            return Appraisal(concepts=["football"], sentiment=0.3)

    affect = AffectiveState()
    llm = FakeLLM(affect)
    av = AversionMemory()
    av.observe(["football"], sentiment=-0.9)
    notes = []
    ws = GlobalWorkspace(llm=llm, memory=GraphMemory(str(tmp_path / "m.sqlite")), affect=affect,
                         appraiser=FakeAppraiser(), aversion=av, narrate=lambda k, t: notes.append(t))
    before = affect.valence
    ws.process("let's talk about football")
    assert llm.valence_at_reply < before                    # wary before the reply, not after
    assert any("wary about football" in t for t in notes)
    assert av.fear(["football"]) == 0.5                      # and this safe return weakened it


def test_a_faded_fear_is_remembered_as_zero(tmp_path):
    p = str(tmp_path / "av.json")
    a = AversionMemory(p)
    a.observe(["football"], sentiment=-0.9)
    for _ in range(4):
        a.observe(["football"], sentiment=0.5)
    assert "football" not in a.marks and "football" in a.ever
    a.save()
    assert "football" in AversionMemory.load(p).ever

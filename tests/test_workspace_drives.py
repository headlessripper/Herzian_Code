import pytest

from Memory_Drive.GraphMemory import GraphMemory
from Executive_Drive.Workspace.workspace import GlobalWorkspace
from Motivation_Drive.Drives.drives import DriveSystem


class FakeLLM:
    def __init__(self, reply="ok"):
        self.reply = reply
        self.calls = []
    def ask(self, prompt, system=None, **kw):
        self.calls.append((prompt, system))
        return self.reply


def test_wants_not_injected_into_reply_prompt(tmp_path):
    mem = GraphMemory(str(tmp_path / "m.sqlite"))
    d = DriveSystem()
    d._levels.update({"curiosity": 0.95, "boredom": 0.0, "social": 0.0})
    assert d.wants()  # sanity: the drive actually has something to say
    llm = FakeLLM()
    ws = GlobalWorkspace(llm=llm, memory=mem, drives=d)
    ws._respond("tell me something", recalled=[])
    prompt, system = llm.calls[-1]
    assert d.wants() not in prompt
    assert d.wants() not in (system or "")


def test_no_drives_matches_phase2(tmp_path):
    mem = GraphMemory(str(tmp_path / "m.sqlite"))
    ws = GlobalWorkspace(llm=FakeLLM("hi"), memory=mem)  # no drives/simulator
    assert ws.process("hello there friend") == "hi"


def test_high_arousal_triggers_consequence_check(tmp_path):
    mem = GraphMemory(str(tmp_path / "m.sqlite"))
    notes = []

    class FakeAffect:
        # "distressed" is the negative high-arousal region the affect grid actually
        # emits; it must open the "think before you speak" moment.
        def emotion(self): return "distressed"
        def update(self, **k): return "distressed"

    class FakeSim:
        def __init__(self): self.called = False
        def consequence_check(self, user_text, draft_reply, llm):
            self.called = True
            return "this could sting"

    sim = FakeSim()
    ws = GlobalWorkspace(llm=FakeLLM("a blunt reply"), memory=mem, affect=FakeAffect(),
                         simulator=sim, narrate=lambda kind, text: notes.append((kind, text)))
    ws.process("you are wrong")
    assert sim.called                                  # imagination ran on a charged turn
    assert any("sting" in t for _, t in notes)         # and surfaced to the inner monologue


def test_calm_turn_skips_consequence_check(tmp_path):
    mem = GraphMemory(str(tmp_path / "m.sqlite"))

    class FakeAffect:
        def emotion(self): return "calm"               # low arousal -> no check
        def update(self, **k): return "calm"

    class FakeSim:
        def __init__(self): self.called = False
        def consequence_check(self, *a, **k): self.called = True; return "x"

    sim = FakeSim()
    ws = GlobalWorkspace(llm=FakeLLM("ok"), memory=mem, affect=FakeAffect(), simulator=sim)
    ws.process("nice weather today")
    assert sim.called is False                          # no cost on ordinary turns


def _consequence_check_fires(tmp_path, feeling):
    """Run one turn with affect pinned to `feeling`; report whether the simulator's
    consequence_check ran. Uses a per-feeling store so parametrized cases don't clash."""
    mem = GraphMemory(str(tmp_path / f"m-{feeling}.sqlite"))

    class FixedAffect:
        def emotion(self): return feeling
        def update(self, **k): return feeling

    class SpySim:
        def __init__(self): self.called = False
        def consequence_check(self, user_text, draft_reply, llm):
            self.called = True
            return "imagined how that lands"

    sim = SpySim()
    ws = GlobalWorkspace(llm=FakeLLM("a reply"), memory=mem, affect=FixedAffect(),
                         simulator=sim)
    ws.process("you are wrong about that")
    return sim.called


# The affect grid's activating (high-arousal) regions vs. its calm/neutral ones.
# Only the activating feelings should open the "think before you speak" moment.
@pytest.mark.parametrize("feeling,expected", [
    ("excited", True),
    ("alert", True),
    ("distressed", True),
    ("calm", False),
    ("neutral", False),
])
def test_consequence_check_gate_tracks_activating_affect(tmp_path, feeling, expected):
    assert _consequence_check_fires(tmp_path, feeling) is expected


def test_novel_turn_appends_same_turn_curiosity_followup(tmp_path):
    import random
    from Motivation_Drive.Drives.drives import DriveSystem
    mem = GraphMemory(str(tmp_path / "m.sqlite"))  # empty -> nothing recalled -> high novelty -> spark
    d = DriveSystem(rng=random.Random(0))
    llm = FakeLLM("main reply")
    ws = GlobalWorkspace(llm=llm, memory=mem, drives=d)
    out = ws.process("tell me about black holes")
    assert len(llm.calls) >= 2          # one call for the reply, one for the wondering
    assert d._spark_subject is None     # the reflex consumed the spark this same turn
    assert out.count("main reply") >= 1


def test_self_initiate_does_not_record_seed_as_user(tmp_path):
    mem = GraphMemory(str(tmp_path / "m.sqlite"))
    ws = GlobalWorkspace(llm=FakeLLM("I've been wondering about the tides."), memory=mem)
    line = ws.self_initiate("Re-engage warmly after the silence.")
    assert line == "I've been wondering about the tides."
    ctx = ws.working.as_context()
    assert "Re-engage warmly" not in ctx          # the seed is NOT a user turn
    assert "Alpha: I've been wondering" in ctx     # only Alpha's line is recorded

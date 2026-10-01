import time

from Emotion_Drive.Arousal.volatility import HIGH, VolatilityMonitor
from Self_Drive.SelfModel.user_model import UserModel


def test_steady_surprise_stays_calm_and_a_jump_raises_volatility():
    v = VolatilityMonitor()
    for s in [0.30, 0.35, 0.28, 0.33, 0.31, 0.36, 0.29, 0.32, 0.34, 0.30]:
        v.update(s)
    assert v.level < 0.1 and not v.high
    for s in [0.95, 0.97, 0.93]:
        v.update(s)
    assert v.high and v.risen_at is not None
    for _ in range(15):
        v.update(0.32)
    assert v.level < HIGH


def test_ordinary_variation_never_trips_it():
    import random
    rng, v = random.Random(0), VolatilityMonitor()
    for _ in range(200):
        v.update(0.4 + rng.uniform(-0.15, 0.15))
    assert not v.high


def test_it_survives_a_restart(tmp_path):
    p = str(tmp_path / "vol.json")
    v = VolatilityMonitor(p)
    for s in [0.3] * 8 + [0.95] * 3:
        v.update(s)
    v.save()
    w = VolatilityMonitor.load(p)
    assert abs(w.level - v.level) < 1e-9 and w.risen_at == v.risen_at


def test_the_model_of_you_is_held_loosely_when_things_changed():
    um = UserModel()
    t0 = time.time() - 100
    um._add("name", "Chidi", now=t0)
    um._add("name", "Chidi", now=t0 + 1)                     # confirmed
    um._add("fact", "teaches maths", now=t0 + 2)
    assert "Chidi" in um.summary()
    loose = um.summary(uncertain=True, changed_at=t0 + 50)
    assert "Chidi" not in loose and "teaches maths" in loose
    assert loose.splitlines()[0] != um.summary().splitlines()[0]  # a different, cautious header
    um._add("name", "Chidi", now=t0 + 60)                    # heard again since the change
    assert "Chidi" in um.summary(uncertain=True, changed_at=t0 + 50)


def test_a_broken_belief_jolts_volatility_at_once():
    v = VolatilityMonitor()
    assert v.jolt(0.9) >= HIGH and v.risen_at is not None    # no warm-up: the belief was explicit


def test_the_appraisal_reports_a_contradiction_only_against_known_beliefs():
    from Executive_Drive.Workspace.appraisal import Appraiser

    class FakeLLM:
        def __init__(self):
            self.prompts = []

        def json(self, prompt, **kw):
            self.prompts.append(prompt)
            return {"intent": "self_disclosure", "concepts": ["name"], "sentiment": 0.3, "contradicts": 0.9}

    llm = FakeLLM()
    a = Appraiser(llm, embedder=None)
    hit = a.appraise("im not that guy, names tunde", [], "", known="- name is Chidi")
    assert hit.contradicts == 0.9 and "name is Chidi" in llm.prompts[-1]
    assert a.appraise("hello", [], "").contradicts == 0.0      # nothing believed, nothing broken


def test_the_workspace_holds_its_picture_loosely_after_a_broken_belief(tmp_path):
    from Executive_Drive.Workspace.appraisal import Appraisal
    from Executive_Drive.Workspace.workspace import GlobalWorkspace
    from Memory_Drive.GraphMemory import GraphMemory

    class FakeLLM:
        def __init__(self):
            self.systems = []

        def ask(self, prompt, system=None, **kw):
            self.systems.append((prompt, system))
            return "ok"

    class FakeAppraiser:
        def appraise(self, user_text, recalled, history, surprise=None, known=""):
            return Appraisal(concepts=["name"], contradicts=0.9 if known else 0.0)

    um = UserModel()
    um._add("fact", "name is Chidi")
    vol, llm = VolatilityMonitor(), FakeLLM()
    ws = GlobalWorkspace(llm=llm, memory=GraphMemory(str(tmp_path / "m.sqlite")), user_model=um,
                         appraiser=FakeAppraiser(), volatility=vol)
    ws.process("im not that guy, names tunde")
    assert vol.high
    from Core.system_msg import msg
    assert any(msg("self/user_model_uncertain") in (p + (s or "")) for p, s in llm.systems)

from Memory_Drive.GraphMemory import GraphMemory
from Executive_Drive.Workspace.workspace import GlobalWorkspace
from Self_Drive.SelfModel.self_model import SelfModel
from Self_Drive.SelfModel.user_model import UserModel


class FakeLLM:
    def __init__(self, reply="ok"):
        self.reply = reply
        self.calls = []
    def ask(self, prompt, system=None, **kw):
        self.calls.append((prompt, system))
        return self.reply


def test_low_confidence_adds_hedging_hint_to_system_prompt(tmp_path):
    mem = GraphMemory(str(tmp_path / "m.sqlite"))  # empty -> nothing recalled -> low
    llm = FakeLLM()
    ws = GlobalWorkspace(llm=llm, memory=mem, self_model=SelfModel())
    ws.process("some brand new topic never seen")
    # _reflect's gist call (system=None) may run after the reply call, so locate
    # the reply call by its non-None system rather than assuming it's calls[-1].
    reply_calls = [c for c in llm.calls if c[1]]
    assert reply_calls, "no LLM call carried a system prompt"
    system = reply_calls[-1][1] or ""
    assert "unsure" in system.lower() or "guessing" in system.lower()


def test_user_model_is_updated_and_read(tmp_path):
    mem = GraphMemory(str(tmp_path / "m.sqlite"))
    um = UserModel()
    llm = FakeLLM()
    ws = GlobalWorkspace(llm=llm, memory=mem, user_model=um)
    # A single disclosure is remembered internally but not yet asserted (see the
    # confirmation gate: one stranger's "my name is X" must not brand every user).
    ws.process("my name is Nate")
    assert any(r["kind"] == "name" for r in um._facts)   # learned
    assert um.summary() == ""                             # but not yet surfaced
    # Once the user confirms the name, it is read back into the prompt.
    ws.process("yes my name is Nate")
    assert "Nate" in um.summary()
    ws.process("hello again")
    assert any("Nate" in c[0] for c in llm.calls)         # read back into the prompt


def test_no_faculties_matches_phase1(tmp_path):
    mem = GraphMemory(str(tmp_path / "m.sqlite"))
    ws = GlobalWorkspace(llm=FakeLLM("hi"), memory=mem)  # no self/user model
    assert ws.process("hello there friend") == "hi"      # unchanged behavior


def test_stale_single_mention_name_from_disk_never_reaches_the_prompt(tmp_path):
    """Regression for the 2026-09-02 identity bleed: a stranger's one-off test name
    ("Hi my name is Samuel...") persisted in alpha_user_model.json and got injected into
    every reply, which the weak model recited as the user's identity. A single, unconfirmed
    name must never reach the prompt at all on a fresh, unrelated question."""
    import json
    path = str(tmp_path / "alpha_user_model.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"facts": ["Hi my name is Samuel, nice to meet you how are you feeling today"],
                   "updated": 1788333350.0}, f)
    um = UserModel.load(path, ttl_seconds=1e12)  # keep it live so we test the gate, not decay
    mem = GraphMemory(str(tmp_path / "m.sqlite"))
    llm = FakeLLM()
    ws = GlobalWorkspace(llm=llm, memory=mem, user_model=um)

    ws._respond("why do heavier and lighter objects fall at the same rate?", recalled=[])

    assert not any("Samuel" in c[0] for c in llm.calls), "stale name leaked into the prompt"
    # and the assertive framing that made the weak model recite is gone everywhere
    assert not any("About the person you're talking with:" in c[0] for c in llm.calls)


def test_confirmed_name_from_disk_is_read_back_softly(tmp_path):
    """A name the user has confirmed (count>=2) is legitimately theirs, so it IS available
    to the mind but only ever inside the soft, don't-recite framing."""
    import json
    path = str(tmp_path / "alpha_user_model.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"facts": [{"text": "Nate", "kind": "name", "ts": 1788333350.0, "count": 3}],
                   "updated": 1788333350.0}, f)
    um = UserModel.load(path, ttl_seconds=1e12)
    mem = GraphMemory(str(tmp_path / "m.sqlite"))
    llm = FakeLLM()
    ws = GlobalWorkspace(llm=llm, memory=mem, user_model=um)

    ws._respond("what's my name?", recalled=[])

    # A1: the user-model summary now rides in a system-side context note, not the body.
    call = next((c for c in llm.calls if "Nate" in (c[1] or "")), None)
    assert call is not None, "confirmed name never reached the prompt"
    assert "their name is Nate" in call[1]
    assert "never recite" in call[1]

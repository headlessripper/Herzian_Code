from GraphMemory import GraphMemory
from Cognition.workspace import GlobalWorkspace
from Cognition.self_model import SelfModel
from Cognition.user_model import UserModel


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
    ws.process("my name is Nate")
    assert "Nate" in um.summary()                 # learned
    ws.process("hello again")
    assert "Nate" in (llm.calls[-1][0])            # read back into the prompt


def test_no_faculties_matches_phase1(tmp_path):
    mem = GraphMemory(str(tmp_path / "m.sqlite"))
    ws = GlobalWorkspace(llm=FakeLLM("hi"), memory=mem)  # no self/user model
    assert ws.process("hello there friend") == "hi"      # unchanged behavior

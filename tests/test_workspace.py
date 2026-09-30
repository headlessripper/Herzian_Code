from Memory_Drive.GraphMemory import GraphMemory
from Executive_Drive.Workspace.workspace import GlobalWorkspace
from Memory_Drive.Working.salience import Salience


class FakeLLM:
    def __init__(self, reply="I hear you."):
        self.reply = reply
        self.calls = []

    def ask(self, prompt, system=None, **kw):
        self.calls.append((prompt, system))
        return self.reply


class BoomLLM:
    def ask(self, *a, **k):
        raise RuntimeError("model exploded")


class AlwaysGate:
    def assess(self, *a, **k):
        return Salience(True, "test-forced", 1.0)


class NeverGate:
    def assess(self, *a, **k):
        return Salience(False, "test-forced", 0.0)


def test_process_returns_reply_and_updates_working_memory(tmp_path):
    mem = GraphMemory(str(tmp_path / "m.sqlite"))
    ws = GlobalWorkspace(llm=FakeLLM("hello Nate"), memory=mem)
    reply = ws.process("my name is Nate")
    assert reply == "hello Nate"
    ctx = ws.working.as_context()
    assert "User: my name is Nate" in ctx
    assert "Alpha: hello Nate" in ctx


def test_history_is_fed_to_the_llm(tmp_path):
    mem = GraphMemory(str(tmp_path / "m.sqlite"))
    llm = FakeLLM("ok")
    ws = GlobalWorkspace(llm=llm, memory=mem)
    ws.process("first message here")
    ws.process("second message here")
    # the second call's prompt should contain the first exchange (working memory)
    last_prompt = llm.calls[-1][0]
    assert "first message here" in last_prompt


def test_salient_turn_is_encoded(tmp_path):
    mem = GraphMemory(str(tmp_path / "m.sqlite"))
    ws = GlobalWorkspace(llm=FakeLLM(), memory=mem, salience=AlwaysGate())
    ws.process("anything meaningful here")
    assert mem.stats()["observations"] >= 1


def test_trivial_turn_not_encoded(tmp_path):
    mem = GraphMemory(str(tmp_path / "m.sqlite"))
    ws = GlobalWorkspace(llm=FakeLLM(), memory=mem, salience=NeverGate())
    ws.process("anything meaningful here")
    assert mem.stats()["observations"] == 0


def test_llm_failure_still_returns_a_string(tmp_path):
    mem = GraphMemory(str(tmp_path / "m.sqlite"))
    ws = GlobalWorkspace(llm=BoomLLM(), memory=mem)
    reply = ws.process("hello there my friend")
    assert isinstance(reply, str) and reply


def test_llm_failure_sentinel_not_kept_in_memory(tmp_path):
    mem = GraphMemory(str(tmp_path / "m.sqlite"))
    ws = GlobalWorkspace(llm=BoomLLM(), memory=mem)
    reply = ws.process("hello there my friend")
    assert isinstance(reply, str) and reply
    ctx = ws.working.as_context()
    assert "User: hello there my friend" in ctx
    assert "Alpha:" not in ctx
    assert mem.stats()["observations"] == 0


def test_empty_input_returns_empty(tmp_path):
    mem = GraphMemory(str(tmp_path / "m.sqlite"))
    ws = GlobalWorkspace(llm=FakeLLM(), memory=mem)
    assert ws.process("   ") == ""


def test_recalled_bullets_are_deduped(tmp_path):
    mem = GraphMemory(str(tmp_path / "m.sqlite"))
    mem.remember("nate loves cognitive science", mentions=["nate", "cognitive", "science"])
    llm = FakeLLM("ok")
    ws = GlobalWorkspace(llm=llm, memory=mem)
    ws.process("tell me about nate and cognitive science")
    prompt = llm.calls[-1][0]
    assert prompt.count("nate loves cognitive science") <= 1

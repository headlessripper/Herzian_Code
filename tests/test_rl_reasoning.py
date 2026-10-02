from Memory_Drive.GraphMemory.graph_memory import GraphMemory
from Memory_Drive.Procedural.procedural import ProceduralMemory
from Executive_Drive.Workspace.workspace import GlobalWorkspace


def _mem(tmp_path):
    return GraphMemory(str(tmp_path / "m.sqlite"))


class FakeLLM:
    def ask(self, prompt, system=None, **kw): return "1. a\n2. b"
    def ask_stream(self, prompt, system=None, on_token=None, **kw):
        if on_token: on_token("ok")
        return "ok"


def test_bucket_labels(tmp_path):
    ws = GlobalWorkspace(llm=FakeLLM(), memory=_mem(tmp_path))
    assert ws._situation_bucket("why is the sky blue") == "cue:why"
    assert ws._situation_bucket("tell me your plans for today") == "plain"
    assert ws._situation_bucket("is that so?") == "long_q"


def test_should_reason_defaults_to_heuristic_without_policy(tmp_path):
    ws = GlobalWorkspace(llm=FakeLLM(), memory=_mem(tmp_path))     # reasoning_policy=None
    assert ws._should_reason("why is the sky blue")[0] is True    # heuristic True
    assert ws._should_reason("tell me your plans today")[0] is False  # heuristic False


def test_learned_reason_arm_overrides_heuristic(tmp_path):
    mem = _mem(tmp_path)
    pol = ProceduralMemory(mem, relation="reasoning")
    ws = GlobalWorkspace(llm=FakeLLM(), memory=mem, reasoning_policy=pol)
    # a 'plain' turn the heuristic would NOT reason on:
    assert ws._should_reason("tell me your plans today")[0] is False
    for _ in range(5):
        pol.reinforce("plain", "reason", 0.8)      # learn that reasoning pays off here
    decision, bucket = ws._should_reason("tell me your plans today")
    assert bucket == "plain" and decision is True  # learned arm now overrides the heuristic


def test_reflect_reinforces_the_chosen_arm(tmp_path):
    mem = _mem(tmp_path)
    calls = []
    class CapturePolicy:
        def bias(self, s, a): return 0.0
        def reinforce(self, s, a, r): calls.append((s, a, r))
    ws = GlobalWorkspace(llm=FakeLLM(), memory=mem, reasoning_policy=CapturePolicy())
    # a gated turn: _respond will choose an arm and stash it; positive-sentiment user text -> reward>0
    ws._respond("why is this so good and great", recalled=[], confidence=None)
    ws._reflect("why is this so good and great", "ok", recalled=[], cues=[])
    assert not calls                     # the reply's outcome is the user's NEXT message
    ws._reflect("that was great, thank you", "glad", recalled=[], cues=[])
    assert calls and calls[-1][0] == "cue:why" and calls[-1][1] == "reason" and calls[-1][2] > 0

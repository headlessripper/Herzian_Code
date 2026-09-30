from Memory_Drive.GraphMemory.graph_memory import GraphMemory
from Memory_Drive.GraphMemory.embeddings import HashingEmbedder
from Executive_Drive.Workspace.workspace import GlobalWorkspace


def _mem(tmp_path):
    return GraphMemory(str(tmp_path / "m.sqlite"), embedder=HashingEmbedder(dim=64))


class ReasonLLM:
    def __init__(self, steps="1. Light hits the air.\n2. Blue scatters most.", answer="ok"):
        self.steps, self.answer = steps, answer
        self.ask_prompts, self.stream_prompts, self.stream_systems = [], [], []
    def ask(self, prompt, system=None, **kw):
        self.ask_prompts.append(prompt)
        return self.steps
    def ask_stream(self, prompt, system=None, on_token=None, **kw):
        self.stream_prompts.append(prompt)
        self.stream_systems.append(system)
        if on_token:
            on_token(self.answer)
        return self.answer


def test_needs_reasoning_fires_on_reasoning_cues(tmp_path):
    ws = GlobalWorkspace(llm=ReasonLLM(), memory=_mem(tmp_path))
    for t in ["why does the sky look blue",
              "how do i solve this equation",
              "compare a car and a train",
              "if it rains tomorrow should i drive or take the bus and why"]:
        assert ws._needs_reasoning(t) is True, t


def test_needs_reasoning_skips_greetings_and_small_talk(tmp_path):
    ws = GlobalWorkspace(llm=ReasonLLM(), memory=_mem(tmp_path))
    for t in ["hi", "thanks a lot", "hello there friend", "show me the list"]:
        assert ws._needs_reasoning(t) is False, t


def test_reason_returns_parsed_capped_steps(tmp_path):
    llm = ReasonLLM(steps="1. First point\n- Second point\n\n3) Third\n4. F\n5. Fifth\n6. Sixth")
    ws = GlobalWorkspace(llm=llm, memory=_mem(tmp_path))
    steps = ws._reason("why is that", recalled=[], history="")
    assert steps == ["First point", "Second point", "Third", "F", "Fifth"]   # stripped, capped at 5


def test_reason_fails_soft_to_empty(tmp_path):
    class Boom(ReasonLLM):
        def ask(self, *a, **k):
            raise RuntimeError("llm down")
    ws = GlobalWorkspace(llm=Boom(), memory=_mem(tmp_path))
    assert ws._reason("why is that", recalled=[], history="") == []


def test_respond_reasons_then_answers_on_a_gated_turn(tmp_path):
    llm = ReasonLLM(steps="1. Light hits the air.\n2. Blue scatters most.", answer="Because blue scatters.")
    thoughts = []
    ws = GlobalWorkspace(llm=llm, memory=_mem(tmp_path),
                         narrate=lambda kind, text: thoughts.append((kind, text)))
    reply = ws._respond("why does the sky look blue", recalled=[], confidence=None)
    assert ("thought", "Light hits the air.") in thoughts
    assert ("thought", "Blue scatters most.") in thoughts
    assert reply == "Because blue scatters."
    # A1: reasoning now travels as a system-side context note, not stuffed into the
    # user body so it shows up in the system string passed alongside the answer call.
    assert "reasoning so far" in (llm.stream_systems[-1] or "").lower()
    assert len(llm.ask_prompts) == 1          # exactly one reasoning pass


def test_respond_skips_reasoning_on_a_non_gated_turn(tmp_path):
    llm = ReasonLLM(answer="hey")
    thoughts = []
    ws = GlobalWorkspace(llm=llm, memory=_mem(tmp_path),
                         narrate=lambda kind, text: thoughts.append((kind, text)))
    reply = ws._respond("hello there friend", recalled=[], confidence=None)
    assert reply == "hey"
    assert llm.ask_prompts == []              # no reasoning pass
    assert not any("Light hits" in t for _, t in thoughts)   # no reasoning thoughts
    assert "reasoning so far" not in (llm.stream_prompts[-1].lower() if llm.stream_prompts else "")


def test_respond_fails_soft_when_reasoning_raises(tmp_path):
    class Boom(ReasonLLM):
        def ask(self, *a, **k):
            raise RuntimeError("down")
    llm = Boom(answer="still answered")
    thoughts = []
    ws = GlobalWorkspace(llm=llm, memory=_mem(tmp_path),
                         narrate=lambda kind, text: thoughts.append((kind, text)))
    reply = ws._respond("why would that ever happen", recalled=[], confidence=None)
    assert reply == "still answered"          # answer pass still runs
    assert "reasoning so far" not in llm.stream_prompts[-1].lower()   # no reasoning context added

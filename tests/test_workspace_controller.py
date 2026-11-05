from Memory_Drive.GraphMemory.graph_memory import GraphMemory
from Memory_Drive.GraphMemory.embeddings import HashingEmbedder
from Executive_Drive.Workspace.workspace import GlobalWorkspace
from Memory_Drive.Episodic.episodic import EpisodicMemory


class FakeLLM:
    def __init__(self):
        self.last_prompt = None
        self.last_system = None
    def ask(self, prompt, system=None, max_tokens=200, temperature=0.7):
        self.last_prompt = prompt
        self.last_system = system
        return "ok"


class FakeController:
    def __init__(self, texts):
        self.texts = texts
        self.called_with = None
    def retrieve_texts(self, cue, k=5, now=None):
        self.called_with = cue
        return list(self.texts)


class FakeAffect:
    valence = 0.5
    arousal = 0.4
    def emotion(self):
        return "pleased"
    def update(self, surprise, rpe):
        return "pleased"


class _Sal:
    worth_encoding = True
    reason = "test-forced"


class FakeSalience:
    """Forces encoding so the test is about the emotion pass-through, not heuristics."""
    def assess(self, user_text, recalled, feeling=None, surprise=None):
        return _Sal()


def test_process_uses_controller_when_present(tmp_path):
    mem = GraphMemory(path=str(tmp_path / "g.sqlite"), embedder=HashingEmbedder(dim=64))
    llm = FakeLLM()
    ctrl = FakeController(["MEM-FROM-CONTROLLER"])
    ws = GlobalWorkspace(llm=llm, memory=mem, controller=ctrl)
    ws.process("tell me about the garden we planted")
    assert ctrl.called_with == "tell me about the garden we planted"
    # A1: recalled memory now rides in a system-side context note, not the user body.
    assert "MEM-FROM-CONTROLLER" in (llm.last_system or "")
    mem.close()


def test_process_falls_back_to_old_path_when_controller_none(tmp_path):
    mem = GraphMemory(path=str(tmp_path / "g.sqlite"), embedder=HashingEmbedder(dim=64))
    mem.remember("the sky is blue today", mentions=["sky"])
    llm = FakeLLM()
    ws = GlobalWorkspace(llm=llm, memory=mem, controller=None)
    ws.process("tell me about the sky")
    # old two-path recall surfaced the stored memory into the prompt (now a system note)
    assert "sky is blue" in (llm.last_system or "")
    mem.close()


def test_reflect_passes_affect_emotion_to_encode(tmp_path):
    mem = GraphMemory(path=str(tmp_path / "g.sqlite"), embedder=HashingEmbedder(dim=64))
    epi = EpisodicMemory(mem)
    ws = GlobalWorkspace(llm=FakeLLM(), memory=mem, affect=FakeAffect(),
                         episodic=epi, salience=FakeSalience())
    ws._reflect("remember my cat is named Zed", "noted", ["cat", "Zed"], ["cat", "Zed"])
    rows = [o for o in mem.storage.observations_with_meta() if o.valence is not None]
    assert rows, "an episode should have been encoded with a felt state"
    assert abs(rows[0].valence - 0.5) < 1e-6 and abs(rows[0].arousal - 0.4) < 1e-6
    mem.close()

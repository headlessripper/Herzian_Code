"""Live tests that actually load Alpha.gguf. Skipped automatically when
llama_cpp isn't installed or the model file isn't present, so the suite still
runs anywhere. The model loads once per module for speed."""

import pytest

from Language_Drive.LLMRunner.config import find_model

llama_cpp = pytest.importorskip("llama_cpp")
if find_model() is None:
    pytest.skip("Alpha.gguf not found", allow_module_level=True)

from Executive_Drive.CognitiveLoop.action import Effector
from Executive_Drive.CognitiveLoop.loop import CognitiveLoop
from Executive_Drive.CognitiveLoop.types import ActionResult, Observation
from Memory_Drive.GraphMemory import GraphMemory
from Memory_Drive.GraphMemory.embeddings import HashingEmbedder
from Language_Drive.LLMRunner import LLMExtractor, LLMReasoner, LocalLLM


@pytest.fixture(scope="module")
def llm():
    return LocalLLM(n_ctx=2048)


def test_ask_returns_text(llm):
    out = llm.ask("Reply with the single word: ready", max_tokens=10)
    assert isinstance(out, str) and len(out) > 0


def test_json_returns_structure(llm):
    data = llm.json(
        'Return a JSON array of the two animals in: "the cat chased the dog".',
        system="Return only a JSON array of lowercase strings.",
        max_tokens=48,
    )
    assert isinstance(data, list)


def test_extractor_populates_graph(llm, tmp_path):
    memory = GraphMemory(str(tmp_path / "m.sqlite"), embedder=HashingEmbedder(dim=512))
    ex = LLMExtractor(llm)
    ex.attach_to(memory)
    memory.remember("Nate is building Alpha, an AI assistant.")
    # The extractor should have produced at least one concept node.
    assert memory.stats()["entities"] >= 1
    memory.close()


def test_reasoner_picks_a_valid_action(llm, tmp_path):
    memory = GraphMemory(str(tmp_path / "m.sqlite"), embedder=HashingEmbedder(dim=512))
    eff = Effector()
    eff.register("open_notepad", lambda obs: ActionResult(outcome="opened"))
    eff.register("do_nothing", lambda obs: ActionResult(outcome="idle"))
    loop = CognitiveLoop(memory, eff, reasoner=LLMReasoner(llm))
    cycle = loop.tick(Observation(situation="user asked to open notepad"))
    assert cycle.decision.action in ("open_notepad", "do_nothing")
    memory.close()

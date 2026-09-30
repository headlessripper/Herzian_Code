"""A sandboxed Brain: state redirected, no background threads, organs ablatable,
consolidation callable once. Uses a fake cortex so no model loads."""
import threading

import pytest

from Core import Alpha, telemetry


class FakeLLM:
    model_id = "fake.gguf"

    def ask(self, prompt, system=None, **kw):
        return "okay"

    def chat(self, messages, **kw):
        return "okay"

    def chat_stream(self, messages, on_token=None, on_think=None, **kw):
        if on_token:
            on_token("okay")
        return "okay"

    def json(self, prompt, system=None, **kw):
        return {}


@pytest.fixture
def sandbox(monkeypatch, tmp_path):
    monkeypatch.setenv("ALPHA_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setattr(Alpha, "_LOCAL_LLM", FakeLLM())
    yield tmp_path / "state"
    telemetry.configure(None)


def _brain_loops(brain):
    """Threads running one of this Brain's own loops (the embedder's tqdm monitor
    and the like are not ours)."""
    return [t for t in threading.enumerate()
            if getattr(getattr(t, "_target", None), "__self__", None) is brain]


def test_sandbox_brain_writes_only_to_the_sandbox(sandbox):
    b = Alpha.Brain(background=False)
    assert _brain_loops(b) == []                        # no daemon loops started
    assert b.think_and_reply("my surname is Okafor") == "okay"
    assert (sandbox / "alpha_graph_memory.sqlite").exists()
    assert telemetry.configured_path() == str(sandbox / "telemetry.sqlite")
    assert len(telemetry.read("turn")) == 1
    stats = b.consolidate_once(skip={"autobiography", "generalize", "dream"})
    assert "decayed_links" in stats and "merged" in stats
    assert telemetry.read("consolidation")[-1]["skipped"] == ["autobiography", "dream", "generalize"]
    b._shutdown_memory()


def test_ablations_take_the_none_seams(sandbox):
    b = Alpha.Brain(background=False,
                    ablate={"appraiser", "predictor", "affect", "graph_recall"})
    ws = b.workspace
    assert ws.appraiser is None and ws.thresholds is None
    assert ws.predictor is None and ws.affect is None
    assert ws._recall_concepts("anything") == []
    assert ws.controller.retrieve_texts("anything") == []
    b._shutdown_memory()


def test_unknown_ablation_and_pass_are_rejected(sandbox):
    with pytest.raises(ValueError):
        Alpha.Brain(background=False, ablate={"soul"})
    b = Alpha.Brain(background=False)
    with pytest.raises(ValueError):
        b.consolidate_once(skip={"nap"})
    b._shutdown_memory()

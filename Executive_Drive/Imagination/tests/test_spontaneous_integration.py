"""Heavy, opt-in: a real-model dream connecting two distant concepts.
Run with: .venv/Scripts/python.exe -m pytest -m integration Cognition/tests/test_spontaneous_integration.py -v
Deselected by default via pytest.ini."""

import random
import pytest

pytestmark = pytest.mark.integration


def test_real_dream(tmp_path):
    import llama_cpp  # noqa: F401
    from Memory_Drive.GraphMemory import GraphMemory
    from Executive_Drive.Imagination.wandering import Wanderer
    from Language_Drive.LLMRunner import LocalLLM

    mem = GraphMemory(str(tmp_path / "m.sqlite"))
    mem.remember("the ocean is deep and old", mentions=["ocean"])
    mem.remember("a violin in an empty room", mentions=["violin"])
    w = Wanderer(mem, rng=random.Random(0))
    dream = w.wander(LocalLLM())
    assert dream is not None and dream.text.strip()
    w.integrate(dream)
    assert mem.edge_strength(dream.a, dream.b, "wondered") > 0.0

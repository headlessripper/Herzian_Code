"""Heavy, opt-in: real-model episodic->semantic generalization.
Run with: .venv/Scripts/python.exe -m pytest -m integration Cognition/tests/test_deep_memory_integration.py -v
Deselected by default via pytest.ini."""

import pytest

pytestmark = pytest.mark.integration


def test_real_generalization(tmp_path):
    import llama_cpp  # noqa: F401
    from Language_Drive.LLMRunner import LocalLLM

    llm = LocalLLM()
    recent = "\n".join([
        "- [user] I keep reading about black holes | [alpha] fascinating",
        "- [user] tell me more about event horizons | [alpha] sure",
        "- [user] what happens at the singularity | [alpha] here's the idea",
    ])
    facts = llm.ask(
        "From these recent moments, state at most two durable, general facts about the "
        "user or the world worth remembering long-term. One per line, no preamble.\n\n" + recent)
    assert isinstance(facts, str) and facts.strip()

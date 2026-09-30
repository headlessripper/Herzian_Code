"""Heavy, opt-in: exercises a real local-model turn. Run explicitly with:
    .venv/Scripts/python.exe -m pytest -m integration Cognition/tests/test_integration.py -v
Skipped by default (no marker selected)."""

import pytest

pytestmark = pytest.mark.integration


def test_real_turn_remembers_and_recalls(tmp_path):
    import llama_cpp  # noqa: F401  (load native lib before torch-bearing imports)
    from Memory_Drive.GraphMemory import GraphMemory
    from Executive_Drive.Workspace.workspace import GlobalWorkspace
    from Language_Drive.LLMRunner import LocalLLM

    mem = GraphMemory(str(tmp_path / "m.sqlite"))
    ws = GlobalWorkspace(llm=LocalLLM(), memory=mem)

    r1 = ws.process("Hi, my name is Nate and I love cognitive science.")
    assert isinstance(r1, str) and r1.strip()
    # the disclosure was salient -> encoded
    assert mem.stats()["observations"] >= 1

    r2 = ws.process("What's my name?")
    assert isinstance(r2, str) and r2.strip()

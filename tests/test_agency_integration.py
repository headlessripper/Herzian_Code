"""Heavy, opt-in: a real-model self-initiated line from a drive impulse.
Run with: .venv/Scripts/python.exe -m pytest -m integration Cognition/tests/test_agency_integration.py -v
Deselected by default via pytest.ini."""

import pytest

pytestmark = pytest.mark.integration


def test_real_self_initiated_line(tmp_path):
    import llama_cpp  # noqa: F401
    from Memory_Drive.GraphMemory import GraphMemory
    from Executive_Drive.Workspace.workspace import GlobalWorkspace
    from Motivation_Drive.Drives.drives import DriveSystem
    from Language_Drive.LLMRunner import LocalLLM

    mem = GraphMemory(str(tmp_path / "m.sqlite"))
    d = DriveSystem()
    d._levels["curiosity"] = 1.0
    ws = GlobalWorkspace(llm=LocalLLM(), memory=mem, drives=d)
    imp = d.impulse(now=0.0)
    assert imp is not None
    line = ws.process(imp.seed)
    assert isinstance(line, str) and line.strip()

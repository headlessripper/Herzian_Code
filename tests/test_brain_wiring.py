"""Verifies Brain routes conversation through the workspace, without booting the
GUI/audio. We build a minimal stand-in Brain-like object is overkill; instead we
assert the wiring helper builds a workspace from real components."""

import os
from Core import Alpha


def test_build_workspace_from_components(tmp_path):
    # A GraphMemory-backed workspace can be constructed the way Brain does it,
    # with a fake llm, and processes a turn end to end.
    from Memory_Drive.GraphMemory import GraphMemory
    from Executive_Drive.Workspace.workspace import GlobalWorkspace

    mem = GraphMemory(str(tmp_path / "m.sqlite"))

    class FakeLLM:
        def ask(self, prompt, system=None, **kw):
            return "hi Nate"

    ws = GlobalWorkspace(llm=FakeLLM(), memory=mem, affect=None,
                         identity=None, narrate=lambda k, t: None)
    assert ws.process("my name is Nate") == "hi Nate"
    mem.checkpoint()
    assert mem.stats()["observations"] >= 1

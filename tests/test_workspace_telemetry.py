"""The workspace records one telemetry row per turn and exposes what recall
surfaced -- the two hooks the Proving Ground reads."""
from Core import telemetry
from Executive_Drive.Workspace.workspace import GlobalWorkspace
from Memory_Drive.GraphMemory import GraphMemory


class FakeLLM:
    def ask(self, prompt, system=None, **kw):
        return "noted"


def _ws(tmp_path):
    mem = GraphMemory(str(tmp_path / "m.sqlite"))
    return GlobalWorkspace(llm=FakeLLM(), memory=mem, narrate=lambda k, t: None)


def test_turn_row_recorded_when_configured(tmp_path):
    telemetry.configure(str(tmp_path / "t.sqlite"))
    try:
        ws = _ws(tmp_path)
        ws.process("my bees live in Enugu")
        ws.process("where do my bees live?")
        rows = telemetry.read("turn")
        assert len(rows) == 2
        assert {"surprise", "recalled", "relevance", "useful"} <= set(rows[0])
    finally:
        telemetry.configure(None)


def test_no_row_and_no_error_when_unconfigured(tmp_path):
    telemetry.configure(None)
    ws = _ws(tmp_path)
    assert ws.process("hello there friend") == "noted"


def test_last_recalled_is_exposed(tmp_path):
    ws = _ws(tmp_path)
    ws.process("my bees live in Enugu")
    ws.process("tell me about my bees in Enugu")
    assert isinstance(ws._last_recalled, list)

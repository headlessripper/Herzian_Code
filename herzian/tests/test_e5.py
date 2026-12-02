"""E5's pipeline end to end with a scripted cortex: interrupt, then resume vs restart, scored by hidden tests."""
import json

from herzian.gym.families import make
from herzian.instruments.cortex import Cortex
from herzian.proof import long_session as E5

from .conftest import FakeInternal, emb, reply


class Worker(Cortex):
    """Looks around first; then writes the reference solution; then says done. Resumed jobs see their earlier
    tool calls and go straight to writing; restarted ones look around again."""

    def __init__(self, solution):
        super().__init__()
        self.solution = solution
        self.seed = None

    @property
    def model_id(self):
        return "worker"

    def chat(self, messages, tools=None, max_tokens=None, temperature=None):
        tool_results = [m for m in messages if m["role"] == "tool"]
        wrote = any("write_file" in json.dumps(m.get("tool_calls") or []) for m in messages if m["role"] == "assistant")
        if wrote:
            return reply("done")
        if not tool_results:
            return reply("", [("list_files", {})])
        (path, content), = self.solution.items()
        return reply("", [("write_file", {"path": path, "content": content})])


def test_e5_runs_both_contestants_from_the_interruption_and_reports(tmp_path, monkeypatch):
    monkeypatch.setattr(E5, "FAMILIES", "theme")
    seed = int(E5.SEED_BASE)
    task = make("theme", seed, "A")
    from herzian.gym.theme import correct_solution
    rows = E5.trial(0, Worker(correct_solution(task)), FakeInternal(), 1, str(tmp_path), embedder=emb())
    by = {r["contestant"]: r for r in rows}
    assert set(by) == {"resumed", "restarted"} and all(r["checkpoint"] for r in rows)
    assert not by["resumed"]["solved_before_interrupt"]
    assert by["resumed"]["solved"] and by["restarted"]["solved"]
    assert by["resumed"]["calls"] < by["restarted"]["calls"]          # resuming skips the look-around
    text = E5.render(rows)
    assert "Solved: resumed 1, restarted 1" in text and "McNemar" in text

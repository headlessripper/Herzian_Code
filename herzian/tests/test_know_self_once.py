"""Re-indexing the harness runs one at a time: asks made while it runs fold into a single later run, so a
session's steps never pile up hundreds of indexers that starve its own work."""
import threading
import time

from herzian.server.backend import Backend


def test_refresh_self_runs_one_at_a_time(tmp_path, monkeypatch):
    b = Backend(home=str(tmp_path))
    gate, runs, live, peak = threading.Event(), [], [0], [0]

    def slow():
        live[0] += 1
        peak[0] = max(peak[0], live[0])
        runs.append(1)
        gate.wait(5)
        live[0] -= 1
        return {}

    monkeypatch.setattr(b, "know_self", slow)
    for _ in range(200):
        b.refresh_self()
    gate.set()
    for _ in range(100):
        if not b._self_running:
            break
        time.sleep(0.02)
    assert peak[0] == 1 and len(runs) == 2 and not b._self_running
    assert sum(t.name == "know-self" for t in threading.enumerate()) == 0


def test_mcp_tools_does_not_reindex_when_nothing_started(tmp_path, monkeypatch):
    b = Backend(home=str(tmp_path))
    calls = []
    monkeypatch.setattr(b, "refresh_self", lambda: calls.append(1))
    for _ in range(5):
        b.mcp_tools()
    assert calls == []

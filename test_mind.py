"""Standalone tests for mind.py — the wired brain — with no GUI and no gguf.

Proves: persistent memory (no wipe), the loop drives real handlers via routing,
prediction error falls with repetition, the world model / value system learn, and
memory survives a fresh AlphaMind on the same file.
"""

import os
import tempfile

import pytest

from mind import AlphaMind


def build_mind(path):
    """A mind wired to a few toy 'capabilities' that record what they did."""
    calls = []
    mind = AlphaMind(memory_path=path, llm=None)
    mind.register("get_time", lambda c: (calls.append("time"), "told_time")[1],
                  keywords=["time"])
    mind.register("open_app",
                  lambda c: (calls.append(f"open:{c}"), "opened_app")[1],
                  patterns=[r"open\s+(.+)"])
    mind.register("fallback", lambda c: (calls.append(f"fb:{c}"), "unhandled")[1])
    mind.build()
    return mind, calls


def test_router_drives_real_handlers():
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
        mind, calls = build_mind(os.path.join(d, "m.sqlite"))
        cy = mind.think("what time is it")
        assert cy.decision.action == "get_time"
        assert cy.result.outcome == "told_time"
        assert calls == ["time"]

        cy = mind.think("open notepad")
        assert cy.decision.action == "open_app"
        assert "open:open notepad" in calls
        mind.close()


def test_unrouted_command_hits_fallback():
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
        mind, calls = build_mind(os.path.join(d, "m.sqlite"))
        cy = mind.think("ponder the meaning of everything")
        assert cy.decision.action == "fallback"
        assert cy.result.outcome == "unhandled"
        mind.close()


def test_prediction_error_falls_with_repetition():
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
        mind, _ = build_mind(os.path.join(d, "m.sqlite"))
        first = mind.think("time").error.magnitude
        for _ in range(4):
            last = mind.think("time").error.magnitude
        # First encounter is maximally surprising; repetition drives it down.
        assert first == pytest.approx(1.0)
        assert last < first
        mind.close()


def test_world_model_and_value_learn():
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
        mind, _ = build_mind(os.path.join(d, "m.sqlite"))
        for _ in range(3):
            mind.think("time")
        # World model now predicts the learned transition.
        pred = mind.world_model.predict("get_time", "get_time")
        assert pred.next_state == "told_time"
        assert pred.confidence > 0.0
        # Dopamine value for the learned state-action is non-zero.
        assert mind.value.q("get_time", "get_time") != 0.0
        mind.close()


def test_memory_persists_across_sessions_no_wipe():
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
        path = os.path.join(d, "m.sqlite")
        m1, _ = build_mind(path)
        m1.remember("Nate is building Alpha", mentions=["nate", "alpha"])
        m1.close()

        # A brand new mind on the same file must still have the memory.
        m2, _ = build_mind(path)
        rc = m2.recall("alpha")
        names = [c.name for c in rc.concepts]
        assert "alpha" in names or "nate" in names
        m2.close()


def test_consolidate_decays_without_erasing():
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
        mind, _ = build_mind(os.path.join(d, "m.sqlite"))
        for _ in range(3):
            mind.think("time")
        before = mind.stats()["relations"]
        mind.consolidate(decay=0.5, floor=0.05)
        after = mind.stats()["relations"]
        # Decay weakens edges but does not delete the graph — memory endures.
        assert after == before
        mind.close()


def test_plan_next_returns_an_action():
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
        mind, _ = build_mind(os.path.join(d, "m.sqlite"))
        for _ in range(3):
            mind.think("time")
        decision = mind.plan_next()
        assert decision is not None
        assert decision.action in mind.actions
        mind.close()


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-q"]))

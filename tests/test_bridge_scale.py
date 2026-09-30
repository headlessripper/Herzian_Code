"""The bridge gate must be reachable and learnable (Proving Ground run 2 finding).

A bridged concept is reached through a category (is_a) hop, so spreading
activation damps it twice per hop (hop decay x bridge decay): its activation is
on the order of 0.01, never the 0.35 the gate used to start at. And the gate may
only learn from what it saw: observing just the survivors meant a useful
candidate below the bar never reached `observe`, so the bar could only rise.
"""

from Memory_Drive.GraphMemory import GraphMemory
from Memory_Drive.Engine.adaptive import ThresholdStore
from Executive_Drive.Workspace.workspace import GlobalWorkspace, THR_BRIDGE
from Executive_Drive.Workspace.tests.test_semantic_recall import (
    FakeLLM, MathAppraiser, _seed_distractors)


def _math_graph(tmp_path):
    mem = GraphMemory(str(tmp_path / "m.sqlite"))
    _seed_distractors(mem)   # keep "determinant proof" out of the direct seed slots
    mem.remember("The determinant of a 2x2 matrix is ad - bc, proven by "
                 "cofactor expansion.", mentions=["determinant proof"])
    mem.remember("2 + 2 - 5 equals -1.", mentions=["arithmetic"])
    for child in ("determinant proof", "arithmetic"):
        mem.relate(child, "is_a", "math", dst_type="category")
    return mem


def test_default_bridge_gate_passes_a_real_bridged_concept(tmp_path):
    """With the shipped defaults (a ThresholdStore, as in production), a concept
    reached only through its category parent clears the bridge gate."""
    mem = _math_graph(tmp_path)
    ws = GlobalWorkspace(llm=FakeLLM(), memory=mem, appraiser=MathAppraiser(),
                         thresholds=ThresholdStore(None))
    ws._recall_concepts("what is 2+2-5")
    assert ws._last_bridge_acts, (
        f"no bridged concept cleared the default gate {ws._bridge_thr.value}; "
        f"candidates were {ws._last_bridge_cands}")
    mem.close()


def test_bridge_candidates_recorded_even_when_gated_out(tmp_path):
    """Every bridged candidate is kept for learning, including ones the gate
    rejects, so the threshold can see what it is missing."""
    mem = _math_graph(tmp_path)
    store = ThresholdStore(None)
    ws = GlobalWorkspace(llm=FakeLLM(), memory=mem, appraiser=MathAppraiser(),
                         thresholds=store)
    ws._bridge_thr._value = ws._bridge_thr.hi   # gate everything out
    ws._recall_concepts("what is 2+2-5")
    assert ws._last_bridge_acts == []
    assert ws._last_bridge_cands, "gated-out bridged candidates were not recorded"
    mem.close()


def test_useful_gated_out_candidate_lowers_the_bridge_gate(tmp_path):
    """The learning path the gate depends on: a useful bridged candidate that
    fell below the bar pulls the bar down. Before the fix `_reflect` observed
    only survivors, so this branch of AdaptiveThreshold.observe was dead."""
    mem = GraphMemory(str(tmp_path / "m.sqlite"))
    ws = GlobalWorkspace(llm=FakeLLM(), memory=mem, appraiser=MathAppraiser(),
                         thresholds=ThresholdStore(None))
    start = ws._bridge_thr.value
    ws._appraisal = ws.appraiser.appraise("what is 2+2-5", recalled=[], history="")
    ws._last_bridge_acts = []                      # nothing survived the gate
    ws._last_bridge_cands = [start / 2]            # but a candidate was there
    ws._last_recall_acts = []
    ws._reflect("what is 2+2-5", "minus one",
                recalled=["what 2+2-5 is: -1"], cues=["2+2-5"])
    assert ws._bridge_thr.value < start
    mem.close()


def test_recall_candidates_recorded_even_when_gated_out(tmp_path):
    mem = _math_graph(tmp_path)
    ws = GlobalWorkspace(llm=FakeLLM(), memory=mem, appraiser=MathAppraiser(),
                         thresholds=ThresholdStore(None))
    ws._recall_thr._value = ws._recall_thr.hi   # gate every concept out
    ws._bridge_thr._value = ws._bridge_thr.hi
    ws._recall_concepts("what is 2+2-5")
    assert ws._last_recall_acts == []
    assert ws._last_recall_cands, "gated-out direct candidates were not recorded"
    mem.close()


def test_threshold_store_rebases_stale_persisted_bounds(tmp_path):
    """A threshold persisted under old bounds takes the bounds the code now
    declares; a learned value outside them restarts at the new initial."""
    p = tmp_path / "t.json"
    old = ThresholdStore(str(p))
    old.get("bridge", 0.35, 0.1, 0.7)
    old.save()
    initial, lo, hi = THR_BRIDGE
    t = ThresholdStore(str(p)).get("bridge", initial, lo, hi)
    assert (t.lo, t.hi, t.initial) == (lo, hi, initial)
    assert t.value == initial


def test_threshold_store_keeps_learned_value_inside_new_bounds(tmp_path):
    p = tmp_path / "t.json"
    old = ThresholdStore(str(p))
    t = old.get("recall", 0.5, 0.2, 0.9)
    t._value = 0.42
    old.save()
    t2 = ThresholdStore(str(p)).get("recall", 0.5, 0.1, 0.9)   # lo widened
    assert t2.value == 0.42 and t2.lo == 0.1

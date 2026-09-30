"""Phase 7.4 Task 6: adaptive `bridge` threshold in the workspace.

A bridged concept (RecalledConcept.bridged, Task 5) arrived via an is_a
inference hop, not a direct seed match -- noisier evidence than a direct
recall hit. `_bridge_thr` gates it separately from `_recall_thr` and is
credited/debited in `_reflect` on the same relevance-based usefulness rule.

The seam: with `thresholds=None`, `_bridge_thr` is None and both the recall
gate and the reflect learning behave exactly as before this task.
"""

from Memory_Drive.GraphMemory import GraphMemory
from Memory_Drive.Engine.adaptive import ThresholdStore
from Executive_Drive.Workspace.workspace import GlobalWorkspace, THR_BRIDGE
from Executive_Drive.Workspace.appraisal import Appraisal


def test_bridge_threshold_is_built_when_thresholds_present():
    ts = ThresholdStore()
    ws = GlobalWorkspace.__new__(GlobalWorkspace)   # bypass full init
    ws.thresholds = ts
    ws._build_bridge_thr()                           # tiny helper we add
    assert ws._bridge_thr is ts.get("bridge", *THR_BRIDGE)


def test_no_thresholds_means_no_bridge_gate():
    ws = GlobalWorkspace.__new__(GlobalWorkspace)
    ws.thresholds = None
    ws._build_bridge_thr()
    assert ws._bridge_thr is None


class FakeLLM:
    """Answers every turn with a fixed reply; returns "" for the gist call
    (detected by its distinctive prompt prefix) so `_gist`'s fail-soft
    fallback keeps things simple -- mirrors the FakeLLM in
    test_workspace_semcog_wiring.py."""
    def ask(self, prompt, system=None, max_tokens=200, temperature=0.7):
        if isinstance(prompt, str) and "Summarize this exchange" in prompt:
            return ""
        return "noted"


class RelevantAppraiser:
    """Reports strong relevance whenever context was actually recalled --
    exercising the real `self.appraiser.relevance(...)` path _reflect uses
    for its usefulness signal."""
    def appraise(self, user_text, recalled, history, surprise=None):
        return Appraisal(intent="chat", concepts=["gravity"],
                         worth_remembering=0.9, relevance=0.0)

    def concepts_of(self, text):
        return self.appraise(text, [], "").concepts

    def relevance(self, user_text, recalled):
        return 0.9 if recalled else 0.0


def test_useful_bridged_recall_pulls_bridge_threshold_down(tmp_path):
    """A bridged concept surfacing below the bar, credited useful (turn
    relevance >= 0.4), must pull `_bridge_thr.value` DOWN -- proving
    `_reflect` actually observes `_last_bridge_acts` against `_bridge_thr`."""
    mem = GraphMemory(str(tmp_path / "m.sqlite"))
    store = ThresholdStore(None)
    ws = GlobalWorkspace(llm=FakeLLM(), memory=mem,
                         appraiser=RelevantAppraiser(), thresholds=store)

    start = ws._bridge_thr.value
    assert start == THR_BRIDGE[0]   # sanity: the documented default initial value

    ws._appraisal = ws.appraiser.appraise("what orbits the sun", recalled=[], history="")
    ws._last_bridge_acts = []
    ws._last_bridge_cands = [start / 2]   # gated out, credited useful -> pulls down
    ws._last_recall_acts = []

    ws._reflect("what orbits the sun", "some reply",
               recalled=["planet is a bridged concept"], cues=["planet"])

    assert ws._bridge_thr.value < start, (
        f"bridge threshold did not move DOWN (start={start}, "
        f"now={ws._bridge_thr.value}) -- _reflect is not observing "
        f"_last_bridge_acts against _bridge_thr")
    mem.close()


def test_bridge_gate_falls_back_to_recall_gate_when_no_thresholds(tmp_path):
    """Seam invariant: with thresholds=None, `_bridge_thr` is None and
    `_recall_concepts` must gate bridged concepts the same way it gates
    direct ones (both against the 0.0 fallback), never crashing on the
    missing threshold."""
    mem = GraphMemory(str(tmp_path / "m.sqlite"))
    ws = GlobalWorkspace(llm=FakeLLM(), memory=mem)   # no thresholds at all

    assert ws._bridge_thr is None
    # Exercise the real recall path end-to-end; must not raise even though
    # no ThresholdStore/_bridge_thr is present.
    ws._recall_concepts("tell me something")
    assert ws._last_bridge_acts == []   # nothing bridged for a fresh graph
    mem.close()

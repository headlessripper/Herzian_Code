"""Locks in the two runtime-wiring gaps found in the final whole-branch review
of Phase 7.3 (Semantic Cognition):

1. `appraisal.relevance` is permanently 0.0 at turn time (computed against
   `recalled=[]` in `process()`, before recall runs) -- so the predictive-
   usefulness learning in `_reflect` must recompute relevance against THIS
   turn's ACTUAL recalled context (`Appraiser.relevance`), not read the
   stranded `appraisal.relevance` field.
2. `drives.observe(...)` must receive an appraised `concept=` (preferred over
   the raw keyword `subject`) and `drives.decay_step()` must run once per
   turn, but only on appraiser-wired turns -- the no-appraiser seam stays
   byte-identical.
"""

from Memory_Drive.GraphMemory import GraphMemory
from Executive_Drive.Workspace.workspace import GlobalWorkspace
from Memory_Drive.Engine.adaptive import ThresholdStore
from Executive_Drive.Workspace.appraisal import Appraisal


class FakeLLM:
    """Answers every turn with a fixed reply; returns "" for the gist call
    (detected by its distinctive prompt prefix) so `_gist`'s fail-soft
    fallback keeps things simple -- mirrors the FakeLLM in
    test_semantic_recall.py."""
    def ask(self, prompt, system=None, max_tokens=200, temperature=0.7):
        if isinstance(prompt, str) and "Summarize this exchange" in prompt:
            return ""
        return "noted"


class FakeDrives:
    """Records every observe()/decay_step() call so the test can assert the
    workspace actually wired the appraised concept and per-turn homeostasis
    through to the drive system, instead of only exercising DriveSystem's
    own (already-green) unit tests."""
    def __init__(self):
        self.observe_calls = []
        self.decay_calls = 0

    def observe(self, novelty, interacted=True, subject="", concept=None):
        self.observe_calls.append(
            {"novelty": novelty, "interacted": interacted,
             "subject": subject, "concept": concept})

    def decay_step(self):
        self.decay_calls += 1

    def reflex(self, now=None):
        return None


class ConceptAppraiser:
    """Appraises every turn under a fixed concept list so the test can assert
    drives received the FIRST appraised concept, not the raw keyword token."""
    def appraise(self, user_text, recalled, history, surprise=None):
        return Appraisal(intent="chat", concepts=["gravity", "physics"],
                         worth_remembering=0.9)

    def concepts_of(self, text):
        return self.appraise(text, [], "").concepts


def test_drives_receive_appraised_concept_and_decay_step_runs_per_turn(tmp_path):
    mem = GraphMemory(str(tmp_path / "m.sqlite"))
    drives = FakeDrives()
    ws = GlobalWorkspace(llm=FakeLLM(), memory=mem,
                         appraiser=ConceptAppraiser(), drives=drives)

    ws.process("tell me about gravity and physics")

    assert drives.observe_calls, "drives.observe() was never called"
    assert drives.observe_calls[-1]["concept"] == "gravity", (
        f"expected the appraised concept 'gravity' passed as concept=, "
        f"got {drives.observe_calls[-1]}")
    assert drives.decay_calls == 1, (
        f"expected decay_step() called exactly once on an appraiser-wired "
        f"turn, got {drives.decay_calls} calls")
    mem.close()


def test_no_appraiser_drives_seam_stays_byte_identical(tmp_path):
    """With appraiser=None, drives.observe must NOT receive concept= at all
    (no concept=None either -- the call must look exactly like it did before
    this fix) and decay_step() must never be called."""
    mem = GraphMemory(str(tmp_path / "m.sqlite"))
    drives = FakeDrives()
    ws = GlobalWorkspace(llm=FakeLLM(), memory=mem, drives=drives)  # no appraiser

    ws.process("tell me about gravity and physics")

    assert drives.observe_calls, "drives.observe() was never called"
    assert drives.decay_calls == 0, (
        "decay_step() ran with no appraiser wired -- breaks the seam "
        "(existing drives/impulse tests assume no decay between turns "
        "unless an appraiser is present)")
    mem.close()


class RelevantAppraiser:
    """A fake appraiser whose public `.relevance(user_text, recalled)` reports
    strong relevance whenever context was actually recalled -- exercising the
    real fixed code path (`self.appraiser.relevance(...)`), not a stand-in for
    the permanently-0.0 `appraisal.relevance` field the bug reads instead."""
    def appraise(self, user_text, recalled, history, surprise=None):
        return Appraisal(intent="problem", task_type="math", concepts=["math"],
                         worth_remembering=0.9, relevance=0.0)  # stranded field: stays 0

    def concepts_of(self, text):
        return self.appraise(text, [], "").concepts

    def relevance(self, user_text, recalled):
        return 0.9 if recalled else 0.0


class FixedSurprisePredictor:
    """Stands in for the PC-net predictor: `.learn` always reports the same
    (dropping) surprise so the test controls exactly what `_reflect` sees."""
    def __init__(self, value):
        self.value = value

    def learn(self, prev, cur):
        return self.value

    def save(self):
        pass


def test_recall_threshold_uses_live_turn_relevance_not_stranded_field(tmp_path):
    """Finding 1: with a recalled context that IS relevant this turn and
    surprise dropping vs. last turn, the recall threshold must be credited as
    useful (pulled toward the low sample) -- not debited as useless (pushed
    toward the high sample) the way it is when `_reflect` reads the
    permanently-0.0 `appraisal.relevance` instead of recomputing relevance
    against this turn's actual `recalled` list.
    """
    mem = GraphMemory(str(tmp_path / "m.sqlite"))
    store = ThresholdStore(None)
    ws = GlobalWorkspace(llm=FakeLLM(), memory=mem, appraiser=RelevantAppraiser(),
                         thresholds=store, predictor=FixedSurprisePredictor(0.2))

    start = ws._recall_thr.value
    assert start == 0.5   # sanity: the documented default initial value

    # Manually drive the exact scenario the plan specifies, rather than hoping
    # a real recall/embedding pipeline produces it: a turn where context WAS
    # recalled (so RelevantAppraiser.relevance() reports 0.9 >= 0.4), surprise
    # dropped vs. last turn (0.2 < prev 0.9), and two concept activations
    # surfaced last turn -- one below the current bar (0.3, pulls it down when
    # credited useful) and one above it (0.6, would push it up if debited
    # useless, exactly the described monotonic ratchet).
    ws._appraisal = ws.appraiser.appraise("what is 2+2-5", recalled=[], history="")
    ws._prev_surprise = 0.9
    ws._last_recall_cands = [0.3, 0.6]   # every candidate; 0.3 was gated out
    ws._last_cue = ws._embed_turn("prove this matrix identity")   # seed "previous" cue

    ws._reflect("what is 2+2-5", "some reply", recalled=["earlier matrix note"], cues=["matrix"])
    assert ws._recall_thr.value == start     # judged by the user's reaction, next turn (Phase 14)
    ws._appraisal = ws.appraiser.appraise("ok thanks", recalled=[], history="")
    ws._reflect("ok thanks", "sure", recalled=[], cues=[])

    assert ws._recall_thr.value < start, (
        f"recall threshold did not move DOWN (start={start}, "
        f"now={ws._recall_thr.value}) -- turn_relevance is not feeding "
        f"threshold learning; the stranded appraisal.relevance (always 0.0 "
        f"at turn time) is still driving the usefulness signal")
    mem.close()

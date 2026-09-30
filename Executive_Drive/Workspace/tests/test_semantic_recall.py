from Memory_Drive.GraphMemory import GraphMemory
from Executive_Drive.Workspace.workspace import GlobalWorkspace


class MathAppraiser:
    """Appraises turns into concepts so the graph can link them."""
    def appraise(self, user_text, recalled, history, surprise=None):
        from Executive_Drive.Workspace.appraisal import Appraisal
        t = user_text.lower()
        concepts = []
        if "matrix" in t: concepts = ["matrix", "math", "algebra"]
        elif "2+2" in t or "arithmetic" in t: concepts = ["arithmetic", "math"]
        return Appraisal(intent="problem", task_type="math", concepts=concepts,
                         worth_remembering=0.9)
    def concepts_of(self, text): return self.appraise(text, [], "").concepts

    def relevance(self, user_text, recalled):
        """Mirrors Appraiser.relevance: _reflect recomputes this turn's relevance
        through it to train the recall/bridge thresholds. Without it that call
        raised and was swallowed, so the learning path never ran in this test."""
        t = user_text.lower()
        return 0.9 if recalled and any(w in r.lower() for r in recalled
                                       for w in t.split()) else 0.0


class FakeLLM:
    """No-op LLM standing in for the real model: answers every turn with a fixed
    reply, and deliberately returns "" for the gist-summarization call (detected
    by its distinctive prompt prefix) so `_gist`'s existing fail-soft fallback
    keeps the raw user_text verbatim in the stored observation -- letting the
    test assert on recognizable content without a real model. `last_system`
    records the system text handed to the final (non-gist) call each turn, so
    the test can see what recalled context actually reached the prompt."""
    def __init__(self):
        self.last_system = None

    def ask(self, prompt, system=None, max_tokens=200, temperature=0.7):
        if isinstance(prompt, str) and "Summarize this exchange" in prompt:
            return ""
        self.last_system = system
        return "noted"


# Distractor "background" memories, unrelated to this conversation, seeded directly
# into the graph before the real turns run. Their cosine-similarity to the arithmetic
# query "what is 2+2-5" (empirically checked against this repo's embedder) is high
# enough to fill every one of `GraphMemory.recall`'s top-5 direct-similarity seed
# slots, crowding out the *literal* keyword nodes ("prove"/"matrix"/"identity") the
# BUG stores -- so the bug scenario, with no distractor-connecting edges, gets zero
# activation on anything from the matrix turn and recalls nothing. The FIX's "math"
# node clears the same bar on its own merit (0.32-0.45 cosine to the query) and,
# once seeded, spreads activation across its co-occurrence edge to "matrix" -- pulling
# the matrix turn back into recall by concept link, not by direct text similarity.
# This is what makes the recall assertion below fail before the fix and pass after,
# rather than accidentally passing either way because "matrix" is inevitably both a
# keyword cue *and* an appraised concept whenever it's literally in the turn text.
_DISTRACTORS = ["addition", "subtraction", "number", "calculator",
                "arithmetic problem", "count", "numeral", "equation",
                "tally", "amount", "total", "value"]


def _seed_distractors(mem):
    for d in _DISTRACTORS:
        mem.remember(f"a note about {d}", mentions=[d])


def test_live_encode_stores_appraisal_concepts_not_keyword_cues(tmp_path):
    """END-TO-END (production path): process() -> _reflect() -> episodic.encode()
    must store the turn under its APPRAISED concepts, not the keyword cues
    _keywords() extracts from the raw text. "math" and "algebra" never appear as
    words in "prove this matrix identity", so finding them as graph nodes after a
    single real process() turn is direct proof the live encode path used
    appraisal.concepts, not cues -- this is the exact gap the controller flagged
    (the old _encode_turn path that proved this was dead code, never called from
    process()/_reflect()).
    """
    mem = GraphMemory(str(tmp_path / "m.sqlite"))
    llm = FakeLLM()
    ws = GlobalWorkspace(llm=llm, memory=mem, appraiser=MathAppraiser())

    ws.process("prove this matrix identity")

    names = {data.get("name") for _, data in mem.graph.nodes(data=True)}
    assert "math" in names, f"expected appraised concept 'math' in graph, got {names}"
    assert "matrix" in names and "algebra" in names
    mem.close()


def test_arithmetic_recalls_earlier_matrix_via_concept_spread_live_path(tmp_path):
    """END-TO-END (production path): a later, textually-unrelated arithmetic turn
    recalls the earlier matrix turn because both were appraised under the shared
    abstract concept "math" -- concept-spread recall, not cosine-nearest-text.
    The matrix turn goes through the real process()/_reflect()/episodic.encode()
    path (no direct calls to encode helpers). A dozen unrelated "background"
    memories are seeded first specifically so this discriminates the bug from the
    fix (see `_DISTRACTORS` above): under the old bug (mentions=cues), the matrix
    turn's only graph nodes are literal words ("prove"/"matrix"/"identity") that
    the distractors outrank for every recall seed slot, so nothing from that turn
    is ever activated; under the fix, the appraised "math" node clears its own
    seed bar on its own merit and spreads activation across its co-occurrence
    edge to "matrix", surfacing the matrix turn precisely through the concept
    link -- not because "matrix" happens to share a keyword with the query.

    Asserts against `ws.memory.recall(...)` -- the exact GraphMemory concept-
    spread call `_recall_concepts` makes as its first step -- rather than
    `_recall_concepts`'s final return value, because that method's last step
    (recency + emotional-congruence re-ranking, an already-tested, orthogonal
    layer from earlier in this task) tie-breaks near-simultaneously-touched
    observations by an incidental `strength` counter (how many prior recall
    calls happened to touch each one), which can reorder a short list independent
    of whether concept-spread linked it -- not the thing this fix changes.
    """
    mem = GraphMemory(str(tmp_path / "m.sqlite"))
    _seed_distractors(mem)
    llm = FakeLLM()
    ws = GlobalWorkspace(llm=llm, memory=mem, appraiser=MathAppraiser())

    ws.process("prove this matrix identity")

    raw = ws.memory.recall("what is 2+2-5")
    assert any("matrix" in o.lower() for o in raw.observations), (
        f"expected the matrix turn to surface via the shared 'math' concept, "
        f"got observations: {raw.observations}")
    mem.close()


def test_workspace_bridges_to_sibling_episode_through_category_parent(tmp_path):
    """Phase 7.4 guard at the workspace level: an arithmetic cue reaches an
    earlier, textually unrelated proof episode only through a shared category
    parent ("math", linked by is_a). The bridged concept is tagged as bridged,
    survives the workspace's concept gate (no ThresholdStore -> ungated), is
    recorded for _reflect's bridge-threshold learning, and its episode surfaces."""
    mem = GraphMemory(str(tmp_path / "m.sqlite"))
    _seed_distractors(mem)   # keep "determinant proof" out of the direct seed slots
    ws = GlobalWorkspace(llm=FakeLLM(), memory=mem, appraiser=MathAppraiser())
    mem.remember("The determinant of a 2x2 matrix is ad - bc, proven by "
                 "cofactor expansion.", mentions=["determinant proof"])
    mem.remember("2 + 2 - 5 equals -1.", mentions=["arithmetic"])
    for child in ("determinant proof", "arithmetic"):
        mem.relate(child, "is_a", "math", dst_type="category")

    raw = mem.recall("what is 2+2-5", reinforce=False)
    assert "determinant proof" in {c.name for c in raw.concepts if c.bridged}

    recalled = ws._recall_concepts("what is 2+2-5")
    assert ws._last_bridge_acts, "bridged concept was not recorded for learning"
    assert any("determinant" in r.lower() for r in recalled), recalled
    mem.close()

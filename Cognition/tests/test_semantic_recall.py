from GraphMemory import GraphMemory
from Cognition.workspace import GlobalWorkspace


class MathAppraiser:
    """Appraises turns into concepts so the graph can link them."""
    def appraise(self, user_text, recalled, history, surprise=None):
        from Cognition.appraisal import Appraisal
        t = user_text.lower()
        concepts = []
        if "matrix" in t: concepts = ["matrix", "math", "algebra"]
        elif "2+2" in t or "arithmetic" in t: concepts = ["arithmetic", "math"]
        return Appraisal(intent="problem", task_type="math", concepts=concepts,
                         worth_remembering=0.9)
    def concepts_of(self, text): return self.appraise(text, [], "").concepts


def test_arithmetic_recalls_earlier_matrix_via_concept_spread(tmp_path):
    mem = GraphMemory(str(tmp_path / "m.sqlite"))
    ws = GlobalWorkspace(llm=None, memory=mem, appraiser=MathAppraiser())
    # Encode a matrix problem under concept 'math'
    ws._encode_turn("prove this matrix identity", worth=0.9, valence=0.0, arousal=0.5)
    # A later arithmetic turn shares the 'math' concept -> spreads to the matrix memory
    hits = ws._recall_concepts("what is 2+2-5")
    assert any("matrix" in h.lower() for h in hits)          # linked, not cosine-nearest

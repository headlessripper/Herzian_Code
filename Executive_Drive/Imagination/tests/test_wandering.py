from Memory_Drive.GraphMemory import GraphMemory
from Executive_Drive.Imagination.wandering import Wanderer, Dream
import random


class _Node:
    def __init__(self, id, name): self.id = id; self.name = name


class _Edge:
    def __init__(self, src, dst): self.src = src; self.dst = dst


class FakeStorage:
    def __init__(self, nodes, edges):
        self._nodes = nodes; self._edges = edges
    def all_entities(self): return self._nodes
    def all_edges(self): return self._edges


class FakeMem:
    def __init__(self, nodes, edges): self.storage = FakeStorage(nodes, edges)


class FakeLLM:
    def __init__(self, reply="I wonder if the ocean and memory both keep what sinks."):
        self.reply = reply; self.calls = []
    def ask(self, prompt, system=None, **kw):
        self.calls.append(prompt); return self.reply


class BoomLLM:
    def ask(self, *a, **k): raise RuntimeError("down")


def test_wander_connects_two_unlinked_concepts():
    # three concepts, only 1<->2 linked; the wanderer must pick an UNLINKED pair
    nodes = [_Node(1, "ocean"), _Node(2, "memory"), _Node(3, "music")]
    edges = [_Edge(1, 2)]
    w = Wanderer(FakeMem(nodes, edges), rng=random.Random(0))
    dream = w.wander(FakeLLM())
    assert isinstance(dream, Dream) and dream.text
    assert {dream.a, dream.b} != {"ocean", "memory"}   # must not be the already-linked pair
    assert dream.a in {"ocean", "memory", "music"} and dream.b in {"ocean", "memory", "music"}
    assert dream.a != dream.b


def test_wander_needs_two_concepts():
    assert Wanderer(FakeMem([_Node(1, "solo")], []), rng=random.Random(0)).wander(FakeLLM()) is None
    assert Wanderer(FakeMem([], []), rng=random.Random(0)).wander(FakeLLM()) is None


def test_wander_fails_soft_on_llm_error():
    nodes = [_Node(1, "a"), _Node(2, "b")]
    assert Wanderer(FakeMem(nodes, []), rng=random.Random(0)).wander(BoomLLM()) is None


def test_integrate_forges_edge_and_stores_dream(tmp_path):
    mem = GraphMemory(str(tmp_path / "m.sqlite"))
    mem.remember("the ocean is vast", mentions=["ocean"])
    mem.remember("memory fades", mentions=["memory"])
    w = Wanderer(mem, rng=random.Random(0))
    w.integrate(Dream(text="ocean and memory both keep what sinks", a="ocean", b="memory"))
    # a new associative edge now exists between the two concepts
    assert mem.edge_strength("ocean", "memory", "wondered") > 0.0
    # and the dream text is stored as an observation
    assert any("keep what sinks" in o.content for o in mem.storage.observations_with_meta())

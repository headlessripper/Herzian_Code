"""Memory must not degrade as Alpha lives on (Phase 16 investigation).

Three mechanisms erased or corrupted what Alpha was told:
  1. the nightly prune deleted every memory not recalled twice in ~13 days,
     lived ones included (a 30-day soak lost 30/30 personal facts);
  2. a lived memory was stored only as the cortex's paraphrase (a misspelled
     name in the paraphrase became the memory);
  3. reconsolidation overwrote any >=0.9-similar memory, whoever it was about.
"""
from __future__ import annotations

from Core import clock
from Memory_Drive.GraphMemory.embeddings import HashingEmbedder
from Memory_Drive.GraphMemory.graph_memory import GraphMemory

DAY = 86400.0


def _mem(tmp_path, name="m.sqlite"):
    return GraphMemory(str(tmp_path / name), embedder=HashingEmbedder(dim=128))


def test_prune_never_erases_lived_memories(tmp_path):
    g = _mem(tmp_path)
    clock.reset()
    try:
        lived = g.remember("My friend Tunde keeps a violin at Quelmarith.", source="lived")
        read = g.remember("Copper conducts heat well.", source="read")
        clock.advance(60 * DAY)
        removed = g.storage.prune_conservative(clock.now(), 604800.0, 1.9, 259200.0, 1, capacity=0)
        ids = {o.id for o in g.storage.all_observations()}
        assert lived in ids and read not in ids and removed == 1
    finally:
        clock.reset()


def test_prune_forgets_nothing_under_capacity(tmp_path):
    g = _mem(tmp_path)
    clock.reset()
    try:
        g.remember("Copper conducts heat well.", source="read")
        clock.advance(60 * DAY)
        assert g.storage.prune_conservative(clock.now(), 604800.0, 1.9, 259200.0, 1, capacity=100) == 0
        assert g.storage.prune_conservative(clock.now(), 604800.0, 1.9, 259200.0, 1, capacity=None) == 0
    finally:
        clock.reset()


def test_a_lived_memory_keeps_the_persons_own_words(tmp_path):
    from Memory_Drive.Episodic.episodic import EpisodicMemory
    g = _mem(tmp_path)
    oid = EpisodicMemory(g).encode("Hi, I'm Ifeoma. My dog is called Brithplol.", "Nice!",
                                   gist="The user has a dog named Brithpol.")
    text = next(o.content for o in g.storage.all_observations() if o.id == oid)
    assert "Brithplol" in text


def test_reconsolidation_never_merges_two_peoples_memories(tmp_path):
    from Memory_Drive.Episodic.reconsolidation import Reconsolidator
    g = _mem(tmp_path)
    r = Reconsolidator(g, threshold=0.0)                  # everything counts as "similar"
    _, a = r.encode("The user said their dog is called Brithplol.", source="lived", person="ifeoma")
    _, b = r.encode("The user said their dog is called Kramthaeth.", source="lived", person="priya")
    _, c = r.encode("The user said their dog is called Kramthaeth.", source="lived", person="ifeoma")
    texts = {o.id: o.content for o in g.storage.all_observations()}
    assert a != b and a != c
    assert "Brithplol" in texts[a]


def test_reconsolidation_merges_the_same_memory_told_with_more_detail(tmp_path):
    from Memory_Drive.Episodic.reconsolidation import Reconsolidator
    g = _mem(tmp_path)
    r = Reconsolidator(g, threshold=0.0)
    _, a = r.encode("Tunde keeps a violin at Quelmarith.", source="lived", person="")
    _, b = r.encode("Tunde keeps a violin at Quelmarith, in the attic.", source="lived", person="")
    assert a == b
    assert "attic" in next(o.content for o in g.storage.all_observations() if o.id == a)


def test_a_lasting_fact_must_be_grounded_in_its_episodes():
    from Core.Alpha import grounded
    src = '- The user has a dog (in their words: "Hi, I\'m Ifeoma. My dog is called Brithplol.")'
    assert grounded("Ifeoma's dog is called Brithplol.", src)
    assert not grounded("Ifeoma's dog is called Brithpol.", src)
    assert not grounded("Ifeoma has 3 dogs.", src)


def test_a_month_of_life_keeps_every_personal_fact(monkeypatch):
    from Memory_Drive.GraphMemory import embeddings
    monkeypatch.setattr(embeddings, "get_default_embedder", lambda: HashingEmbedder(dim=256))
    from tools.memory_soak import soak
    rows = soak(days=30, n_facts=10, read_per_day=10, chats_per_day=2, report=lambda *_: None)
    assert rows[-1]["day"] == 30 and rows[-1]["kept"] == 10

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


def test_a_full_person_model_forgets_passing_facts_before_lasting_ones(tmp_path):
    from Self_Drive.SelfModel.user_model import UserModel
    um = UserModel(path=str(tmp_path / "u.json"), max_facts=3)
    um.add_lasting("The user lives in Quelmarith.")
    for i in range(5):
        um._facts.append({"text": f"passing remark {i}", "kind": "fact", "ts": 0.0, "count": 1})
        um._trim()
    assert any("Quelmarith" in r["text"] for r in um._facts) and len(um._facts) == 3


def test_the_censor_lets_an_old_value_through_when_it_is_named_as_old():
    from Executive_Drive.Workspace.censor import check
    old = ["Puldraendrael"]
    assert check("Tokquamtroum, not Puldraendrael.", old_values=old) == []
    assert check("You visited Puldraendrael for a wedding.", old_values=old) == []
    assert check("You live in Puldraendrael.", old_values=old) == [("stale", "Puldraendrael")]


def test_old_values_are_the_values_not_the_words_around_them(tmp_path):
    from types import SimpleNamespace
    from Executive_Drive.Workspace.workspace import GlobalWorkspace as Workspace
    from Self_Drive.SelfModel.user_model import UserModel
    um = UserModel(path=str(tmp_path / "u.json"))
    um.add_lasting("The user lives in a town called Puldraendrael.")
    um.replace("I don't live in that town any more, I live in Tokquamtroum now.", "The user lives in Tokquamtroum.")
    ws = SimpleNamespace(user_model=um, working=SimpleNamespace(_turns=[]), _person=lambda: "")
    old = Workspace._censor_inputs(ws, "Which town do I live in now?")["old_values"]
    assert "Puldraendrael" in old and not {"town", "more", "lives", "user"} & {w.lower() for w in old}


def test_recall_takes_a_second_hop_through_a_name(tmp_path):
    from types import SimpleNamespace
    from Executive_Drive.Workspace.workspace import GlobalWorkspace as Workspace
    g = _mem(tmp_path)
    told = "My sister Jonas moved to Faemplothsae last year."
    g.remember(told, source="lived")
    river = "Faemplothsae is a quiet market town. The river that runs through it is the Tusdrouk."
    g.remember(river, source="read")
    g.remember("Kosgolbe is a quiet market town. The river is the Roumskae.", source="read")
    ws = SimpleNamespace(memory=g)
    hop = Workspace._second_hop(ws, "Which river is in the town where my sister Jonas lives?",
                                [told], {told: "lived"})
    assert hop == [river]


def test_one_persons_changed_life_does_not_make_them_a_stranger(tmp_path):
    """'I went back to visit my old town' contradicted 'lives in X' and, unnormalised,
    dropped the only person ever known below 'fairly sure': all their memories hid."""
    from Self_Drive.SelfModel.people import People
    pp = People(path=str(tmp_path / "people.json"))
    pp.observe("hello there, how are you today?")
    pp.begin()
    pp.observe("I went back to visit Puldraendrael last weekend for a wedding.", contradicts=1.0)
    assert pp.fairly_sure()


def _moved_twice(tmp_path):
    from Self_Drive.SelfModel.user_model import UserModel
    um = UserModel(path=str(tmp_path / "u.json"))
    um.add_lasting("The user lives in Naesfeirplo.")
    um.replace("The user lives in Naesfeirplo.", "The user lives in Tokquamtroum.")
    return um


def test_the_night_does_not_relearn_a_value_the_person_left_behind(tmp_path):
    from Core.Alpha import outdated
    um = _moved_twice(tmp_path)
    assert outdated("The user lives in Naesfeirplo.", um)
    assert not outdated("The user lives in Tokquamtroum.", um)
    assert not outdated("The user has a neighbour whose cat sits on their car.", um)


def test_naming_ones_own_old_town_is_not_evidence_of_a_stranger(tmp_path):
    from types import SimpleNamespace
    from Executive_Drive.Workspace.workspace import GlobalWorkspace
    ws = SimpleNamespace(user_model=_moved_twice(tmp_path))
    assert GlobalWorkspace._own_change(ws, "I went back to visit Naesfeirplo for a wedding.")
    assert GlobalWorkspace._own_change(ws, "Moved again! I live somewhere else.")
    assert not GlobalWorkspace._own_change(ws, "My favourite colour is green.")


def test_a_new_speaker_who_says_im_with_a_capital_i_is_recognised(tmp_path):
    """'I'm Chidi' (capital I) never matched the lowercase rule, so a second person
    was taken for the first whenever the cortex missed the name: one dog, two owners."""
    from Self_Drive.SelfModel.people import People, said_name
    assert said_name("Hello, I'm Chidi, a friend of Ifeoma's, on the same computer.") == "Chidi"
    assert said_name("I'm tired today") is None and said_name("Hi, it's Ifeoma again.") == "Ifeoma"
    pp = People(path=str(tmp_path / "p.json"))
    pp.observe("Hi, I'm Ifeoma.")
    pp.begin()
    r = pp.observe("Hello, I'm Chidi, a friend of Ifeoma's, on the same computer.")
    assert r.switched and pp.name_of(pp.current) == "Chidi"


def test_alpha_does_not_take_a_persons_life_as_its_own():
    """The self-story said 'my life fractures across Puldraendrael and Naesfeirplo':
    the user's moves, recalled as Alpha's own (a source-monitoring error)."""
    from Core.Alpha import borrowed
    told = "The user shared that they moved from Puldraendrael to Naesfeirplo. The user has a dog named Brithplol."
    assert borrowed("My life fractures across Puldraendrael and Naesfeirplo.", told) == ["Puldraendrael", "Naesfeirplo"]
    assert borrowed("I am Thaervaia, and I care about honest talk with the people I meet.", told,
                    own="Thaervaia") == []

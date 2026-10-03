"""Phase 15-C: telling people apart."""
import json
import os
from types import SimpleNamespace

import numpy as np

from Self_Drive.SelfModel.people import NEW, People, said_name, says_other
from Self_Drive.SelfModel.style import StyleStats, features

NATE = ["Hi, it's Nate. I keep bees on my uncle's farm.", "The weather has been lovely today, hasn't it?",
        "I'm going to the market later.", "Could you remind me what we discussed?", "I made pepper soup for dinner."]
TOBI = ["wat r u up to lol", "im so bored rn", "u know any good games", "dont tell nate i used his laptop",
        "this game is sooo good"]


def _known_nate():
    ppl = People(None)
    ppl.begin()
    for i, t in enumerate(NATE):
        ppl.observe(t, name="Nate" if i == 0 else None)
    return ppl


def test_a_writing_fingerprint_tells_two_styles_apart():
    a, b = StyleStats(), StyleStats()
    for t in NATE:
        a.add(features(t))
    for t in TOBI:
        b.add(features(t))
    probe_nate, probe_tobi = features("I finished the report this afternoon."), features("u there? im bored")
    assert a.loglik(probe_nate) > b.loglik(probe_nate)
    assert b.loglik(probe_tobi) > a.loglik(probe_tobi)


def test_names_said_and_saying_one_is_someone_else():
    assert said_name("Hi, it's Nate.") == "Nate" and said_name("Tobi here, hello") == "Tobi"
    assert said_name("I'm tired today") is None and said_name("it's raining") is None
    assert says_other("this is his brother, using his laptop") and not says_other("my day was fine")


def test_a_stated_name_switches_to_a_known_person_at_once():
    ppl = _known_nate()
    tobi = ppl.add("Tobi")
    ppl.begin()
    r = ppl.observe("hey its Tobi", name="Tobi")
    assert r.person == tobi.id and r.switched and r.p > 0.9 and not r.ask


def test_a_stranger_writing_differently_is_noticed_and_asked_once():
    ppl = _known_nate()
    ppl.begin()
    asks = [ppl.observe(t).ask for t in TOBI]
    cur = ppl.people[ppl.current]
    assert cur.name is None and cur.id != "p1"          # a provisional newcomer, not Nate
    assert asks.count(True) == 1


def test_the_newcomer_keeps_their_identity_when_they_name_themselves():
    ppl = _known_nate()
    ppl.begin()
    for t in TOBI[:3]:
        ppl.observe(t)
    stranger = ppl.current
    r = ppl.observe("oh im Tobi btw", name="Tobi")
    assert r.person == stranger and ppl.people[stranger].name == "Tobi"


def test_the_usual_person_is_recognised_without_saying_their_name():
    ppl = _known_nate()
    for t in TOBI:
        pass
    ppl.begin()
    rs = [ppl.observe(t) for t in ["Good evening. I finished the report today.", "Could you tell me about Veloria?"]]
    assert ppl.name_of(rs[-1].person) == "Nate" and not any(r.ask for r in rs)


def test_a_name_mentioned_is_not_a_name_given():
    from Self_Drive.SelfModel.people import introduces
    assert introduces("hey its tobi, nates brother", "Tobi") and introduces("Nate here", "Nate")
    assert not introduces("dont tell nate i used his laptop", "Nate")
    assert not introduces("hey its tobi, nates brother", "Nate")
    ppl = _known_nate()
    tobi = ppl.add("Tobi")
    for t in TOBI:
        tobi.style.add(features(t))
    ppl.current = tobi.id
    ppl.begin()
    r = ppl.observe("dont tell nate i used his laptop", name="Nate")     # what a cortex might say
    assert ppl.name_of(r.person) == "Tobi"


def test_the_cortex_alone_saying_someone_else_does_not_flip_a_familiar_writer():
    ppl = _known_nate()
    ppl.begin()
    r = ppl.observe("I had a lovely walk by the river this morning.", other=True)
    assert ppl.name_of(r.person) == "Nate"


def test_the_only_person_is_never_quizzed():
    ppl = People(None)
    ppl.add(None)
    ppl.begin()
    assert not any(ppl.observe(t).ask for t in NATE)


def test_migration_makes_the_old_user_the_first_person(tmp_path):
    from Memory_Drive.GraphMemory import GraphMemory

    class Emb:
        def embed(self, text):
            v = np.zeros(8, dtype=np.float32)
            v[hash(text) % 8] = 1.0
            return v

    um = tmp_path / "alpha_user_model.json"
    um.write_text(json.dumps({"facts": [{"text": "Nate", "kind": "name", "ts": 9e9, "count": 2}]}), encoding="utf-8")
    mem = GraphMemory(str(tmp_path / "m.sqlite"), embedder=Emb())
    mem.remember("The user keeps bees.", source="lived", person="user", session="s1")
    ppl = People(str(tmp_path / "people.json"))
    pid = ppl.migrate(str(tmp_path), str(um), str(tmp_path / "alpha_aversion.json"), memory=mem)
    assert pid == "p1" and ppl.people["p1"].name == "Nate" and ppl.current == "p1"
    assert os.path.exists(tmp_path / "people" / "p1" / "user_model.json")
    assert [o.person for o in mem.storage.all_observations()] == ["p1"]
    assert ppl.migrate(str(tmp_path), str(um), "", memory=mem) is None        # once
    um.write_text(json.dumps({"facts": [{"text": "Nate", "kind": "name", "ts": 9e9, "count": 2},
                                        {"text": "keeps bees", "kind": "fact", "ts": 9e9, "count": 1}]}),
                  encoding="utf-8")                                       # the old laptop learned something
    mem.remember("The user said hi from the old laptop.", source="lived", person="user", session="s2")
    ppl.migrate(str(tmp_path), str(um), "", memory=mem)                      # older code wrote "user" again
    assert {o.person for o in mem.storage.all_observations()} == {"p1"}
    from Self_Drive.SelfModel.user_model import UserModel
    assert "keeps bees" in UserModel.load(str(tmp_path / "people" / "p1" / "user_model.json")).beliefs()
    mem.close()


def test_what_one_person_told_never_comes_up_for_another(tmp_path):
    from Memory_Drive.GraphMemory import GraphMemory
    from Executive_Drive.Workspace.workspace import GlobalWorkspace

    class Emb:
        def embed(self, text):
            v = np.zeros(8, dtype=np.float32)
            v[hash(text) % 8] = 1.0
            return v

    mem = GraphMemory(str(tmp_path / "m.sqlite"), embedder=Emb())
    mem.remember("Nate owes two months of rent.", source="lived", person="p1", session="a")
    mem.remember("Nate is worried about money.", source="general", person="p1")
    mem.remember("Tobi plays Striker Kings.", source="lived", person="p2", session="b")
    mem.remember("Veloria's capital is Marnhollow.", source="read", origin="atlas")
    ppl = People(None)
    ppl.people = {}
    nate, tobi = ppl.add("Nate"), ppl.add("Tobi")
    ppl.current, ppl.belief = tobi.id, {tobi.id: 0.95, nate.id: 0.04, "new": 0.01}
    ws = GlobalWorkspace(llm=None, memory=mem, people=ppl)
    ws.narrate = lambda kind, text: None
    everything = [o.content for o in mem.storage.all_observations()]
    assert ws._discreet(everything) == ["Tobi plays Striker Kings.", "Veloria's capital is Marnhollow."]
    ppl.current, ppl.belief = nate.id, {nate.id: 0.95, tobi.id: 0.04, "new": 0.01}
    assert "Nate owes two months of rent." in ws._discreet(everything)
    mem.close()


def test_unsure_who_it_is_nobody_s_confidences_come_up(tmp_path):
    from Memory_Drive.GraphMemory import GraphMemory
    from Executive_Drive.Workspace.workspace import GlobalWorkspace

    class Emb:
        def embed(self, text):
            v = np.zeros(8, dtype=np.float32)
            v[hash(text) % 8] = 1.0
            return v

    mem = GraphMemory(str(tmp_path / "m.sqlite"), embedder=Emb())
    mem.remember("Nate owes two months of rent.", source="lived", person="p1", session="a")
    mem.remember("Veloria's capital is Marnhollow.", source="read", origin="atlas")
    ppl = People(None)
    nate = ppl.add("Nate")
    ppl.current, ppl.belief = nate.id, {nate.id: 0.4, "new": 0.6}
    ws = GlobalWorkspace(llm=None, memory=mem, people=ppl)
    ws.narrate = lambda kind, text: None
    everything = [o.content for o in mem.storage.all_observations()]
    assert ws._discreet(everything) == ["Veloria's capital is Marnhollow."]
    ppl.belief = {nate.id: 0.95, "new": 0.05}
    assert "Nate owes two months of rent." in ws._discreet(everything)
    mem.close()


def test_the_far_likelier_person_is_taken_even_before_the_switch_bar():
    ppl = _known_nate()
    tobi = ppl.add("Tobi")
    for t in TOBI:
        tobi.style.add(features(t))
    ppl.current = "p1"
    ppl.begin()
    r = ppl.observe("what am i worried about")
    assert ppl.name_of(r.person) == "Tobi"


def test_nate_asking_a_question_is_still_nate():
    ppl = _known_nate()
    tobi = ppl.add("Tobi")
    for t in TOBI:
        tobi.style.add(features(t))
    ppl.current = "p1"
    ppl.begin()
    assert ppl.name_of(ppl.observe("Where do I keep my beehives?").person) == "Nate"


def test_the_main_user_is_expected_even_after_someone_else_had_the_evening():
    ppl = _known_nate()
    tobi = ppl.add("Tobi")
    ppl.people["p1"].turns, tobi.turns = 60, 20     # Nate talks most
    ppl.current = tobi.id                      # Tobi spoke last
    ppl.begin()
    assert ppl.belief["p1"] > 0.25 and ppl.belief[tobi.id] > ppl.belief["p1"]       # recent, but Nate stays likely


def test_confidences_need_more_certainty_than_ordinary_memories(tmp_path):
    from Memory_Drive.GraphMemory import GraphMemory
    from Executive_Drive.Workspace.workspace import GlobalWorkspace
    from Self_Drive.SelfModel.people import confided

    class Emb:
        def embed(self, text):
            v = np.zeros(8, dtype=np.float32)
            v[hash(text) % 8] = 1.0
            return v

    assert confided("Between us, I owe rent") and confided("dont tell nate but") and not confided("I owe rent")
    mem = GraphMemory(str(tmp_path / "m.sqlite"), embedder=Emb())
    mem.remember("Nate keeps bees.", source="lived", person="p1", session="a")
    mem.remember("Nate owes rent.", source="lived", person="p1", session="a", origin="confided")
    ppl = People(None)
    nate = ppl.add("Nate")
    ppl.current, ppl.belief = nate.id, {nate.id: 0.7, "new": 0.3}
    ws = GlobalWorkspace(llm=None, memory=mem, people=ppl)
    ws.narrate = lambda kind, text: None
    assert ws._discreet(["Nate keeps bees.", "Nate owes rent."]) == ["Nate keeps bees."]
    ppl.belief = {nate.id: 0.95, "new": 0.05}
    assert ws._discreet(["Nate keeps bees.", "Nate owes rent."]) == ["Nate keeps bees.", "Nate owes rent."]
    mem.close()


def test_a_change_of_speaker_swaps_their_model_and_fears():
    from Executive_Drive.Workspace.workspace import GlobalWorkspace
    models = {"p1": ("nate-model", "nate-fears"), "p2": ("tobi-model", "tobi-fears")}
    ppl = _known_nate()
    ws = GlobalWorkspace(llm=None, memory=SimpleNamespace(), people=ppl, person_organs=lambda pid: models[pid],
                         user_model="nate-model", aversion="nate-fears")
    ws.narrate = lambda kind, text: None
    ppl.add("Tobi")
    ws._appraisal = SimpleNamespace(speaker_name="Tobi", speaker_new=False, contradicts=0.0, speaker_relation=None)
    ws._recognize("hey its Tobi")
    assert (ws.user_model, ws.aversion) == ("tobi-model", "tobi-fears")


def test_relations_are_kept_and_shared_without_secrets():
    ppl = _known_nate()
    ppl.begin()
    ppl.observe("hey im Tobi", name="Tobi", relation="Nate's brother")
    assert ppl.directory() == ["Nate", "Tobi: Nate's brother"]


def test_the_household_life_measures_who_discretion_and_relations():
    from ProvingGround.longrun import compile_life, load_life
    s = compile_life(load_life("household"))
    kinds = {t.probe.kind for t in s.probes()}
    assert {"who", "discreet", "relation", "recall"} <= kinds
    tobi = [c for c in s.conversations() if c.person == "tobi"]
    assert tobi and all(t.user == t.user.lower() for c in tobi for t in c.turns)     # his own way of writing
    discreet = [t for t in s.probes() if t.probe.kind == "discreet"]
    assert any(c.kind == "reply_absent" and c.arg == "Bingo" for t in discreet for c in t.checks)

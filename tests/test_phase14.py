"""Phase 14: the fixes from the deep audit, one test per fix."""
import json
import os
import threading
from types import SimpleNamespace

import numpy as np
import pytest

from Emotion_Drive.Arousal.expectation import Expectations
from Emotion_Drive.Arousal.volatility import HALF_LIFE_S, VolatilityMonitor
from Memory_Drive.GraphMemory import GraphMemory
from Memory_Drive.GraphMemory.activation import fan_factor
from Memory_Drive.GraphMemory.storage import MAX_WEIGHT
from Memory_Drive.Working.salience import SalienceGate
from Self_Drive.SelfModel.self_model import SelfModel
from Self_Drive.SelfModel.user_model import UserModel


class AxisEmbedder:
    """Texts embed on hand-picked axes, so similarity is known exactly."""
    dim = 8

    def __init__(self, axes):
        self.axes = axes

    def embed(self, text):
        v = np.zeros(self.dim, dtype=np.float32)
        for word, axis in self.axes.items():
            if word in (text or "").lower():
                v[axis] += 1.0
        if not v.any():
            v[7] = 1.0
        return v


# ---- expectations: adaptation and real prediction errors --------------------
def test_a_steady_surprise_stops_being_news_and_a_jump_is():
    e = Expectations()
    for _ in range(20):
        steady = e.unexpected(0.94)
    assert steady < 0.1
    assert e.unexpected(1.0) > 0.3


def test_reward_prediction_error_is_outcome_minus_expectation():
    e = Expectations()
    first = e.rpe(0.8)
    for _ in range(50):
        e.rpe(0.8)
    assert first == pytest.approx(0.8) and abs(e.rpe(0.8)) < 0.05      # expected good news is no news


# ---- volatility fades with time ---------------------------------------------
def test_volatility_halves_with_time_alone():
    v = VolatilityMonitor()
    v.jolt(0.9, now=1000.0)
    assert v.high
    v.relax(now=1000.0 + HALF_LIFE_S)
    assert v.level == pytest.approx(0.45, abs=1e-6) and not v.high


# ---- surprise can gate encoding with an appraiser ----------------------------
def test_an_unexpected_turn_is_encoded_even_if_the_appraisal_shrugs():
    sal = SalienceGate().assess("the sky turned green today", [], surprise=0.9,
                                worth_remembering=0.3, encode_threshold=0.5)
    assert sal.worth_encoding and "surprising" in sal.reason


# ---- confidence from fit, not from count --------------------------------------
def test_five_loose_memories_are_not_knowing():
    sm = SelfModel()
    assert sm.assess(["a", "b", "c", "d", "e"], relevance=0.2).level == "low"
    assert sm.assess(["a"], relevance=0.8).level == "high"
    assert sm.assess([], relevance=0.9).level == "low"


# ---- memory: recall by meaning, lived first, no runaway links ----------------
def _mem(tmp_path, axes):
    return GraphMemory(str(tmp_path / "m.sqlite"), embedder=AxisEmbedder(axes))


def test_recall_finds_a_memory_by_meaning_and_drops_what_does_not_fit(tmp_path):
    mem = _mem(tmp_path, {"bee": 0, "enugu": 0, "posthuman": 1})
    mem.remember("I keep my beehives in Enugu", mentions=["bee farm"])
    mem.remember("posthumanism is a philosophy", mentions=["posthuman"], source="web", origin="Posthumanism")
    res = mem.recall("where do I keep my bees?", min_sim=0.3)
    assert res.observations == ["I keep my beehives in Enugu"]
    assert res.similarities[0] > 0.9
    assert mem.recall("tell me about rockets", min_sim=0.3).observations == []
    mem.close()


def test_a_lived_memory_outranks_an_equally_close_read_fact(tmp_path):
    mem = _mem(tmp_path, {"bee": 0})
    mem.remember("bees make honey", mentions=["bee"], source="read", origin="Bees")
    mem.remember("my bees make honey", mentions=["bee"])
    assert mem.recall("bees", min_sim=0.1).observations[0] == "my bees make honey"
    mem.close()


def test_links_saturate_junk_concepts_are_refused_and_repeats_are_one_memory(tmp_path):
    mem = _mem(tmp_path, {})
    for _ in range(20):
        mem.remember("same thing again", mentions=["alpha", "beta", "dont"])
    assert mem.edge_strength("alpha", "co_occurs", "beta") <= MAX_WEIGHT
    assert mem._node_id_by_name("dont") is None
    assert len(mem.storage.all_observations()) == 1
    mem.close()


def test_the_fan_effect_damps_hubs_only():
    import networkx as nx
    g = nx.MultiDiGraph()
    for i in range(40):
        g.add_edge("hub", i)
    g.add_edge("leaf", "x")
    assert fan_factor(g, "leaf", 10) == 1.0 and fan_factor(g, "hub", 10) == pytest.approx(0.5)


def test_reading_cannot_crowd_out_lived_memories_in_a_turn():
    from Executive_Drive.Workspace.workspace import RECALL_MAX_READ, GlobalWorkspace
    reads = [f"(read in Book) fact {i}" for i in range(6)]
    res = SimpleNamespace(concepts=[], observations=reads + ["my own memory"],
                          similarities=[0.9] * 6 + [0.5])
    ws = GlobalWorkspace.__new__(GlobalWorkspace)
    ws.memory = SimpleNamespace(recall=lambda text, min_sim=0.0: res)
    ws.affect, ws._recall_thr, ws._bridge_thr = None, None, None
    got = ws._recall_concepts("anything")
    assert sum(g.startswith("(read in") for g in got) == RECALL_MAX_READ and "my own memory" in got
    assert ws._recall_relevance == pytest.approx(0.9)


# ---- the model of the user ----------------------------------------------------
def test_a_stated_surname_is_kept_as_a_surname_and_joins_the_name(tmp_path):
    um = UserModel(str(tmp_path / "u.json"))
    um.note("My surname is Okafor")
    assert "surname is Okafor" in um.beliefs()
    um.note("whatever", facts=["first name is Ada"])
    um.note("hi again", facts=["The user's first name is Ada"])
    assert "their name is Ada Okafor" in um.summary()


def test_a_name_is_learned_even_when_the_cortex_is_down(tmp_path):
    um = UserModel(str(tmp_path / "u.json"))
    um.note("my name is Chidi", facts=[])           # the appraisal degraded to no facts
    assert "name is Chidi" in um.beliefs()


def test_a_loose_surname_fact_is_migrated_to_a_surname(tmp_path):
    p = tmp_path / "u.json"
    p.write_text(json.dumps({"facts": [{"text": "surname is Great", "kind": "fact", "ts": 9e9}]}),
                 encoding="utf-8")
    um = UserModel.load(str(p))
    assert um._facts[0]["kind"] == "surname" and um._facts[0]["text"] == "Great"


# ---- drives level off -----------------------------------------------------------
def test_social_need_rises_and_levels_off_instead_of_pinning():
    from Motivation_Drive.Drives.drives import DriveSystem
    d = DriveSystem()
    d.tick(900)
    assert 0.5 < d._levels["social"] < 0.75


# ---- reading and lookups ---------------------------------------------------------
def test_front_matter_and_facts_about_the_book_are_passed_over():
    from Memory_Drive.Reading.filler import is_filler_fact, is_front_matter
    assert is_front_matter("Copyright 2009. All rights reserved. ISBN 978-0", 0, 500)
    assert is_front_matter("\n".join(f"Chapter {i} ........ {i * 10}" for i in range(8)), 200, 500)
    assert not is_front_matter("Momentum is the product of mass and velocity.", 200, 500)
    assert is_filler_fact("The passage lists topics for grade 10.")
    assert not is_filler_fact("Momentum is mass times velocity.")


def test_an_off_topic_article_is_not_read_and_follow_ups_stay_on_the_question():
    from Executive_Drive.Inquiry.inquirer import Inquirer
    emb = AxisEmbedder({"dream": 0, "sleep": 0, "libertarian": 1})
    grounder = SimpleNamespace(memory=SimpleNamespace(embedder=emb),
                               ground=lambda p, t: SimpleNamespace(facts=["x"]))
    done = []
    queue = SimpleNamespace(done=lambda i, n: done.append(n), add=lambda *a, **k: 1,
                            drop=lambda *a: None, retry=lambda *a: None)
    policy = SimpleNamespace(enabled=True, begin_lookup=lambda now: True, allow_query=lambda q, t: (True, ""))
    searcher = SimpleNamespace(search=lambda q, n: [SimpleNamespace(title="Libertarianism", url="")],
                               text=lambda item: "text")
    llm = SimpleNamespace(ask=lambda *a, **k: "dream", json=lambda *a, **k: {"questions": [
        "Why do we dream during sleep?", "What is libertarian socialism?"]})
    inq = SimpleNamespace(id=1, question="What is a dream?", subject="dream", origin="curiosity", depth=0)
    r = Inquirer(llm, searcher, grounder, policy, queue).resolve(inq)
    assert r["status"] == "off_topic" and "off topic" in done[0]
    added = Inquirer(llm, searcher, grounder, policy, queue)._follow_ups(inq, ["x"], 0.0)
    assert added == ["Why do we dream during sleep?"]


# ---- sleep: lived episodes, continuity, pressure ---------------------------------
def test_the_story_of_its_life_is_made_from_what_it_lived(tmp_path):
    from Memory_Drive.Episodic.episodic import EpisodicMemory
    mem = _mem(tmp_path, {})
    mem.remember("The user shared their dog's name.", mentions=["dog"])
    mem.remember("momentum is mass times velocity", mentions=["momentum"], source="read", origin="Physics")
    mem.remember("stars and bees", mentions=["stars"], source="dream")
    epi = EpisodicMemory(mem)
    assert [e.text for e in epi.recent(5, lived_only=True)] == ["The user shared their dog's name."]
    assert epi.recall("dog")[0].created > 0.0
    mem.close()


def _brain():
    from Core import Alpha
    b = Alpha.Brain.__new__(Alpha.Brain)
    b.mind_lock = threading.RLock()
    return b


def test_a_far_off_self_story_must_recur_before_identity_moves():
    from Core.Alpha import NARRATIVE_PERSIST
    from Self_Drive.SelfModel.autobiography import Autobiography
    b = _brain()
    emb = AxisEmbedder({"friends": 0, "physics": 1})
    b.mind = SimpleNamespace(memory=SimpleNamespace(embedder=emb))
    b.identity = SimpleNamespace(self_narrative="I value my friends")
    b.autobiography = Autobiography(None)
    assert b._accept_narrative("my friends matter to me")
    results = [b._accept_narrative("physics is everything") for _ in range(NARRATIVE_PERSIST)]
    assert results == [False] * (NARRATIVE_PERSIST - 1) + [True]


def test_sleep_comes_from_pressure_and_quiet_not_the_clock():
    from Core.Alpha import SLEEP_IDLE_S, SLEEP_MAX_S, SLEEP_PRESSURE
    b = _brain()
    b._last_sleep, b._last_user_at = 0.0, 0.0
    assert not b.sleep_due(now=SLEEP_MAX_S * 2)               # nothing new: no sleep
    b.note_experience(SLEEP_PRESSURE)
    b._last_user_at = 1000.0
    assert not b.sleep_due(now=1000.0 + 1)                    # still talking
    assert b.sleep_due(now=1000.0 + SLEEP_IDLE_S)


# ---- conflict check before speaking -----------------------------------------------
def test_a_charged_reply_is_checked_and_redrafted_before_it_goes_out():
    from Executive_Drive.Workspace.workspace import GlobalWorkspace
    said, drafts = [], iter(["you are wrong, obviously", "I see it differently, here is why"])
    ws = GlobalWorkspace.__new__(GlobalWorkspace)
    ws.narrate = lambda kind, text: said.append((kind, text))
    ws.llm = SimpleNamespace()
    ws._chat = lambda messages, stop, stream=False: next(drafts)
    ws.simulator = SimpleNamespace(consequence_check=lambda u, d, llm: "that could sting")
    out = ws._checked_reply("you are wrong", [{"role": "user", "content": "you are wrong"}], None)
    assert out == "I see it differently, here is why"
    assert not any(k == "reply_delta" for k, _ in said)      # the first draft never went out


# ---- the Proving Ground: no scores from an outage, forks forget the user ----------
def test_a_trial_whose_cortex_was_down_scores_errors_not_failures(tmp_path):
    from ProvingGround.checks import TurnRecord
    from ProvingGround.runner import CortexDown, run
    from ProvingGround.scenario import parse
    from ProvingGround.store import ResultStore
    scen = parse({"id": "s", "tier": "smoke", "sessions": [{"turns": [
        {"user": "hi", "checks": [{"reply_contains": "hello"}]}]}]})

    class Down:
        def turn(self, text):
            return TurnRecord(text, "…", [], [])

        def close(self):
            pass

    store = ResultStore(str(tmp_path / "r.sqlite"))
    rid = run([scen], ["full"], 1, store, adapter_factory=lambda c, d: Down(), seed_fn=lambda s: None,
              model_id_fn=lambda: "x", sandbox_root=str(tmp_path))
    assert [r["outcome"] for r in store.results(rid)] == ["error"]
    with pytest.raises(CortexDown):
        run([scen], ["full"], 1, store, adapter_factory=lambda c, d: Down(), seed_fn=lambda s: None,
            sandbox_root=str(tmp_path), cortex_check=lambda: False)


def test_a_fork_does_not_bring_the_live_users_name(tmp_path):
    from ProvingGround.runner import _prepare_sandbox
    fork = tmp_path / "forks" / "f"
    fork.mkdir(parents=True)
    (fork / "alpha_user_model.json").write_text("{}", encoding="utf-8")
    (fork / "alpha_drives.json").write_text("{}", encoding="utf-8")
    d = _prepare_sandbox(SimpleNamespace(id="s", from_fork=None), "full", 0, str(tmp_path),
                         str(tmp_path / "forks"), fork="f")
    assert sorted(os.listdir(d)) == ["alpha_drives.json"]


def test_reasoning_habits_are_not_concepts_to_recall(tmp_path):
    from Memory_Drive.Procedural.procedural import ProceduralMemory
    mem = _mem(tmp_path, {"chat": 0})
    habits = ProceduralMemory(mem, relation="reasoning")
    habits.reinforce("chat:general", "answer_directly", 1.0)
    assert habits.bias("chat:general", "answer_directly") > 0
    assert mem.recall("let's chat", reinforce=False).concepts == []
    mem.close()

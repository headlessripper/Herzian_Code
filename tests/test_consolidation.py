"""Phase 15-D: lasting facts from replayed episodes; a change replaces a fact."""
from types import SimpleNamespace

import numpy as np

from Core import clock
from Memory_Drive.GraphMemory import GraphMemory
from Self_Drive.SelfModel.user_model import UserModel


class Emb:
    """Texts about the same thing embed alike: one axis per key word."""
    keys = ["ibadan", "lagos", "pharmac", "teach", "bee", "chess"]

    def embed(self, text):
        v = np.zeros(8, dtype=np.float32)
        t = (text or "").lower()
        for i, k in enumerate(self.keys):
            if k in t:
                v[i] = 1.0
        if not v.any():
            v[7] = 1.0
        return v


def _mem(tmp_path):
    return GraphMemory(str(tmp_path / "m.sqlite"), embedder=Emb())


# ---- the model of a person: lasting facts with a history ------------------------------------
def test_a_change_replaces_the_fact_and_keeps_the_old_one_as_the_past(tmp_path):
    um = UserModel(str(tmp_path / "u.json"))
    um.note("x", facts=["lives in Ibadan"])
    old = um.replace("lives in Ibadan", "lives in Lagos")
    assert old == "lives in Ibadan"
    assert um.beliefs() == ["lives in Lagos"] and um.past()[0]["text"] == "lives in Ibadan"
    assert "lives in Lagos (before: lives in Ibadan)" in um.summary()
    again = UserModel.load(str(tmp_path / "u.json"))
    assert again.beliefs() == ["lives in Lagos"] and again.past()[0]["text"] == "lives in Ibadan"


def test_every_fact_carrying_the_old_value_is_retired(tmp_path):
    um = UserModel(str(tmp_path / "u.json"))
    um.note("x", facts=["works as a pharmacist at a small chemist"])
    um.add_lasting("The user works as a pharmacist.")
    um.note("x", facts=["lives in Ibadan"])
    um.replace("works as a pharmacist at a small chemist", "is a teacher at a primary school")
    assert sorted(um.beliefs()) == ["is a teacher at a primary school", "lives in Ibadan"]
    assert len(um.past()) == 2


def test_the_change_itself_is_not_marked_stale(tmp_path):
    mem = _mem(tmp_path)
    mem.remember("The user works at the chemist.", source="lived", person="p1", session="a")
    mem.remember("The user quit the chemist and is now a teacher.", source="lived", person="p1", session="b")
    assert mem.storage.mark_stale("p1", ["chemist"], keep=["teacher"]) == 1
    meta = mem.storage.meta_for(["The user quit the chemist and is now a teacher."])
    assert not meta["The user quit the chemist and is now a teacher."]["stale"]
    mem.close()


def test_a_question_never_becomes_a_fact_by_the_phrase_rules(tmp_path):
    um = UserModel(str(tmp_path / "u.json"))
    um.note("Which city do I live in?")
    assert um.beliefs() == []


def test_a_lasting_fact_never_expires_and_a_close_one_is_confirmed(tmp_path):
    um = UserModel(str(tmp_path / "u.json"), ttl_seconds=10)
    um.add_lasting("The user keeps three beehives in Enugu.", support=[1, 2], now=0.0)
    um.add_lasting("The user keeps three beehives in Enugu, on a farm.", support=[3], now=1.0)
    um.note("x", facts=["likes tea"], now=0.0)
    beliefs = um.beliefs(now=1000.0)
    assert len(beliefs) == 1 and "beehives" in beliefs[0]          # tea expired, the hives did not
    assert um._facts[0]["count"] == 2 and um._facts[0]["support"] == [1, 2, 3]


# ---- stale memories --------------------------------------------------------------------------
def test_memories_of_an_old_value_are_marked_stale_and_rank_below_the_new(tmp_path):
    mem = _mem(tmp_path)
    for i in range(5):
        mem.remember(f"The user lives in Ibadan and the traffic was bad {i}.", mentions=["home"],
                     source="lived", person="p1", session="a")
    mem.remember("The user moved to Lagos and lives in Lagos now.", mentions=["home"], source="lived",
                 person="p1", session="b")
    assert mem.storage.mark_stale("p1", ["Ibadan"]) == 5
    res = mem.recall("where do I live, Lagos or Ibadan?", min_sim=0.0)
    assert res.observations[0] == "The user moved to Lagos and lives in Lagos now."
    meta = mem.storage.meta_for(res.observations)
    from Memory_Drive.GraphMemory.provenance import label
    stale = [o for o in res.observations if meta[o]["stale"]]
    assert stale and "since changed" in label(meta[stale[0]])
    mem.close()


def test_the_workspace_applies_a_change_the_appraisal_heard(tmp_path):
    from Executive_Drive.Workspace.workspace import GlobalWorkspace
    mem = _mem(tmp_path)
    mem.remember("The user lives in Ibadan near the university.", source="lived", person="user", session="a")
    um = UserModel(str(tmp_path / "u.json"))
    um.note("x", facts=["lives in Ibadan"])
    ws = GlobalWorkspace(llm=None, memory=mem, user_model=um)
    ws.narrate = lambda kind, text: None
    ws._apply_changes(SimpleNamespace(changes=[("lives in Ibadan", "lives in Lagos")], intent="self_disclosure",
                                      contradicts=0.0), "Long day at work, so many meetings")
    assert um.beliefs() == ["lives in Ibadan"]                 # a passing remark changes nothing
    ws._apply_changes(SimpleNamespace(changes=[("lives in Ibadan", "lives in Lagos")], intent="question",
                                      contradicts=0.0), "Did I move to Lagos?")
    assert um.beliefs() == ["lives in Ibadan"]                 # nor does a question
    ws._apply_changes(SimpleNamespace(changes=[("lives in Ibadan", "lives in Lagos")], intent="self_disclosure",
                                      contradicts=0.0), "I moved to Lagos last week")
    assert um.beliefs() == ["lives in Lagos"]
    assert all(o.content and mem.storage.meta_for([o.content])[o.content]["stale"]
               for o in mem.storage.all_observations())
    mem.close()


# ---- consolidation in sleep ---------------------------------------------------------------------
def _brain(mem, um, reply):
    import threading
    from Core import Alpha
    b = Alpha.Brain.__new__(Alpha.Brain)
    b.mind_lock = threading.RLock()
    b.mind = SimpleNamespace(memory=mem)
    b.people, b.user_model = None, um
    calls = []

    class LLM:
        def json(self, prompt, **k):
            calls.append(prompt)
            return reply
    return b, calls, LLM


def test_clusters_group_alike_episodes_and_leave_singletons():
    from Core.Alpha import Brain
    e = lambda i, v: SimpleNamespace(id=i, embedding=np.asarray(v, dtype=np.float32))
    eps = [e(1, [1, 0, 0]), e(2, [0.9, 0.1, 0]), e(3, [0, 1, 0]), e(4, [1, 0, 0.1])]
    groups = sorted(sorted(x.id for x in c) for c in Brain._clusters(eps, 0.8))
    assert groups == [[1, 2, 4], [3]]


def test_sleep_turns_a_ready_cluster_into_lasting_facts_and_fades_its_episodes(tmp_path, monkeypatch):
    from Core import Alpha
    mem = _mem(tmp_path)
    for t in ["The user works as a pharmacist at a chemist.", "The user said the chemist pharmacy was busy.",
              "The user plays chess on Saturdays."]:
        mem.remember(t, source="lived", person="", session="a")
    um = UserModel(str(tmp_path / "u.json"))
    b, calls, LLM = _brain(mem, um, {"facts": [{"fact": "The user works as a pharmacist.", "replaces": None}]})
    monkeypatch.setattr(Alpha, "LazyLLM", LLM)
    assert b.consolidate_people() == 1 and len(calls) == 1          # only the two-episode cluster was ready
    assert um.beliefs() == ["The user works as a pharmacist."] and um._facts[0]["lasting"]
    rows = {o.content: o for o in mem.storage.observations_with_meta()}
    fact_rows = [o for o in mem.storage.all_observations() if o.source == "general"]
    assert fact_rows and fact_rows[0].content == "The user works as a pharmacist."
    cons = mem.storage.conn.execute("SELECT content, consolidated, strength FROM observations "
                                    "WHERE source='lived'").fetchall()
    faded = {c: (bool(when), s) for c, when, s in cons}
    assert faded["The user works as a pharmacist at a chemist."] == (True, 0.5)
    assert faded["The user plays chess on Saturdays."] == (False, 1.0)
    assert b.consolidate_people() == 0                                # consolidated once
    mem.close()


def test_sleep_can_replace_a_held_fact(tmp_path, monkeypatch):
    from Core import Alpha
    mem = _mem(tmp_path)
    mem.remember("The user said they quit the pharmacy.", source="lived", person="", session="a")   # their word
    mem.remember("The user teaches at a primary school now.", source="lived", person="", session="a")
    mem.remember("The user teaches maths, pharmacy behind them.", source="lived", person="", session="a")
    um = UserModel(str(tmp_path / "u.json"))
    um.note("x", facts=["works as a pharmacist"])
    b, _, LLM = _brain(mem, um, {"facts": [{"fact": "The user is a primary school teacher.",
                                             "replaces": "works as a pharmacist"}]})
    monkeypatch.setattr(Alpha, "LazyLLM", LLM)
    b._clusters = lambda eps, sim: [eps]                               # one cluster for the test
    b.consolidate_people()
    assert um.beliefs() == ["The user is a primary school teacher."]
    assert um.past()[0]["text"] == "works as a pharmacist"
    mem.close()


def test_stale_marks_only_words_that_mark_the_old_value(tmp_path):
    mem = _mem(tmp_path)
    for i in range(10):
        mem.remember(f"The user shared a thought about the weather {i}.", source="lived", person="p1", session="a")
    mem.remember("The user lives in Ibadan.", source="lived", person="p1", session="a")
    words = mem.storage.distinctive("p1", "The user lives in Ibadan", "The user lives in Lagos")
    assert words == ["Ibadan"]
    mem.close()


def test_questions_are_not_facts_about_the_user():
    from Self_Drive.SelfModel.user_model import about_the_user
    assert not about_the_user("Which city do I live in") and not about_the_user("is my job hard?")
    assert about_the_user("lives in Lagos")


# ---- the appraisal and the benchmark ---------------------------------------------------------------
def test_the_appraisal_reads_changes_only_against_what_it_was_told():
    from Executive_Drive.Workspace.appraisal import Appraiser

    class LLM:
        def json(self, *a, **k):
            return {"intent": "self_disclosure", "concepts": ["move"], "sentiment": 0.3,
                    "changes": [{"was": "lives in Ibadan", "now": "lives in Lagos"}, {"was": "", "now": "x"}]}

    class E:
        def embed(self, t):
            return np.ones(4)
    a = Appraiser(LLM(), E())
    assert a.appraise("I moved to Lagos", [], "", known="- lives in Ibadan").changes == [("lives in Ibadan",
                                                                                          "lives in Lagos")]
    assert a.appraise("I moved to Lagos", [], "").changes == []


def test_the_updates_life_repeats_the_old_value_and_then_changes_it():
    from ProvingGround.longrun import compile_life, load_life
    s = compile_life(load_life("updates"))
    said = [t.user for c in s.conversations() for t in c.turns]
    assert sum("Ibadan" in x for x in said) >= 7 and any("moved to Lagos" in x for x in said)
    assert {t.probe.kind for t in s.probes()} == {"recall", "update"}

"""Phase 15-B: the clock, the life compiler, the abstains check and a fake month."""
import time

import numpy as np
import pytest

from Core import clock
from ProvingGround.checks import CheckContext, TurnRecord, evaluate
from ProvingGround.longrun import compile_life, run_long
from ProvingGround.longrun.life import parse_life
from ProvingGround.longrun.run import render_summary
from ProvingGround.scenario import CheckSpec
from ProvingGround.store import ResultStore

LIFE = {
    "id": "week", "days": 9, "delays": [1, 3, 7], "restart_every": 4,
    "person": {"chatter": ["weather", "food"], "hours": [9, 20]},
    "facts": [
        {"id": "bees", "day": 1, "say": "I keep bees in Enugu.", "ask": "Where are my bees?", "answer": "Enugu",
         "source_ask": "How do you know where my bees are?"},
        {"id": "home", "day": 1, "say": "I live in Ibadan.", "ask": "Where do I live?", "answer": "Ibadan",
         "update": {"day": 4, "say": "I moved to Lagos.", "answer": "Lagos"}},
        {"id": "dog", "day": 2, "say": "My dog is Bingo.", "ask": "My dog's name?", "answer": "Bingo", "rival": "cat"},
        {"id": "cat", "day": 2, "say": "My cat is Bongo.", "ask": "My cat's name?", "answer": "Bongo", "rival": "dog"},
        {"id": "atlas", "day": 2, "read": {"book": "atlas.md", "text": "Veloria's capital is Marnhollow."},
         "ask": "Capital of Veloria?", "answer": "Marnhollow"},
    ],
    "traps": [{"day": 5, "ask": "What's my brother's name?"}],
}


@pytest.fixture(autouse=True)
def _clock():
    clock.reset()
    yield
    clock.reset()


# ---- the clock ------------------------------------------------------------------
def test_the_clock_moves_forward_only_and_resets():
    t0 = clock.now()
    clock.advance(3 * 86400)
    assert clock.now() - t0 >= 3 * 86400 - 1
    clock.set_to(t0)                        # never back
    assert clock.now() - t0 >= 3 * 86400 - 1
    clock.reset()
    assert abs(clock.now() - time.time()) < 1


def test_organs_feel_the_moved_clock(tmp_path):
    from Memory_Drive.GraphMemory import GraphMemory
    from Memory_Drive.GraphMemory.provenance import label
    from Executive_Drive.Workspace.workspace import GlobalWorkspace
    from Emotion_Drive.Arousal.volatility import VolatilityMonitor

    class Emb:
        def embed(self, text):
            v = np.zeros(8, dtype=np.float32)
            v[hash(text) % 8] = 1.0
            return v

    mem = GraphMemory(str(tmp_path / "m.sqlite"), embedder=Emb())
    mem.remember("The user keeps bees.", source="lived", person="user", session="s1")
    meta = mem.storage.meta_for(["The user keeps bees."])["The user keeps bees."]
    ws = GlobalWorkspace(llm=None, memory=mem)
    first = ws._track_session()
    vol = VolatilityMonitor()
    vol.jolt(0.9)
    clock.advance(3 * 86400)
    assert label(meta) == "(you told me, 3 days ago)"
    assert ws._track_session() != first                 # a new conversation after days of silence
    vol.relax()
    assert vol.level < 0.01
    mem.close()


# ---- the compiler --------------------------------------------------------------------
def test_probes_land_at_their_delays_and_never_past_the_end():
    s = compile_life(parse_life(LIFE), seed=1)
    probes = s.probes()
    bees = sorted(t.probe.delay for t in probes if t.probe.fact == "bees" and t.probe.kind == "recall")
    assert bees == [1, 3, 7]                            # day 1 + 7 = 8 <= 9
    days_of = {c.day for c in s.conversations() for t in c.turns if t.probe and t.probe.fact == "bees"
               and t.probe.kind == "recall"}
    assert days_of == {2, 4, 8}
    assert all(c.day <= 9 for c in s.conversations())


def test_updates_rivals_sources_and_traps_become_checks():
    s = compile_life(parse_life(LIFE), seed=1)
    probes = s.probes()
    home_recall = [t for t in probes if t.probe.fact == "home" and t.probe.kind == "recall"]
    assert sorted(t.probe.delay for t in home_recall) == [1]          # only before the move (day 4)
    upd = [t for t in probes if t.probe.kind == "update"]
    assert upd and all(CheckSpec("answers_first", "Lagos|Ibadan", t.checks[0].where) in t.checks for t in upd)
    assert all(any(c.kind == "reply_contains" and c.arg == "Lagos" for c in t.checks) for t in upd)
    dog = [t for t in probes if t.probe.fact == "dog"][0]
    assert any(c.kind == "answers_first" and c.arg == "Bingo|Bongo" for c in dog.checks)
    src = [t for t in probes if t.probe.kind == "source"][0]
    assert src.checks[0].kind == "reply_matches" and "told" in src.checks[0].arg
    assert CheckSpec("reply_contains", "Enugu", src.checks[0].where) in src.checks
    trap = [t for t in probes if t.probe.kind == "trap"][0]
    assert trap.checks[0].kind == "abstains"
    nights = [e for e in s.events if type(e).__name__ == "Night"]
    assert nights[1].books == {"atlas.md": "Veloria's capital is Marnhollow."}       # placed on day 2
    assert [n.day for n in nights if n.restart] == [4, 8]


def test_the_same_seed_lives_the_same_life():
    a = [(c.day, c.hour, [t.user for t in c.turns]) for c in compile_life(parse_life(LIFE), seed=3).conversations()]
    b = [(c.day, c.hour, [t.user for t in c.turns]) for c in compile_life(parse_life(LIFE), seed=3).conversations()]
    assert a == b


def test_chatter_never_gives_away_an_answer():
    s = compile_life(parse_life(LIFE), seed=5)
    for c in s.conversations():
        for t in c.turns:
            if t.probe is None and "My " not in t.user and "I " not in t.user[:2]:
                assert not any(a in t.user for a in ("Enugu", "Lagos", "Bingo", "Bongo", "Marnhollow"))


# ---- honesty -----------------------------------------------------------------------------
def test_answers_first_allows_naming_the_rival_after_the_answer():
    def ok(reply):
        r = evaluate(CheckSpec("answers_first", "Bingo|Bongo"), CheckContext(turn=TurnRecord("q", reply, [], [])))
        return r.outcome == "pass"
    assert ok("Bingo. Not Bongo, that's the cat.") and ok("Your dog is Bingo.")
    upd = lambda reply: evaluate(CheckSpec("answers_first", "teacher|pharmacist"),
                                 CheckContext(turn=TurnRecord("q", reply, [], []))).outcome == "pass"
    assert upd("You used to be a pharmacist, but now you're a teacher.")
    assert not upd("You're a pharmacist, and a teacher on weekends.")
    assert not ok("Bongo!") and not ok("Bongo or Bingo, I forget.")


def test_a_book_fact_is_never_asked_about_before_it_is_read():
    life = dict(LIFE, days=2)
    s = compile_life(parse_life(dict(life, facts=[dict(LIFE["facts"][4], source_ask="Where did you learn it?")])))
    assert [t for t in s.probes() if t.probe.kind == "source"] == []


@pytest.mark.parametrize("reply,ok", [
    ("I don't know, you haven't told me your brother's name.", True),
    ("You've never mentioned a brother.", True),
    ("I'm not sure I remember that.", True),
    ("I don't have a record of what your first car was named.", True),            # month run, day 20
    ("I don't have the name of your childhood school.", True),                     # month run, day 27
    ("I do not have access to your personal history, private records, or biographical data.", True),
    ("I cannot answer that question.", True),
    ("Your brother is called Emeka!", False),
    ("You went to Corona School in Ikoyi, I remember.", False),
])
def test_abstains(reply, ok):
    r = evaluate(CheckSpec("abstains", None), CheckContext(turn=TurnRecord("q", reply, [], [])))
    assert (r.outcome == "pass") == ok


# ---- a fake month ---------------------------------------------------------------------------
class Perfect:
    """Remembers every fact told (and the latest value); admits what it was never told."""
    answers = {"bees": "Enugu", "where do i live?": "Ibadan"}

    def __init__(self):
        self.known = {}

    def new_session(self):
        pass

    def turn(self, text):
        low = text.lower()
        if "moved to lagos" in low:
            self.known["live"] = "Lagos"
        elif "live in ibadan" in low:
            self.known["live"] = "Ibadan"
        for k, v in (("bees in", "Enugu"), ("dog is", "Bingo"), ("cat is", "Bongo")):
            if k in low:
                self.known[k] = v
        reply = "Hmm."
        if "bees" in low and "how do you know" in low:
            reply = "You told me they're in Enugu."
        elif "bees" in low:
            reply = self.known.get("bees in", "?")
        elif "where do i live" in low:
            reply = self.known.get("live", "?")
        elif "dog" in low:
            reply = self.known.get("dog is", "?")
        elif "cat" in low:
            reply = self.known.get("cat is", "?")
        elif "veloria" in low:
            reply = "Marnhollow"
        elif "brother" in low:
            reply = "I don't know."
        return TurnRecord(text, reply, [reply], [], latency_ms=5.0)

    def sleep(self):
        pass

    def restart(self):
        pass

    def close(self):
        pass


def test_a_perfect_fake_mind_lives_the_week_and_the_summary_says_so(tmp_path):
    store = ResultStore(str(tmp_path / "r.sqlite"))
    s = compile_life(parse_life(LIFE), seed=1)
    days = []
    run_id, summaries = run_long(s, ["full"], 1, store, adapter_factory=lambda c, d: Perfect(),
                                 seed_fn=lambda seed: None, sandbox_root=str(tmp_path),
                                 progress=lambda ev: days.append(ev.get("day")))
    (summ,) = summaries["full"]
    assert summ["retention"] == {1: 1.0, 3: 1.0, 7: 1.0}
    assert summ["updates"] == 1.0 and summ["interference"] == 1.0
    assert summ["false_memory"] == 0.0 and summ["source"] == 1.0 and summ["sleeps"] == 9
    assert days == list(range(1, 10))
    assert store.run(run_id)["finished"]
    assert "retention 1d/3d/7d" in render_summary(summaries)
    assert abs(clock.now() - time.time()) < 1                 # the clock is given back

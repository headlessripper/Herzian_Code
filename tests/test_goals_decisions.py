"""Phase 15-E: follow-ups that last across conversations; organs that decide."""
from types import SimpleNamespace

import numpy as np
import pytest

from Core import clock
from Executive_Drive.Goals.followups import FollowUps
from Executive_Drive.Workspace import censor
from Executive_Drive.Workspace.recall_gate import decide


@pytest.fixture(autouse=True)
def _clock():
    clock.reset()
    yield
    clock.reset()


# ---- follow-ups -----------------------------------------------------------------------------
def test_a_follow_up_waits_until_due_is_raised_once_a_conversation_and_settles(tmp_path):
    fu = FollowUps(str(tmp_path / "f.json"))
    it = fu.add("the driving test", "How did your driving test go?", after_days=2, now=9 * 3600.0)
    assert it["due"] == 3 * 86400.0                                  # the day after it is over
    assert fu.pick("s1", now=2.5 * 86400.0) is None                 # not on the day itself
    clock.set_to(clock.now())
    it["due"] = 0.0
    assert fu.pick("s2") is it
    fu.raised(it, "s2")
    assert fu.pick("s2") is None                                     # once per conversation
    assert fu.pick("s3") is None                                     # and not again the same day
    done = fu.settle(lambda text: 0.9 if "driving" in text else 0.0, "s2")
    assert done == [it] and it["status"] == "done"
    assert FollowUps.load(str(tmp_path / "f.json")).items[0]["status"] == "done"


def test_a_follow_up_raised_twice_without_an_answer_is_dropped():
    fu = FollowUps(None)
    it = fu.add("the interview", "How did the interview go?", 0, now=0.0)
    it["due"] = 0.0
    fu.raised(it, "a", now=0.0)
    fu.raised(it, "b", now=1e5)
    clock.set_to(clock.now())
    it["raised_at"] = 0.0                                            # the second raise was long ago
    fu.settle(lambda t: 0.0, "c")
    assert it["status"] == "dropped"


def test_the_same_pending_thing_is_one_follow_up():
    fu = FollowUps(None)
    a = fu.add("the exam", "How did it go?", 1)
    b = fu.add("The exam", "How was the exam?", 1)
    assert a is b and len(fu.items) == 1


# ---- the recall gate ---------------------------------------------------------------------------
@pytest.mark.parametrize("text,mode", [
    ("hi", "skip"), ("lol", "skip"), ("ok thanks", "skip"), ("good morning", "skip"),
    ("What's my dog called?", "deep"), ("remember what I said yesterday?", "deep"),
    ("I went to the market and bought yams", "normal"), ("why is the sky blue?", "normal"),
])
def test_the_gate_skips_small_talk_and_searches_deeper_for_the_past(text, mode):
    assert decide(text) == mode


# ---- the censor --------------------------------------------------------------------------------
def test_the_censor_stops_a_leak_an_old_value_and_a_promise():
    p = censor.check("Funmi says hi! You still work at the chemist. I'll remind you on Sunday.",
                     private_words=["Funmi"], heard="hello", old_values=["chemist"])
    assert {k for k, _ in p} == {"leak", "stale", "promise"}


def test_the_censor_lets_through_what_this_person_said_and_the_past_framed_as_past():
    p = censor.check("You used to work at the chemist; Funmi is lovely.", private_words=["Funmi"],
                     heard="I like Funmi", old_values=["chemist"])
    assert p == []


def test_cut_removes_only_the_offending_sentences():
    out = censor.cut("Good to hear. Funmi called. See you soon!", [("leak", "Funmi")])
    assert out == "Good to hear. See you soon!"


# ---- the workspace -------------------------------------------------------------------------------
def _ws(tmp_path, **kw):
    from Executive_Drive.Workspace.workspace import GlobalWorkspace
    from Memory_Drive.GraphMemory import GraphMemory

    class Emb:
        def embed(self, text):
            v = np.zeros(8, dtype=np.float32)
            v[hash(text) % 8] = 1.0
            return v
    ws = GlobalWorkspace(llm=None, memory=GraphMemory(str(tmp_path / "m.sqlite"), embedder=Emb()), **kw)
    ws.narrate = lambda kind, text: None
    return ws


def test_a_vetoed_draft_is_redrafted_before_it_goes_out(tmp_path):
    said = []
    ws = _ws(tmp_path, censor=True)
    ws.narrate = lambda kind, text: said.append((kind, text))
    drafts = iter(["I'll remind you on Sunday!", "Good luck on Sunday."])
    ws._chat = lambda messages, stop, stream=False: next(drafts)
    out = ws._censored_reply("remind me", [{"role": "user", "content": "remind me"}], None, charged=False)
    assert out == "Good luck on Sunday." and [s for s in said if s[0] == "reply_delta"] == [("reply_delta", "Good luck on Sunday.")]


def test_a_due_follow_up_is_raised_after_the_first_message_and_not_when_upset(tmp_path):
    fu = FollowUps(None)
    it = fu.add("the driving test", "How did your driving test go?", 0)
    it["due"] = 0.0
    ws = _ws(tmp_path, followups_for=lambda pid: fu)
    ws._session, ws._session_turns = "s", 1
    ws._appraisal = SimpleNamespace(sentiment=0.2)
    assert ws._raise_follow_up() is None                              # not on the first message
    ws._session_turns = 2
    ws._appraisal = SimpleNamespace(sentiment=-0.8)
    assert ws._raise_follow_up() is None                              # not when they are upset
    ws._appraisal = SimpleNamespace(sentiment=0.2)
    line = ws._raise_follow_up()
    assert "driving test" in line and it["raised"] == 1
    assert ws._raise_follow_up() is None                              # once per conversation


def test_a_follow_up_the_organ_raised_is_asked_even_if_the_cortex_leaves_it_out(tmp_path):
    ws = _ws(tmp_path)
    out = []
    ws.narrate = lambda kind, text: out.append(text)
    ws._raising = {"about": "the driving test", "ask": "How did your driving test go?"}
    assert ws._carry_out_follow_up("Rain again, huh.") == "Rain again, huh. How did your driving test go?"
    ws._raising = {"about": "the driving test", "ask": "How did your driving test go?"}
    assert ws._carry_out_follow_up("So, did the driving test go well?") == "So, did the driving test go well?"
    assert ws._carry_out_follow_up("anything") == "anything"           # nothing raised: untouched


def test_what_they_say_is_pending_becomes_a_follow_up_but_routine_plans_do_not(tmp_path):
    fu = FollowUps(None)
    ws = _ws(tmp_path, followups_for=lambda pid: fu)
    ws._follow_ups(SimpleNamespace(follow_up=("the interview", "How did the interview go?", 1.0)),
                   "I have an interview tomorrow")
    ws._follow_ups(SimpleNamespace(follow_up=("going to friend's house later", "How was it?", 1.0)),
                   "I might go to my friend's house later")
    assert [i["about"] for i in fu.open()] == ["the interview"]


def test_small_talk_skips_the_memory_search(tmp_path):
    ws = _ws(tmp_path, recall_gate=True)
    calls = []
    ws.appraiser = SimpleNamespace(appraise=lambda *a, **k: None, relevance=lambda *a: 0.0)
    ws._recall_concepts = lambda text, k=None: calls.append(k) or []
    ws.llm = SimpleNamespace(ask=lambda *a, **k: "hi!")
    ws.process("hi")
    ws.process("What's my dog called?")
    from Executive_Drive.Workspace.workspace import RECALL_K
    from Executive_Drive.Workspace.recall_gate import DEEP_EXTRA
    assert calls == [RECALL_K + DEEP_EXTRA]                           # "hi" searched nothing



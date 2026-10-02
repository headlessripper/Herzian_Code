"""Phase 15-A: each memory knows where it came from, with whom, and when."""
import sqlite3
import time
from datetime import datetime, timedelta

import numpy as np

from Memory_Drive.GraphMemory import GraphMemory
from Memory_Drive.GraphMemory.graph_memory import SESSION_GAP_S
from Memory_Drive.GraphMemory.provenance import label, relative_time
from Memory_Drive.Episodic.episodic import EpisodicMemory
from Executive_Drive.Workspace.workspace import GlobalWorkspace


class Emb:
    dim = 8

    def embed(self, text):
        v = np.zeros(8, dtype=np.float32)
        v[hash(text) % 8] = 1.0
        return v


def _legacy_db(path):
    """A memory written before Phase 15-A: no provenance columns, sources in the text."""
    c = sqlite3.connect(path)
    c.execute("CREATE TABLE observations (id INTEGER PRIMARY KEY AUTOINCREMENT, content TEXT NOT NULL, "
              "embedding BLOB, created REAL NOT NULL)")
    rows = [("(read in Wikipedia: Tidal locking) The Moon is tidally locked.", 100.0),
            ("(read in Physics 10-12) Momentum is mass times velocity.", 200.0),
            ("A daydream of mine: bees are like librarians.", 300.0),
            ("The user keeps bees in Enugu.", 1000.0),
            ("The user likes honey.", 1000.0 + SESSION_GAP_S / 2),
            ("The user asked about rockets.", 1000.0 + 3 * SESSION_GAP_S)]
    c.executemany("INSERT INTO observations(content, created) VALUES (?, ?)", rows)
    c.commit()
    c.close()


def test_legacy_prefixes_move_into_columns_and_lived_memories_get_sessions(tmp_path):
    p = str(tmp_path / "m.sqlite")
    _legacy_db(p)
    mem = GraphMemory(p, embedder=Emb())
    got = {o.content: (o.source, o.origin, o.person, o.session) for o in mem.storage.all_observations()}
    assert got["The Moon is tidally locked."][:2] == ("web", "Tidal locking")
    assert got["Momentum is mass times velocity."][:2] == ("read", "Physics 10-12")
    assert got["bees are like librarians."][:2] == ("dream", "")
    bees, honey, rockets = (got[t] for t in ("The user keeps bees in Enugu.", "The user likes honey.",
                                             "The user asked about rockets."))
    assert bees[0] == "lived" and bees[2] == "user" and bees[3] == honey[3] != rockets[3]
    assert all(o.embedding is not None for o in mem.storage.all_observations() if o.source != "lived")
    mem.close()
    again = GraphMemory(p, embedder=Emb())                       # idempotent
    assert {o.content: (o.source, o.origin, o.person, o.session)
            for o in again.storage.all_observations()} == got
    again.close()


def test_relative_time_labels():
    now = datetime(2026, 10, 3, 15, 0).timestamp()
    at = lambda **kw: (datetime(2026, 10, 3, 15, 0) - timedelta(**kw)).timestamp()
    assert relative_time(at(minutes=5), now) == "just now"
    assert relative_time(at(hours=3), now) == "earlier today"
    assert relative_time(at(days=1), now) == "yesterday"
    assert relative_time(at(days=3), now) == "3 days ago"
    assert relative_time(at(days=9), now) == "last week"
    assert relative_time(at(days=30), now) == "4 weeks ago"
    assert relative_time(at(days=100), now) == "3 months ago"
    assert label({"source": "read", "origin": "Atlas", "created": at(days=1)}, now) == "(read in Atlas, yesterday)"
    assert label({"source": "lived", "created": at(days=3)}, now, last_conversation=True) == \
        "(last conversation, 3 days ago)"
    assert label(None) == ""


def test_an_episode_carries_with_whom_and_which_conversation(tmp_path):
    mem = GraphMemory(str(tmp_path / "m.sqlite"), embedder=Emb())
    epi = EpisodicMemory(mem)
    epi.encode("I keep bees", "nice", gist="The user keeps bees.", person="user", session="s1")
    (o,) = mem.storage.all_observations()
    assert (o.source, o.person, o.session) == ("lived", "user", "s1")
    assert [e.session for e in epi.recent(1, lived_only=True)] == ["s1"]
    mem.close()


def _ws(mem):
    ws = GlobalWorkspace(llm=None, memory=mem)
    ws.narrate = lambda kind, text: None
    return ws


def test_a_turn_about_last_time_brings_the_previous_conversation_not_this_one(tmp_path):
    mem = GraphMemory(str(tmp_path / "m.sqlite"), embedder=Emb())
    mem.remember("The user talked about their bees.", source="lived", person="user", session="old")
    mem.remember("The user said hello today.", source="lived", person="user", session="now")
    ws = _ws(mem)
    ws._session = "now"
    assert ws._last_conversation("what did we talk about last time?", []) == ["The user talked about their bees."]
    assert "(last conversation, just now) The user talked about their bees." in \
        ws._render_memories(["The user talked about their bees."])
    assert ws._last_conversation("how are the bees?", []) == []
    mem.close()


def test_a_new_conversation_starts_after_a_long_silence_and_a_restart_continues_one(tmp_path):
    mem = GraphMemory(str(tmp_path / "m.sqlite"), embedder=Emb())
    ws = _ws(mem)
    first = ws._track_session(now=1000.0)
    assert ws._track_session(now=1000.0 + 60) == first
    second = ws._track_session(now=1000.0 + 60 + SESSION_GAP_S + 1)
    assert second != first
    mem.remember("The user said hi.", source="lived", person="user", session=second)
    restarted = _ws(mem)
    assert restarted._track_session(now=time.time()) == second       # within the gap of that memory
    mem.close()


def test_reading_counts_toward_the_read_cap_by_source_not_text(tmp_path):
    from Executive_Drive.Workspace.workspace import RECALL_MAX_READ
    mem = GraphMemory(str(tmp_path / "m.sqlite"), embedder=Emb())
    for i in range(5):
        mem.remember(f"book fact {i}", mentions=["topic"], source="read", origin="Book")
    mem.remember("my own memory of the topic", mentions=["topic"], source="lived")
    ws = _ws(mem)
    got = ws._recall_concepts("topic")
    meta = mem.storage.meta_for(got)
    assert sum(meta[g]["source"] == "read" for g in got) <= RECALL_MAX_READ
    mem.close()


def test_an_already_recalled_memory_of_the_last_conversation_is_labelled_as_such(tmp_path):
    mem = GraphMemory(str(tmp_path / "m.sqlite"), embedder=Emb())
    mem.remember("The user talked about their bees.", source="lived", person="user", session="old")
    mem.remember("The user said hello today.", source="lived", person="user", session="now")
    ws = _ws(mem)
    ws._session = "now"
    assert ws._last_conversation("what did we talk about last time?", ["The user talked about their bees."]) == []
    assert "(last conversation" in ws._render_memories(["The user talked about their bees."])
    mem.close()

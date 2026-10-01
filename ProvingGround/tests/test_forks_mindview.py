import json
import os
import sqlite3

import pytest

from Core import statelock
from ProvingGround import forks
from ProvingGround.mindview import inspect_state


def _state(d):
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, "alpha_drives.json"), "w") as f:
        json.dump({"levels": {"curiosity": 0.4}}, f)
    with open(os.path.join(d, "alpha_user_model.json"), "w") as f:
        json.dump({"facts": [{"text": "keeps bees", "kind": "fact"}]}, f)
    with open(os.path.join(d, "alpha_identity.json"), "w") as f:
        json.dump({"name": "Test", "tagline": "t"}, f)
    conn = sqlite3.connect(os.path.join(d, "alpha_graph_memory.sqlite"))
    conn.executescript("""
        CREATE TABLE entities (id INTEGER PRIMARY KEY, name TEXT, type TEXT, embedding BLOB,
                               created REAL, last_seen REAL);
        CREATE TABLE relations (id INTEGER PRIMARY KEY, src INT, dst INT, type TEXT, weight REAL,
                                created REAL, last_fired REAL);
        CREATE TABLE observations (id INTEGER PRIMARY KEY, content TEXT, embedding BLOB, created REAL);
        INSERT INTO entities VALUES (1,'bees','concept',NULL,0,0),(2,'honey','concept',NULL,0,0),
                                    (3,'insects','category',NULL,0,0),(4,'life','category',NULL,0,0);
        INSERT INTO relations VALUES (1,1,3,'is_a',1,0,0),(2,2,1,'related_to',1,0,0),(3,3,4,'is_a',1,0,0);
        INSERT INTO observations VALUES (1,'keeps bees in Enugu',NULL,1);
    """)
    conn.commit()
    conn.close()
    return d


def test_mindview_reads_without_writing(tmp_path):
    d = _state(str(tmp_path / "s"))
    before = sorted(os.listdir(d))
    v = inspect_state(d)
    assert sorted(os.listdir(d)) == before          # no telemetry/db files created
    assert v["identity"]["name"] == "Test"
    assert v["user_facts"] == ["keeps bees"]
    assert v["drives"] == {"curiosity": 0.4}
    g = v["graph"]
    assert g["entities"] == {"concept": 2, "category": 2}
    assert g["hierarchy_depth"] == 2
    assert g["hubs"][0]["name"] == "bees"
    assert v["telemetry"]["turns"] == 0


def test_mindview_empty_dir_is_fail_soft(tmp_path):
    v = inspect_state(str(tmp_path))
    assert v["graph"] == {} and v["pc"] == {} and v["user_facts"] == []


def test_fork_train_promote_cycle(tmp_path):
    live = _state(str(tmp_path / "live"))
    fdir = str(tmp_path / "forks")
    backups = str(tmp_path / "backups")
    forks.fork("week1", source=live, forks_dir=fdir)
    assert [f["name"] for f in forks.list_forks(fdir)] == ["week1"]
    with pytest.raises(forks.ForkError):
        forks.fork("week1", source=live, forks_dir=fdir)       # never overwrites
    with pytest.raises(forks.ForkError):
        forks.fork("../escape", source=live, forks_dir=fdir)   # names are validated
    # the fork diverges
    with open(os.path.join(fdir, "week1", "alpha_drives.json"), "w") as f:
        json.dump({"levels": {"curiosity": 0.9}}, f)
    backup = forks.promote("week1", forks_dir=fdir, target=live, backups_dir=backups)
    with open(os.path.join(live, "alpha_drives.json")) as f:
        assert json.load(f)["levels"]["curiosity"] == 0.9
    with open(os.path.join(backup, "alpha_drives.json")) as f:
        assert json.load(f)["levels"]["curiosity"] == 0.4     # the old live, kept
    assert not os.path.exists(os.path.join(live, ".fork_meta"))


def test_promote_refuses_while_a_live_mind_holds_the_lock(tmp_path):
    live = _state(str(tmp_path / "live"))
    fdir = str(tmp_path / "forks")
    forks.fork("f", source=live, forks_dir=fdir)
    statelock.write_lock(live)                      # this (alive) process holds it
    try:
        assert statelock.lock_holder(live) == os.getpid()
        with pytest.raises(forks.ForkError):
            forks.promote("f", forks_dir=fdir, target=live, backups_dir=str(tmp_path / "b"))
    finally:
        statelock.clear_lock(live)
    assert statelock.lock_holder(live) is None


def test_stale_lock_is_ignored(tmp_path):
    d = str(tmp_path)
    with open(os.path.join(d, statelock.LOCK_NAME), "w") as f:
        f.write("999999999")                          # no such process
    assert statelock.lock_holder(d) is None
    assert not os.path.exists(os.path.join(d, statelock.LOCK_NAME))   # and cleaned up


def test_train_plays_a_curriculum_into_the_fork(tmp_path):
    live = _state(str(tmp_path / "live"))
    fdir = str(tmp_path / "forks")
    forks.fork("f", source=live, forks_dir=fdir)
    cur = tmp_path / "c.yaml"
    cur.write_text("id: c\ntier: curriculum\nsessions:\n  - turns:\n      - user: hi\n"
                   "      - user: again\n  - between: [sleep]\n    turns:\n      - user: back\n")
    seen = []

    class A:
        def __init__(self, cfg, sd):
            seen.append(("build", sd, os.environ.get("ALPHA_STATE_DIR")))

        def turn(self, t): seen.append(("turn", t))
        def new_session(self): pass
        def sleep(self): seen.append(("sleep",))
        def restart(self): pass
        def close(self): seen.append(("close",))

    out = forks.train("f", str(cur), forks_dir=fdir, adapter_factory=A)
    assert out == {"fork": "f", "curriculum": "c", "turns": 3, "sleeps": 1}
    assert seen[0][1] == seen[0][2] == os.path.join(fdir, "f")
    assert ("close",) in seen

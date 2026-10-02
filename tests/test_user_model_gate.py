"""Phase 13: only facts about the user are kept, and the cleanup backs up first."""
import json
import os

from Self_Drive.SelfModel.user_model import UserModel, about_the_user
from tools import clean_user_model

JUNK = [
    "The user has given me memory retention similar to humans.",
    "The user is surprised by my knowledge of their name.",
    "The user tested my ability to recall information.",
    "I successfully retrieved and provided the requested information.",
    "user is asking for their name",
    "assistant is focused on math",
    "wants to know what you remember",
]
REAL = ["surname is Great", "lives in Lagos", "keeps beehives", "works night shifts at a hospital"]


def test_the_gate_refuses_non_facts_and_keeps_real_ones():
    assert not any(about_the_user(f) for f in JUNK)
    assert all(about_the_user(f) for f in REAL)


def test_note_stores_only_facts_about_the_user(tmp_path):
    um = UserModel(str(tmp_path / "u.json"))
    um.note("whatever", facts=JUNK + REAL)
    assert um.beliefs() == REAL


def test_cleanup_backs_up_then_drops_junk_and_named_names(tmp_path):
    path = tmp_path / "state" / "alpha_user_model.json"
    path.parent.mkdir()
    facts = ([{"text": "Samuel", "kind": "name", "ts": 1.0, "count": 2},
              {"text": "first name is Samuel", "kind": "fact", "ts": 1.0, "count": 1}]
             + [{"text": t, "kind": "fact", "ts": 1.0, "count": 1} for t in JUNK + REAL])
    path.write_text(json.dumps({"facts": facts}), encoding="utf-8")
    backups = tmp_path / "state_backups"

    kept, dropped = clean_user_model.clean(str(path), ["Samuel"], str(backups), dry_run=True)
    assert len(dropped) == 2 + len(JUNK) and not backups.exists()     # a dry run writes nothing

    clean_user_model.clean(str(path), ["Samuel"], str(backups))
    assert [r["text"] for r in json.loads(path.read_text(encoding="utf-8"))["facts"]] == REAL
    (bak,) = os.listdir(backups)
    assert len(json.loads((backups / bak).read_text(encoding="utf-8"))["facts"]) == len(facts)

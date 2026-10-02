"""One-time cleanup of the memory graph (Phase 14). Backs everything up to
state_backups/ first, then:

- removes junk concepts (function words, book furniture: "dont", "isbn", "font")
  with their links and mentions;
- caps runaway link weights at ALPHA_GRAPH_MAX_WEIGHT;
- merges exact duplicate memories (keeps the oldest, moves its mentions);
- drops facts read about a book rather than its subject ("The passage lists...");
- drops memories with fewer than three words in them ("." "#time module");
- with --reset-narrative, clears the self-story so the next sleep rebuilds it
  from conversations (it had been written from textbook facts).

    python -m tools.clean_memory [--dry-run] [--reset-narrative]
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sqlite3
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from Core.paths import state_path  # noqa: E402
from Memory_Drive.GraphMemory.graph_memory import LEARNED, parse_legacy, valid_concept  # noqa: E402
from Memory_Drive.GraphMemory.storage import MAX_WEIGHT  # noqa: E402
from Memory_Drive.Reading.filler import is_filler_fact  # noqa: E402

_WORD = re.compile(r"[A-Za-z]{2,}")


def _read_body(text: str, source: str | None) -> str | None:
    """The fact itself, for a memory learned from text; None otherwise."""
    if source in LEARNED:
        return text
    body, legacy, _ = parse_legacy(text)
    return body if legacy in LEARNED else None


def plan(conn) -> dict:
    """What would be removed or changed (ids), without changing anything."""
    junk = [(i, n) for i, n in conn.execute("SELECT id, name FROM entities") if not valid_concept(n)]
    heavy = conn.execute("SELECT COUNT(*) FROM relations WHERE weight > ?", (MAX_WEIGHT,)).fetchone()[0]
    cols = {r[1] for r in conn.execute("PRAGMA table_info(observations)")}
    src = "source" if "source" in cols else "NULL"
    rows = conn.execute(f"SELECT id, content, {src} FROM observations ORDER BY id").fetchall()
    first: dict[str, int] = {}
    dupes, filler, tiny = [], [], []
    for oid, text, source in rows:
        if text in first:
            dupes.append((oid, first[text]))
            continue
        first[text] = oid
        body = _read_body(text, source)
        if body is not None and is_filler_fact(body):
            filler.append((oid, text))
        elif len(_WORD.findall(text)) < 3:
            tiny.append((oid, text))
    return {"junk_concepts": junk, "heavy_links": heavy, "duplicates": dupes, "filler": filler, "tiny": tiny}


def apply(conn, p: dict) -> None:
    for eid, _ in p["junk_concepts"]:
        conn.execute("DELETE FROM relations WHERE src=? OR dst=?", (eid, eid))
        conn.execute("DELETE FROM mentions WHERE entity_id=?", (eid,))
        conn.execute("DELETE FROM entities WHERE id=?", (eid,))
    conn.execute("UPDATE relations SET weight=? WHERE weight > ?", (MAX_WEIGHT, MAX_WEIGHT))
    for oid, keep in p["duplicates"]:
        conn.execute("INSERT OR IGNORE INTO mentions(observation_id, entity_id) "
                     "SELECT ?, entity_id FROM mentions WHERE observation_id=?", (keep, oid))
    for oid, *_ in p["duplicates"] + p["filler"] + p["tiny"]:
        conn.execute("DELETE FROM mentions WHERE observation_id=?", (oid,))
        conn.execute("DELETE FROM observations WHERE id=?", (oid,))
    conn.commit()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--db", default=state_path("alpha_graph_memory.sqlite"))
    ap.add_argument("--identity", default=state_path("alpha_identity.json"))
    ap.add_argument("--backup-dir", default=None)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--reset-narrative", action="store_true")
    a = ap.parse_args(argv)
    backup = a.backup_dir or os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(a.db))), "state_backups")

    conn = sqlite3.connect(a.db)
    p = plan(conn)
    print(f"junk concepts: {len(p['junk_concepts'])} ({', '.join(n for _, n in p['junk_concepts'][:15])})")
    print(f"links above {MAX_WEIGHT}: {p['heavy_links']}")
    print(f"duplicate memories: {len(p['duplicates'])}")
    print(f"filler read facts: {len(p['filler'])}")
    for _, t in p["filler"][:8]:
        print("   ", t[:120])
    print(f"memories under three words: {len(p['tiny'])}")
    for _, t in p["tiny"][:8]:
        print("   ", repr(t[:80]))
    if a.dry_run:
        conn.close()
        return 0

    os.makedirs(backup, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    dst = sqlite3.connect(os.path.join(backup, f"{os.path.basename(a.db)}.{stamp}.bak"))
    conn.backup(dst)
    dst.close()
    apply(conn, p)
    conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    conn.close()
    print("memory cleaned; backup in", backup)

    if a.reset_narrative and os.path.exists(a.identity):
        shutil.copy2(a.identity, os.path.join(backup, f"{os.path.basename(a.identity)}.{stamp}.bak"))
        with open(a.identity, encoding="utf-8") as f:
            ident = json.load(f)
        ident["self_narrative"] = ""
        tmp = a.identity + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(ident, f, indent=2)
        os.replace(tmp, a.identity)
        print("self-story cleared; the next sleep rebuilds it from conversations")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

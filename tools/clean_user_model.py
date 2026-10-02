"""One-time cleanup of the model of the user (Phase 13). Backs up the file to
state_backups/ first, then drops stored facts that are not about the user
(what the gate in UserModel now refuses) and any names given with --drop-name
(the name record and "first name is X" style facts).

    python -m tools.clean_user_model --drop-name Samuel [--dry-run]
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from Core.paths import state_path  # noqa: E402
from Self_Drive.SelfModel.user_model import about_the_user  # noqa: E402


def _dropped(rec, names: list[str]) -> bool:
    text = rec.get("text", "") if isinstance(rec, dict) else str(rec)
    kind = rec.get("kind") if isinstance(rec, dict) else "fact"
    for n in names:
        if kind == "name" and text.strip().lower() == n.lower():
            return True
        if re.search(rf"\bname is {re.escape(n)}\b", text, re.IGNORECASE):
            return True
    return kind != "name" and not about_the_user(text)


def clean(path: str, names: list[str], backup_dir: str, dry_run: bool = False) -> tuple[list, list]:
    """Returns (kept, dropped) records; writes only when not a dry run."""
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    facts = data.get("facts", [])
    dropped = [r for r in facts if _dropped(r, names)]
    kept = [r for r in facts if not _dropped(r, names)]
    if not dry_run and dropped:
        os.makedirs(backup_dir, exist_ok=True)
        stamp = time.strftime("%Y%m%d-%H%M%S")
        shutil.copy2(path, os.path.join(backup_dir, f"{os.path.basename(path)}.{stamp}.bak"))
        data["facts"], data["updated"] = kept, time.time()
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
        os.replace(tmp, path)
    return kept, dropped


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--path", default=state_path("alpha_user_model.json"))
    ap.add_argument("--backup-dir", default=None, help="default: state_backups/ beside the state dir")
    ap.add_argument("--drop-name", action="append", default=[], help="a name that is not the user's")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)
    backup = a.backup_dir or os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(a.path))),
                                          "state_backups")
    kept, dropped = clean(a.path, a.drop_name, backup, a.dry_run)
    for r in dropped:
        print("drop:", r.get("text") if isinstance(r, dict) else r)
    for r in kept:
        print("keep:", r.get("text") if isinstance(r, dict) else r)
    print(("would drop" if a.dry_run else "dropped"), len(dropped), "kept", len(kept))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

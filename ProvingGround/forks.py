"""Forks: train a copy of the mind, measure it, and promote it only on purpose.

    fork(name)            copy live state/ -> ProvingGround/forks/<name>/
    train(name, path)     play a curriculum against the fork (it persists)
    promote(name)         back up live state/, then copy the fork over it

Promotion refuses while a live Alpha holds the state lock, always backs up
first (to state_backups/<timestamp>/), and never deletes the backup. Rolling
back is copying a backup directory over state/ the same way.
"""
from __future__ import annotations

import os
import re
import shutil
import sqlite3
import time

from Core.paths import ROOT, state_dir as live_state_dir
from Core.statelock import LOCK_NAME, lock_holder

FORKS_DIR = os.path.join(ROOT, "ProvingGround", "forks")
BACKUPS_DIR = os.path.join(ROOT, "state_backups")
_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_\-]{0,63}$")


class ForkError(RuntimeError):
    pass


# ---- copying state safely ---------------------------------------------------
def _checkpoint_dbs(directory: str) -> None:
    """Fold SQLite WALs into their main files so a plain copy is complete."""
    for name in os.listdir(directory):
        if name.endswith(".sqlite"):
            try:
                conn = sqlite3.connect(os.path.join(directory, name))
                conn.execute("PRAGMA wal_checkpoint(TRUNCATE);")
                conn.close()
            except Exception:
                pass


def _copy_state(src: str, dst: str) -> None:
    os.makedirs(dst, exist_ok=True)
    for name in os.listdir(src):
        if name == LOCK_NAME or name.endswith((".sqlite-wal", ".sqlite-shm", ".tmp")):
            continue
        s = os.path.join(src, name)
        if os.path.isfile(s):
            shutil.copy2(s, os.path.join(dst, name))


def _check_name(name: str) -> str:
    if not _NAME.match(name or ""):
        raise ForkError("fork names are letters, digits, '_' or '-' (max 64)")
    return name


def fork_path(name: str, forks_dir: str = FORKS_DIR) -> str:
    return os.path.join(forks_dir, _check_name(name))


def list_forks(forks_dir: str = FORKS_DIR) -> list[dict]:
    if not os.path.isdir(forks_dir):
        return []
    out = []
    for name in sorted(os.listdir(forks_dir)):
        p = os.path.join(forks_dir, name)
        if os.path.isdir(p) and _NAME.match(name):
            meta = os.path.join(p, ".fork_meta")
            created = os.path.getmtime(meta) if os.path.exists(meta) else os.path.getmtime(p)
            out.append({"name": name, "created": created,
                        "files": len([f for f in os.listdir(p) if not f.startswith(".")])})
    return out


def fork(name: str, source: str | None = None, forks_dir: str = FORKS_DIR) -> str:
    """Copy `source` (default: live state) into a new fork. Refuses to overwrite."""
    dst = fork_path(name, forks_dir)
    if os.path.exists(dst):
        raise ForkError(f"fork {name!r} already exists")
    src = source or live_state_dir()
    _checkpoint_dbs(src)
    _copy_state(src, dst)
    with open(os.path.join(dst, ".fork_meta"), "w", encoding="utf-8") as f:
        f.write(f"forked_from={src}\nat={time.time()}\n")
    return dst


def delete_fork(name: str, forks_dir: str = FORKS_DIR) -> None:
    p = fork_path(name, forks_dir)
    if os.path.isdir(p):
        shutil.rmtree(p)


def train(name: str, curriculum_path: str, *, forks_dir: str = FORKS_DIR,
          adapter_factory=None, progress=None) -> dict:
    """Play a curriculum (scenario format; checks optional) against the fork
    itself, full mind, so what it learns persists in the fork."""
    from .configs import make_adapter
    from .scenario import load
    p = fork_path(name, forks_dir)
    if not os.path.isdir(p):
        raise ForkError(f"no fork {name!r}")
    scenario = load(curriculum_path)
    factory = adapter_factory or make_adapter
    prev = os.environ.get("ALPHA_STATE_DIR")
    os.environ["ALPHA_STATE_DIR"] = p
    turns = sleeps = 0
    adapter = None
    try:
        adapter = factory("full", p)
        for si, session in enumerate(scenario.sessions):
            if si > 0:
                adapter.new_session()
            for action in session.between:
                if action == "sleep":
                    adapter.sleep()
                    sleeps += 1
                elif action == "restart":
                    adapter.restart()
            for turn in session.turns:
                adapter.turn(turn.user)
                turns += 1
                if progress:
                    progress({"event": "train", "fork": name, "turns": turns})
    finally:
        if adapter is not None:
            adapter.close()
        if prev is None:
            os.environ.pop("ALPHA_STATE_DIR", None)
        else:
            os.environ["ALPHA_STATE_DIR"] = prev
    return {"fork": name, "curriculum": scenario.id, "turns": turns, "sleeps": sleeps}


def promote(name: str, *, forks_dir: str = FORKS_DIR, target: str | None = None,
            backups_dir: str = BACKUPS_DIR) -> str:
    """Back up the live state, then copy the fork over it. Returns the backup dir."""
    src = fork_path(name, forks_dir)
    if not os.path.isdir(src):
        raise ForkError(f"no fork {name!r}")
    dst = target or live_state_dir()
    holder = lock_holder(dst)
    if holder is not None:
        raise ForkError(f"a live mind (pid {holder}) is using {dst}; stop it first")
    stamp = time.strftime("%Y%m%d-%H%M%S")
    backup = os.path.join(backups_dir, f"{stamp}-before-{name}")
    _checkpoint_dbs(dst)
    _copy_state(dst, backup)
    for fname in os.listdir(dst):     # stale WAL/SHM would corrupt the copied DBs
        if fname.endswith((".sqlite-wal", ".sqlite-shm")):
            try:
                os.remove(os.path.join(dst, fname))
            except OSError:
                pass
    _copy_state(src, dst)
    meta = os.path.join(dst, ".fork_meta")
    if os.path.exists(meta):
        os.remove(meta)
    return backup

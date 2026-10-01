"""The live-mind lock: a live (background=True) Brain marks its state directory
as in use, so nothing (e.g. promoting a Proving Ground fork) overwrites the
files under a running mind."""
from __future__ import annotations

import os

LOCK_NAME = ".alpha.lock"


def write_lock(state_dir: str) -> None:
    """Called by a live (background=True) Brain: marks state_dir as in use."""
    try:
        with open(os.path.join(state_dir, LOCK_NAME), "w", encoding="utf-8") as f:
            f.write(str(os.getpid()))
    except Exception:
        pass


def clear_lock(state_dir: str) -> None:
    try:
        path = os.path.join(state_dir, LOCK_NAME)
        with open(path, "r", encoding="utf-8") as f:
            pid = int(f.read().strip() or 0)
        if pid == os.getpid():
            os.remove(path)
    except Exception:
        pass


def lock_holder(state_dir: str) -> int | None:
    """PID of a live mind using state_dir, or None. A lock whose process is
    gone (a mind that crashed or was killed) is stale: it is removed, so it
    stops looking held. Without psutil, any lock counts (conservative)."""
    path = os.path.join(state_dir, LOCK_NAME)
    if not os.path.exists(path):
        return None
    try:
        with open(path, "r", encoding="utf-8") as f:
            pid = int(f.read().strip() or 0)
    except Exception:
        return -1
    try:
        import psutil
    except ImportError:
        return pid or -1
    if pid and psutil.pid_exists(pid):
        return pid
    try:
        os.remove(path)                              # stale: its process is gone
    except OSError:
        pass
    return None

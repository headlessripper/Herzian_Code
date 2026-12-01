"""The commit a proof ran on (moved from the retired Proof/run.py)."""
from __future__ import annotations

import subprocess

from Core.paths import ROOT


def commit() -> str:
    try:
        sha = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True,
                             text=True, timeout=10).stdout.strip()
        dirty = subprocess.run(["git", "status", "--porcelain"], cwd=ROOT, capture_output=True,
                               text=True, timeout=10).stdout.strip()
        return sha + (" (dirty)" if dirty else "")
    except Exception:
        return "unknown"

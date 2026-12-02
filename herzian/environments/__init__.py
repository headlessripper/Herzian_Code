"""Environments Herzian works in besides the code itself (spec P2): each adds its own instruments to a job, and
every change it makes is transactional (base.py). Blender is the first (blender.py)."""
from __future__ import annotations

from Core.config import setting

from .base import Environment, FileSnapshotEnvironment, Transaction, TransactionLog
from .blender import BlenderEnvironment

ENABLED = setting("HERZIAN_ENVIRONMENTS", "blender", "Environments whose tools jobs may load (comma-separated; '' = none).")

ALL = {"blender": BlenderEnvironment()}


def enabled() -> list:
    names = [n.strip() for n in str(ENABLED).split(",") if n.strip()]
    return [ALL[n] for n in names if n in ALL]


def configure(home: str) -> None:
    import os
    from . import blender
    blender.configure(os.path.join(home, "environments"))


__all__ = ["ALL", "Environment", "FileSnapshotEnvironment", "Transaction", "TransactionLog", "configure", "enabled"]

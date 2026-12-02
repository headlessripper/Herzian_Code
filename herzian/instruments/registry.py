"""The instrument registry (spec P2): every tool a job can use, by where it comes from.

    builtin       Herzian's own catalog (files, code, git, tests, shell, web, the mind's tools)
    mcp           tools of connected MCP servers
    forge         tools Herzian made and the person approved
    computer      desktop control (when Settings allow it)
    environment   the instruments of an environment (Blender, ...), only when that program is installed

A provider is registered once with a function that lists its tools now (a server may connect later, a program
may be installed later). Jobs ask the registry instead of stitching sources together themselves, and the app can
show what exists and why something is missing.
"""
from __future__ import annotations

import threading
from dataclasses import dataclass
from typing import Callable

KINDS = ("builtin", "mcp", "forge", "computer", "environment")


@dataclass
class Provider:
    name: str
    kind: str
    list_tools: Callable[[], list]
    available: Callable[[], bool]
    description: str = ""


class InstrumentRegistry:
    def __init__(self):
        self._lock = threading.Lock()
        self.providers: dict[str, Provider] = {}

    def register(self, name: str, kind: str, list_tools: Callable[[], list],
                 available: Callable[[], bool] = lambda: True, description: str = "") -> None:
        if kind not in KINDS:
            raise ValueError(f"unknown instrument kind {kind}")
        with self._lock:
            self.providers[name] = Provider(name, kind, list_tools, available, description)

    def tools(self, kinds: tuple[str, ...] | None = None, names: list[str] | None = None) -> list:
        out, seen = [], set()
        for p in list(self.providers.values()):
            if (kinds and p.kind not in kinds) or (names is not None and p.name not in names):
                continue
            try:
                if not p.available():
                    continue
                for t in p.list_tools():
                    if t.name not in seen:
                        seen.add(t.name)
                        out.append(t)
            except Exception:                    # one broken provider never hides the others
                continue
        return out

    def describe(self) -> list[dict]:
        rows = []
        for p in self.providers.values():
            try:
                up = bool(p.available())
                names = [t.name for t in p.list_tools()] if up else []
            except Exception as e:
                up, names = False, [f"(error: {e})"]
            rows.append({"name": p.name, "kind": p.kind, "available": up, "tools": names, "description": p.description})
        return rows


def default_registry() -> InstrumentRegistry:
    """The builtin catalog and the enabled environments; the backend adds MCP, forge and computer."""
    from ..environments import enabled
    from .tools import CATALOG
    reg = InstrumentRegistry()
    groups: dict[str, list] = {}
    for t in CATALOG:
        groups.setdefault(t.group, []).append(t)
    for g, ts in groups.items():
        reg.register(f"builtin:{g}", "builtin", lambda ts=ts: ts, description=f"Herzian's {g} tools")
    for env in enabled():
        reg.register(f"env:{env.name}", "environment", env.tools, env.available, env.description)
    return reg

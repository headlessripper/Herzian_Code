"""What the Settings rows mean for a session: budgets, tools, memory and the person's instructions.
One place reads the settings; the session and the gate only receive the result."""
from __future__ import annotations

import re

from ..instruments.tools import CATALOG

from dataclasses import replace

from Core.config import setting

WEB_COPY_CHARS = setting("HERZIAN_WEB_COPY_CHARS", 160, "Characters copied verbatim from a fetched page that count as putting the internet into a file.")
SPECIALIST_MIN_TRIALS = setting("HERZIAN_SPECIALIST_MIN_TRIALS", 2, "Jobs a cortex needs in a specialty before routing trusts its record.")

WEB_TOOLS = {t.name for t in CATALOG if t.group == "web"}
WRITE_TOOLS = ("write_file", "edit_file", "append_file")


def guard_web_copies(tools: dict, chars: int = WEB_COPY_CHARS) -> None:
    """Settings > Use the internet while making files, off: Alpha may read the web, but a file write that
    carries a long verbatim run of what it fetched is refused. Replaces the session's tool entries (the
    shared catalog is never changed)."""
    fetched: list[str] = []

    def reading(t):
        def fn(ctx, **a):
            out = t.fn(ctx, **a)
            if isinstance(out, str) and not out.startswith("error:"):
                fetched.append(out)
            return out
        return replace(t, fn=fn)

    def writing(t):
        def fn(ctx, **a):
            for v in a.values():
                if isinstance(v, str) and len(v) >= chars and any(copied(v, page, chars) for page in fetched):
                    return ("error: not allowed: this puts text fetched from the internet into a file, and "
                            "Settings > Use the internet while making files is off. Write it in your own words.")
            return t.fn(ctx, **a)
        return replace(t, fn=fn)

    for name, t in list(tools.items()):
        if t.group == "web":
            tools[name] = reading(t)
        elif name in WRITE_TOOLS:
            tools[name] = writing(t)


def copied(text: str, page: str, chars: int) -> bool:
    """True when `text` holds a run of `chars` characters (spaces squeezed) found verbatim in `page`."""
    squeeze = lambda s: " ".join(s.split())
    t, p = squeeze(text), squeeze(page)
    step = max(1, chars // 4)
    return any(t[i:i + chars] in p for i in range(0, max(1, len(t) - chars + 1), step))


def best_cortex(record: dict, agent: str, candidates: list[str], min_trials: int = SPECIALIST_MIN_TRIALS) -> str | None:
    """The cortex with the best (smoothed) record in a specialty, among those that can answer now."""
    rows = record.get(agent, {})
    scored = [((w + 1) / (n + 2), cid) for cid, (w, n) in rows.items() if cid in candidates and n >= min_trials]
    return max(scored)[1] if scored else None
INSTALL_TOOLS = {"pip_install", "npm_install"}
SPECIALIST_TOOLS = {"delegate", "spawn_subagent", "deploy_agent", "agent_status", "wait_agent", "stop_agent", "task_graph"}

_UNITS = {"step": "steps", "steps": "steps", "token": "tokens", "tokens": "tokens", "tok": "tokens",
          "min": "minutes", "mins": "minutes", "minute": "minutes", "minutes": "minutes", "m": "minutes"}


def parse_budgets(items) -> dict:
    """["25 steps", "200k tokens", "30 min"] -> {"steps": 25, "tokens": 200000, "minutes": 30}."""
    out = {}
    for i, it in enumerate(items or []):
        bare = re.fullmatch(r"\s*(\d+)\s*", str(it))
        if bare and i < 2:                       # Settings' Budgets row: [steps, minutes, dollars] by position
            out[("steps", "minutes")[i]] = int(bare.group(1))
            continue
        m = re.fullmatch(r"\s*(\d+(?:\.\d+)?)([kKmM]?)\s*([a-zA-Z]+)\s*", str(it))
        if not m or m.group(3).lower() not in _UNITS:
            continue
        n = float(m.group(1)) * {"": 1, "k": 1_000, "m": 1_000_000}[m.group(2).lower()]
        out[_UNITS[m.group(3).lower()]] = int(n)
    return out


def session_options(settings: dict, *, max_steps: int = 40, budget_tokens: int = 400_000, max_minutes: int = 60) -> dict:
    b = parse_budgets(settings.get("code.budgets"))
    denied: set[str] = set()
    if settings.get("capabilities.webLearning") is False or settings.get("capabilities.browser") == "off":
        denied |= WEB_TOOLS
    if settings.get("capabilities.downloads") == "off":
        denied |= INSTALL_TOOLS
    if settings.get("capabilities.specialists") is False:
        denied |= SPECIALIST_TOOLS
    remember = settings.get("alpha.remember") is not False
    extras = {"forge": settings.get("capabilities.forge") is not False,
              "computer": settings.get("capabilities.computerUse") is True,
              "webIntoFiles": settings.get("capabilities.internetInFiles") is True,
              "sites": [str(s) for s in [*(settings.get("capabilities.downloadSites") or []), *(settings.get("code.allowedSites") or [])]],
              "hardware": settings.get("bridge.readHardware") is not False,
              "route": settings.get("code.routeSpecialists") is True}
    instructions = str(settings.get("alpha.instructions") or "").strip()
    return {"max_steps": b.get("steps", max_steps), "budget_tokens": b.get("tokens", budget_tokens),
            "max_minutes": b.get("minutes", max_minutes), "denied": denied, "learn": remember,
            "recall": "lessons" if remember else "none", **extras,
            "guidance": f"The person's standing instructions:\n{instructions}" if instructions else ""}

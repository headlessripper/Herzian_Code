"""The tools a job starts with: the essentials, plus the few its objective calls for, within the
number the model handles well (instruments/profiles.py). Everything else (MCP servers, environments, forged tools)
stays one capability_search away and callable through call_tool, so a model with a short tool list still reaches all
of them (instruments/capabilities.py). The objective's tools are found by the same discovery: stems, synonyms, rarity, and the
meaning of the words when an embedder is there (ToolBox.search)."""
from __future__ import annotations

import re

from Core.config import setting

SHORTLIST_EXTRA = setting("HERZIAN_SHORTLIST_EXTRA", 4, "Tools beyond the essentials a job preloads for its objective.")

# Kept first when a toolset is trimmed: the tools almost every job uses.
ESSENTIAL = ("read_file", "edit_file", "write_file", "list_files", "grep", "glob", "run_command", "run_tests",
             "deploy_agent", "wait_agent", "outline", "find_symbol", "knowledge", "code_search", "recall_output",
             "capability_search", "capability", "call_tool", "use_skill", "ask_user")
WEB = ("web_search", "browse", "browser_click", "browser_type", "browser_read", "web_fetch")
_WEB_CUES = re.compile(r"https?://|\bwww\.|\bweb(?:site|page)?\b|\bbrowser?\b|\bonline\b|\binternet\b|\bsearch (?:the )?web\b|"
                       r"\bgoogle\b|\burl\b|\bdocs? (?:site|page)\b|\blatest version\b|\bnpm\b|\bpypi\b", re.I)
_STOP = frozenset("the a an and or to of in on for with this that it is be my our your please can you could add fix make "
                  "change update file files code project repo".split())


def wants_web(objective: str) -> bool:
    return bool(_WEB_CUES.search(objective or ""))


def _score(words: set[str], tool) -> int:
    hay = set(re.findall(r"[a-z]+", (tool.name.replace("_", " ") + " " + tool.description + " " + tool.group).lower()))
    return len(words & hay)


def shortlist(box, objective: str, max_tools: int, extra: int | None = None) -> list[str]:
    """Reorder and trim `box.loaded` for this objective; returns the loaded names."""
    extra = int(SHORTLIST_EXTRA if extra is None else extra)
    web = wants_web(objective)
    loaded = [n for n in box.loaded if web or n not in WEB]
    words = {w for w in re.findall(r"[a-z]+", (objective or "").lower()) if len(w) > 2 and w not in _STOP}
    if words and extra > 0:
        found = [t.name for t in box.search(objective or "") if t.name not in loaded and (web or t.name not in WEB)]
        if not found:                                   # the old lexical overlap, when discovery finds nothing
            scored = sorted(((_score(words, t), t.name) for t in box.tools.values()
                             if box._ok(t.name) and t.name not in loaded and (web or t.name not in WEB)), reverse=True)
            found = [n for s, n in scored if s >= 2]
        loaded += found[:extra]
    first = [n for n in ESSENTIAL if n in loaded]
    rest = [n for n in loaded if n not in first]
    cap = max(1, int(max_tools))
    # the way to everything else always stays: capability_search finds and loads, capability inspects, requests and
    # creates, call_tool calls anything by name
    musts = [m for m in ("capability_search", "capability", "call_tool") if m in box.tools and box._ok(m)][:cap]
    keep = [n for n in first + rest if n not in musts][:max(0, cap - len(musts))] + musts
    box.loaded = keep
    return keep

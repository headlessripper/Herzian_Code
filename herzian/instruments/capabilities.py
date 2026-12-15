"""Herzian Capability Intelligence: the one place that knows what Herzian can do for a task, and how to get it.

A model only sees the tools loaded into its interface: a shortlist, kept small for its context window. This layer
stands between the model and everything else Herzian has, so the model never takes the limits of its interface for
the limits of the platform.

  registry    every capability, whatever provides it: native tools, connected (or not) MCP servers, specialist
              models, deployable agents, browser and computer control, installed applications, tools Herzian made,
              each with a live state (exposed, available, held back, disabled, disconnected, not installed, loading,
              failed) and the reason when it is not usable now
  discovery   an outcome ("inspect a 3D model and render it") to capabilities: words, their stems and meaning
              (the same discovery as the tool list, plus embeddings), the outcome's intent (vision, audio, web, 3D ...)
              and what a tool depends on; structured results, and the usable ones exposed at once
  meta-tools  capability_search (find and load) and capability (inspect, status, load, request, create)
  contract    a compact, live statement injected by the harness: how much is exposed, what else exists, what is not
              available and why, and how to reach it
  resolver    what a request plainly needs, prepared before the model asks: an image for a model that cannot see
              goes to the vision specialist, an audio file to transcription, a link to the web tools, and so on

The three authorities stay apart: the model decides what is needed, this layer finds how it can be had, and the
permission gate (permissions.py) decides whether it may run. Creating a tool goes through the Forge (sandboxed
tests, the person's review) and is never the same step as running it.
"""
from __future__ import annotations

import json
import os
import re
from dataclasses import asdict, dataclass
from typing import Callable

from Core.config import setting

SEARCH_LIMIT = setting("HERZIAN_CAPABILITY_RESULTS", 8, "Capabilities one capability_search returns at most.")
AUTO_LOAD = setting("HERZIAN_CAPABILITY_AUTOLOAD", 6, "Usable tools one capability_search exposes to the model at once.")
RESOLVE_MAX = setting("HERZIAN_CAPABILITY_RESOLVE_MAX", 6,
                      "Tools the harness exposes by itself for what a request plainly needs (an image, audio, a link ...).")

META = ("capability_search", "capability", "tool_search", "call_tool")      # the interface to the rest, never searched
USABLE = ("exposed", "available")

# What an outcome is about: its words -> the capability category, and the tools that usually do it.
INTENTS: dict[str, tuple[str, tuple[str, ...]]] = {
    "vision": (r"\b(images?|pictures?|photos?|screenshots?|png|jpe?g|gif|webp|diagrams?|mockups?|what.{0,12}see)\b",
               ("describe_image", "view_image", "compare_images")),
    "audio": (r"\b(audio|voice (memo|note|recording)|recordings?|transcri\w*|speech|mp3|wav|m4a|flac|ogg|podcast)\b",
              ("transcribe_audio",)),
    "documents": (r"\b(pdf|docx?|documents?|attachments?|spreadsheets?|xlsx|slides?|pptx)\b",
                  ("read_attachment", "search_attachment")),
    "web": (r"(https?://|\bwww\.|\b(web|websites?|online|internet|look (it )?up|search for|latest|news|documentation)\b)",
            ("web_search", "web_fetch", "browse")),
    "browser": (r"\b(browser|click|log ?in|sign ?in|fill (in|out)|forms?|navigate|web ?page)\b",
                ("browse", "browser_read", "browser_click", "browser_type")),
    "computer": (r"\b(desktop|windows? on|my screen|mouse|keyboard|press keys|open (the )?app)\b",
                 ("screenshot", "list_windows", "click_at", "type_text")),
    "3d": (r"\b(3d|cad|blender|mesh(es)?|geometry|render(ing)?|stl|obj|fbx|gltf|scene)\b", ()),
    "agents": (r"\b(in parallel|background|agents?|delegate|whole (repo|codebase|project)|many files|at the same time)\b",
               ("deploy_agent", "wait_agent", "list_agents")),
    "git": (r"\b(git|commit|branch(es)?|diff|history|blame|merge)\b", ("git_status", "git_diff", "git_log")),
    "tests": (r"\b(tests?|pytest|vitest|jest|failing|coverage)\b", ("run_tests",)),
    "packages": (r"\b(install|dependency|dependencies|package|pip|npm)\b", ("pip_install", "npm_install", "dependencies")),
    "plugins": (r"\b(plugins?|extensions?|integrations?|connectors?|mcp)\b", ()),
}
_INTENT_RE = {k: re.compile(p, re.I) for k, (p, _) in INTENTS.items()}

# A tool and the ones it is rarely used without: loading it brings them.
DEPENDS = {"browser_click": ("browse", "browser_read"), "browser_type": ("browse", "browser_read"),
           "browse": ("browser_read",), "git_commit": ("git_add", "git_status"), "click_at": ("screenshot",),
           "type_text": ("screenshot", "focus_window"), "deploy_agent": ("wait_agent", "agent_status"),
           "compare_images": ("view_image",), "forge_tool": ("compose_tool",)}

_CATEGORY = {"files": "files", "code": "code", "tests": "tests", "shell": "commands", "git": "git", "packages": "packages",
             "build": "build", "data": "data", "docs": "docs", "web": "web", "alpha": "memory, agents and specialists",
             "mcp": "MCP", "computer": "computer", "forged": "made by Herzian", "forge": "made by Herzian"}
_ACTIONS = ("inspect", "status", "load", "request", "create")

IMAGE_EXT = (".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp")
AUDIO_EXT = (".mp3", ".wav", ".m4a", ".flac", ".ogg", ".opus", ".aac", ".webm")
DOC_EXT = (".pdf", ".docx", ".doc", ".xlsx", ".pptx", ".odt", ".rtf")


@dataclass
class Capability:
    id: str
    name: str
    description: str
    provider: str            # builtin | mcp:<server> | plugin:<id> | forge | computer | environment:<name> | specialist | agent | skill
    category: str
    kind: str = "tool"       # tool | specialist | agent | skill | provider (an MCP server, a plugin, an application)
    tool: str = ""           # the tool that runs it ("" when it is a provider of tools)
    state: str = "available"
    reason: str = ""         # why it is not usable now, and what would make it usable
    permission: str = ""     # what using it takes in this mode: allow | ask | deny

    @property
    def usable(self) -> bool:
        return self.state in USABLE


def intents(text: str) -> list[str]:
    return [k for k, rx in _INTENT_RE.items() if rx.search(text or "")]


def _provider(t) -> str:
    if "__" in t.name or t.group == "mcp":
        return "mcp:" + (t.name.split("__", 1)[0] if "__" in t.name else "server")
    if t.group in ("forged", "forge"):
        return "forge"
    if t.group == "computer":
        return "computer"
    if t.group.startswith("env") or t.group == "environment":
        return "environment"
    return "builtin"


def _category(t) -> str:
    if t.name in ("describe_image", "view_image", "compare_images"):
        return "vision"
    if t.name.startswith("browser") or t.name == "browse":
        return "browser"
    return _CATEGORY.get(t.group, t.group)


class CapabilityIntelligence:
    """The capability layer of one task. `box` is its ToolBox; `sources` lists the capabilities that are not tools
    in the box (specialists, agents, MCP servers, applications, disabled providers); `request` asks Herzian for one
    that is not usable now (reconnect a server, tell the person) and says what happened."""

    def __init__(self, box, sources: Callable[[], list[Capability]] | None = None,
                 request: Callable[[Capability, str], str] | None = None, blind: bool = False):
        self.box = box
        self.sources = sources or (lambda: [])
        self.request_fn = request
        self.blind = blind

    # ---- the registry ---------------------------------------------------------------------------------------
    def index(self) -> list[Capability]:
        box, gate = self.box, getattr(self.box.ctx, "gate", None)
        rows: list[Capability] = []
        for n, t in box.tools.items():
            if n in META:
                continue
            perm = _permission(gate, t.perm)
            if not box._ok(n):
                st, why = "held back", "not in this mode: it opens when the work runs as a job (start_job)"
            elif perm == "deny":
                st, why = "held back", f"{t.perm} is not allowed in {getattr(gate, 'mode', '?')} mode; the person can change the mode"
            else:
                st, why = ("exposed" if n in box.loaded else "available"), ""
            rows.append(Capability(n, n, t.description, _provider(t), _category(t), "tool", n, st, why, perm))
        have = {r.id for r in rows}
        try:
            extra = list(self.sources() or [])
        except Exception as e:                          # a broken source never hides the rest
            extra = [Capability("sources", "other providers", "", "herzian", "herzian", "provider", "", "failed", str(e)[:200])]
        by_id = {r.id: r for r in rows}
        for c in extra:
            if c.id in have:                            # a tool the box holds: its provider knows if it can run now
                if not c.usable and by_id[c.id].usable:
                    by_id[c.id].state, by_id[c.id].reason = c.state, c.reason
                continue
            if c.kind == "tool" and c.tool in box.tools:    # known to the box already
                continue
            if c.tool and c.state in USABLE and c.tool in box.tools:
                c.state = "exposed" if c.tool in box.loaded else "available"
                if not box._ok(c.tool):
                    c.state, c.reason = "held back", "it opens when the work runs as a job (start_job)"
            rows.append(c)
        return rows

    def counts(self, rows: list[Capability] | None = None) -> dict:
        rows = rows if rows is not None else self.index()
        tools = [r for r in rows if r.kind == "tool"]
        return {"exposed": sum(r.state == "exposed" for r in tools), "available": sum(r.state == "available" for r in tools),
                "heldBack": sum(r.state == "held back" for r in tools), "registered": len(tools),
                "specialists": sum(r.kind == "specialist" for r in rows), "agents": sum(r.kind == "agent" for r in rows),
                "skills": sum(r.kind == "skill" for r in rows), "plugins": sum(r.provider.startswith("plugin:") and r.kind == "provider" for r in rows),
                "providers": sum(r.kind == "provider" for r in rows),
                "unavailable": sum(not r.usable and r.state != "held back" for r in rows)}

    # ---- discovery --------------------------------------------------------------------------------------------
    def discover(self, need: str, rows: list[Capability] | None = None) -> list[Capability]:
        rows = rows if rows is not None else self.index()
        by_id = {r.id: r for r in rows}
        score: dict[str, float] = {}
        ranked = [t.name for t in self.box.search(need, include_held=True)] if need else []
        for i, n in enumerate(ranked):                  # the tool discovery: stems, meaning, rarity
            score[n] = score.get(n, 0.0) + 10.0 / (i + 1)
        words = _words(need)
        for r in rows:                                  # the rest by their words
            if r.kind != "tool":
                hit = len(words & _words(f"{r.name} {r.description} {r.category} {r.provider}"))
                if hit:
                    score[r.id] = score.get(r.id, 0.0) + 2.0 * hit
        for k in intents(need):                         # what the outcome is about
            for n in INTENTS[k][1]:
                if n in by_id:
                    score[n] = score.get(n, 0.0) + 6.0
            for r in rows:
                if r.category == k or (k == "3d" and r.provider.startswith("environment")) \
                        or (k == "vision" and r.kind == "specialist" and r.tool == "describe_image") \
                        or (k == "agents" and r.kind == "agent") or (k == "plugins" and (r.provider.startswith("plugin:") or r.category == "MCP")):
                    score[r.id] = score.get(r.id, 0.0) + 4.0
        if self.blind is False and "describe_image" in score:
            score["describe_image"] -= 3.0               # a model that sees images rarely needs the specialist
        order = sorted((s, i) for i, s in score.items() if s > 0 and i in by_id)
        out = [by_id[i] for s, i in sorted(order, key=lambda x: (-x[0], x[1]))]
        return out[: max(1, int(SEARCH_LIMIT))]

    def expose(self, names: list[str]) -> list[str]:
        """Load usable tools (and what they depend on) into the model's interface; returns those newly loaded."""
        box, done = self.box, []
        for n in names:
            for m in (n, *DEPENDS.get(n, ())):
                if m in box.tools and box._ok(m) and m not in box.loaded and _permission(box.ctx.gate, box.tools[m].perm) != "deny":
                    box.loaded.append(m)
                    done.append(m)
        return done

    def search(self, need: str) -> str:
        need = (need or "").strip()
        if need.lower() in ("", "all", "list", "everything", "catalog", "tools", "all tools", "every tool", "list all",
                            "capabilities", "all capabilities"):
            return self.catalog()
        rows = self.index()
        found = self.discover(need, rows)
        load = [r.tool for r in found if r.usable and r.tool][: max(1, int(AUTO_LOAD))]
        loaded = self.expose(load)
        out = {"need": need, "loadedNow": loaded, "matches": [self._row(r) for r in found]}
        if not found or not any(r.usable for r in found):
            out["next"] = self._alternatives(need, found)
        elif loaded:
            out["next"] = "the loaded tools are in your list now; call them directly (or by name with call_tool)"
        return json.dumps(out, ensure_ascii=False)

    def _alternatives(self, need: str, found: list[Capability]) -> str:
        ways = []
        blocked = [r for r in found if not r.usable]
        if blocked:
            ways.append("some exist but are not usable now (see each one's reason); capability(action='request', "
                        f"name='{blocked[0].id}') asks Herzian to make one usable")
        if self.box._ok("deploy_agent"):
            ways.append("an agent can do it with its own tools (deploy_agent)")
        if "start_job" in self.box.tools and self.box._ok("start_job"):
            ways.append("a job brings the full workbench (start_job)")
        ways.append("capability(action='create', name='<what it should do>') checks whether existing tools can be "
                    "combined, else starts the Forge (a new tool, tested in a sandbox and reviewed by the person)")
        ways.append("try other words for the outcome, or capability_search('all') for every tool by group")
        return "; ".join(ways) + ". Only after these say Herzian cannot do it, and name the actual limit."

    def _row(self, r: Capability) -> dict:
        d = {"name": r.id, "what": r.description[:160], "provider": r.provider, "state": r.state}
        if r.reason:
            d["why"] = r.reason
        if r.permission == "ask":
            d["permission"] = "the person is asked when it runs"
        if r.kind == "specialist" and r.tool:
            d["use"] = f"call {r.tool}"
        elif r.kind == "agent":
            d["use"] = f"deploy_agent(agent='{r.id.split(':', 1)[1]}', objective=...)"
        elif r.kind == "skill":
            d["use"] = f"use_skill(name='{r.name}')"
        if r.provider.startswith("plugin:") and r.kind != "provider":
            d["from"] = r.provider
        return d

    # ---- the capability meta-tool -----------------------------------------------------------------------------
    def act(self, action: str, name: str = "", why: str = "") -> str:
        action = (action or "inspect").strip().lower()
        if action not in _ACTIONS:
            return f"error: action must be one of {', '.join(_ACTIONS)}"
        if action == "create":
            return self.create(name or why)
        rows = self.index()
        names = [x.strip() for x in re.split(r"[,\s]+", name or "") if x.strip()]
        if action == "status" and not names:
            return json.dumps({"counts": self.counts(rows), "notUsable": [self._row(r) for r in rows if not r.usable
                                                                         and r.state != "held back"][:20]})
        if not names:
            return "error: name the capability (a tool name, specialist:vision, agent:<id> or mcp:<server>)"
        picked = [r for r in rows if r.id in names or r.tool in names or r.provider in names]
        if not picked:
            alt = [r.id for r in self.discover(" ".join(names), rows)][:5]
            return json.dumps({"error": f"no capability named {', '.join(names)}", "closest": alt})
        if action == "load":
            loaded = self.expose([r.tool for r in picked if r.tool and r.usable])
            return json.dumps({"loadedNow": loaded, "notLoaded": [self._row(r) for r in picked if not r.usable]})
        if action == "request":
            return "\n".join(self._request(r, why) for r in picked[:3])
        return json.dumps([self._inspect(r) for r in picked[:5]], ensure_ascii=False)

    def _inspect(self, r: Capability) -> dict:
        d = self._row(r)
        d["description"] = r.description
        t = self.box.tools.get(r.tool) if r.tool else None
        if t is not None:
            d["arguments"] = {k: v.get("description", v.get("type", "")) for k, v in (t.params or {}).items()}
            d["required"] = list(t.required)
            d["needs"] = {"read": "reading", "edit": "editing files", "run": "running programs", "network": "the network"}.get(t.perm, t.perm)
            if DEPENDS.get(t.name):
                d["usedWith"] = list(DEPENDS[t.name])
        return d

    def _request(self, r: Capability, why: str) -> str:
        if r.usable:
            got = self.expose([r.tool]) if r.tool else []
            return f"{r.id} is usable" + (f"; loaded {', '.join(got)}" if got else "")
        if r.state == "held back" and "start_job" in (r.reason or ""):
            return f"{r.id} opens in a job: call start_job with the work, and the job has it"
        if self.request_fn is None:
            return f"{r.id} is {r.state}: {r.reason or 'Herzian cannot make it usable from here'}"
        try:
            return self.request_fn(r, why)
        except Exception as e:
            return f"{r.id}: the request failed: {e}"

    def create(self, need: str) -> str:
        """A capability nothing provides: combine existing tools when they cover it, else the Forge workflow."""
        if not need:
            return "error: say what the new capability should do"
        rows = self.index()
        near = [r for r in self.discover(need, rows) if r.usable and r.kind == "tool"][:4]
        forge = [n for n in ("compose_tool", "forge_tool") if n in self.box.tools and self.box._ok(n)]
        out = {"need": need, "existingThatMayCover": [self._row(r) for r in near]}
        if not forge:
            out["forge"] = ("the Forge is off for this session, so no new tool can be made here; combine the tools above, "
                            "deploy an agent, or tell the person what is missing")
            return json.dumps(out, ensure_ascii=False)
        loaded = self.expose(forge)
        out["loadedNow"] = loaded
        out["steps"] = [
            "1. If the tools above do it together, call compose_tool with the steps (no new code).",
            "2. Else define the tool: a snake_case name, one-line description, its arguments.",
            "3. Write tool.py (run(**kwargs) -> str) and test_tool.py with representative inputs and checks of the output.",
            "4. Call forge_tool: it runs the test in a sandbox and refuses code that does not pass.",
            "5. The person reviews it; until they approve it, no job can run it (creating is not running).",
            "6. Once approved it is a versioned capability: capability_search finds it in later work.",
        ]
        return json.dumps(out, ensure_ascii=False)

    # ---- what the model is told -------------------------------------------------------------------------------
    def catalog(self) -> str:
        rows = self.index()
        c = self.counts(rows)
        groups: dict[str, list[str]] = {}
        for r in rows:
            if r.kind == "tool" and r.state != "held back":
                groups.setdefault(r.category, []).append(r.id + ("*" if r.state == "exposed" else ""))
        lines = [f"Herzian's capabilities for this task: {c['exposed']} tools exposed to you now (marked *), "
                 f"{c['available']} more ready to load, {c['heldBack']} held back in this mode. Load any with "
                 "capability_search (by what it does) or call it by name with call_tool."]
        for g in sorted(groups, key=lambda x: (-len(groups[x]), x)):
            lines.append(f"- {g} ({len(groups[g])}): " + ", ".join(sorted(groups[g])))
        for kind, label in (("specialist", "Specialist models"), ("agent", "Agents you can deploy"), ("skill", "Skills (use_skill)"),
                            ("provider", "Providers (MCP servers, plugins, applications)")):
            items = [f"{r.name} ({r.state}{': ' + r.reason if r.reason and not r.usable else ''})" for r in rows if r.kind == kind]
            if items:
                lines.append(f"{label}: " + "; ".join(items[:16]))
        held = [r.id for r in rows if r.kind == "tool" and r.state == "held back"]
        if held:
            lines.append(f"Held back here ({len(held)}): " + ", ".join(sorted(held)[:30]) + (" ..." if len(held) > 30 else ""))
        return "\n".join(lines)

    def status_line(self) -> str:
        rows = self.index()
        c = self.counts(rows)
        parts = [f"{c['exposed']} tools are exposed to you now; {c['available']} more are ready to load"]
        if c["heldBack"]:
            parts.append(f"{c['heldBack']} more open in a job (start_job)")
        spec = [f"{r.name} {r.state}" for r in rows if r.kind == "specialist"]
        if spec:
            parts.append("specialists: " + ", ".join(spec))
        if c["agents"]:
            parts.append(f"{c['agents']} agents can be deployed")
        if c["skills"]:
            parts.append(f"{c['skills']} skills (use_skill)")
        prov = [f"{r.name} {r.state}" for r in rows if r.kind == "provider"]
        if prov:
            parts.append("providers: " + ", ".join(prov[:8]))
        return "; ".join(parts) + "."

    def note(self) -> str:
        """The live description of capability_search: the counts, in the tool list every model reads."""
        c = self.counts()
        return (f"Find capabilities by the outcome you need and load them. Your tool list is a shortlist: {c['exposed']} "
                f"of the {c['exposed'] + c['available']} tools Herzian has for this task are exposed"
                + (f", {c['heldBack']} more open in a job" if c["heldBack"] else "")
                + ", plus specialist models, agents and providers. Query 'all' lists everything by group with its state.")

    def contract(self) -> str:
        from Core.system_msg import render
        return render("alpha_code/capability_contract", status=self.status_line())

    # ---- the resolver: prepared before the model has to ask ---------------------------------------------------
    def resolve(self, text: str, attachments: list[str] | None = None) -> str:
        files = [str(a) for a in attachments or []]
        low = [f.lower() for f in files]
        wants: list[str] = []
        notes: list[str] = []
        rows = {r.id: r for r in self.index()}
        images = [f for f in low if f.endswith(IMAGE_EXT)]
        audio = [f for f in low if f.endswith(AUDIO_EXT)]
        docs = [f for f in low if f.endswith(DOC_EXT)]
        found = set(intents(text))
        if images or ("vision" in found and self.blind):
            if self.blind:
                spec = next((r for r in rows.values() if r.kind == "specialist" and r.tool == "describe_image"), None)
                if spec is not None and not spec.usable:
                    notes.append(f"Your model cannot see images and the vision specialist is {spec.state}"
                                 + (f" ({spec.reason})" if spec.reason else "") + "; say so rather than guessing at an image.")
                else:
                    wants.append("describe_image")
                    notes.append("Your model cannot see images: describe_image (the vision specialist) is loaded; "
                                 "use it for every image.")
            elif images:
                notes.append("The attached images are in your context: you see them directly.")
        if audio or "audio" in found:
            r = rows.get("transcribe_audio")
            if r is not None and r.usable:
                wants.append("transcribe_audio")
                notes.append("transcribe_audio is loaded for the audio.")
            elif r is not None:
                notes.append(f"Speech recognition is {r.state}" + (f" ({r.reason})" if r.reason else "") + ".")
        if docs:
            wants += ["read_attachment", "search_attachment"]
        for k in ("web", "browser", "computer", "agents", "3d"):
            if k in found:
                wants += [n for n in INTENTS[k][1] if n in rows and rows[n].usable][:3]
                if k == "3d":
                    env = [r for r in rows.values() if r.provider.startswith("environment")]
                    usable = [r.id for r in env if r.usable and r.kind == "tool"][:4]
                    wants += usable
                    if not usable:
                        missing = [f"{r.name}: {r.reason}" for r in env if not r.usable][:2]
                        notes.append("No 3D application is usable here" + (" (" + "; ".join(missing) + ")" if missing else "") + ".")
        loaded = self.expose(list(dict.fromkeys(wants))[: max(1, int(RESOLVE_MAX)) + 2])
        if loaded:
            notes.insert(0, "Herzian prepared these for this request: " + ", ".join(loaded) + ".")
        return " ".join(notes)


def _permission(gate, perm: str) -> str:
    if gate is None:
        return "allow"
    try:
        from .permissions import POLICY
        return POLICY[gate.mode][perm]
    except Exception:
        return "ask"


def _words(text: str) -> set[str]:
    from .tools import _STOP, _stem
    return {_stem(w) for w in re.findall(r"[a-z0-9]+", (text or "").lower()) if len(w) > 2 and w not in _STOP}


def file_kind(path: str) -> str:
    p = path.lower()
    return "image" if p.endswith(IMAGE_EXT) else "audio" if p.endswith(AUDIO_EXT) else "document" if p.endswith(DOC_EXT) \
        else "folder" if os.path.isdir(path) else "file"

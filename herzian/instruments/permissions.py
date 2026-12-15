"""The permission gate: every action passes through it.

One source of truth: the folders the person allowed in the app (with read, edit or
run access) and the session's mode. The backend may narrow a mode but never widen
it; only the person widens (set_mode(..., by_user=True)). Passing a proof never
widens anything. Tool output can never change a rule: only answers from the person
(answer()) add an "always" rule."""
from __future__ import annotations

import fnmatch
import os
import uuid
from urllib.parse import urlparse
from dataclasses import dataclass, field
from pathlib import Path

from Core.config import setting

OPEN_WEB = setting("HERZIAN_OPEN_WEB", True, "Alpha reads any web site without asking (installs and downloads still ask)")
# The tools that only read the web: with OPEN_WEB they go to any site in every mode.
WEB_READERS = ("web_fetch", "http_get_json", "wiki_search", "web_search", "browse", "browser_click", "browser_type",
               "browser_read", "browser_scroll", "browser_back", "browser_js")

OUTSIDE_FOLDERS = setting("HERZIAN_OUTSIDE_FOLDERS", "ask-read",
                          "Outside the allowed folders: deny, ask-read (reading asks the person; editing and running are refused) or ask (everything asks).")

MODES = ("plan", "default", "accept-edits", "auto", "bypass")     # narrow -> wide
PERMS = ("read", "edit", "run", "network")
ACCESS = ("read", "edit", "run")                          # folder access, narrow -> wide

# What each mode does with each kind of action (inside allowed folders).
POLICY = {
    "plan": {"read": "allow", "edit": "deny", "run": "deny", "network": "deny"},
    "default": {"read": "allow", "edit": "ask", "run": "ask", "network": "ask"},
    "accept-edits": {"read": "allow", "edit": "allow", "run": "ask", "network": "ask"},
    # auto: Herzian answers its own asks (instruments/autoperm.py); only dangerous or unclear ones reach the person
    "auto": {"read": "allow", "edit": "ask", "run": "ask", "network": "ask"},
    "bypass": {"read": "allow", "edit": "allow", "run": "allow", "network": "allow"},
}


@dataclass
class Folder:
    path: str
    access: str = "edit"      # read | edit | run
    attached: bool = False    # granted because the person attached it: more than reading it is asked, not refused


@dataclass
class Decision:
    verdict: str              # allow | ask | deny
    reason: str
    ask_id: str | None = None


@dataclass
class AskRequest:
    id: str
    tool: str
    perm: str
    target: str
    command: str
    why: str
    always: str               # the rule an "always" answer would add


REGISTRY_HOST = {"pip_install": "pypi.org", "npm_install": "npmjs.com"}


def _covers(rule: str, what: str) -> bool:
    """Whether an "always" rule covers a target: "<folder>/*" covers the folder itself too (a command run in the
    project targets the project folder)."""
    if fnmatch.fnmatch(what, rule):
        return True
    if rule.endswith("*") and what:
        base = rule[:-1].rstrip("\\/")
        return bool(base) and os.path.normcase(os.path.normpath(what)) == os.path.normcase(os.path.normpath(base))
    return False


@dataclass
class PermissionGate:
    folders: list[Folder] = field(default_factory=list)
    mode: str = "default"
    always: list[tuple[str, str]] = field(default_factory=list)     # (tool, target glob)
    pending: dict[str, AskRequest] = field(default_factory=dict)
    log: list[dict] = field(default_factory=list)
    judge: object = None          # auto mode: (tool, perm, target, command, why) -> AutoDecision, for what the rules cannot tell
    on_auto: object = None        # auto mode: called with (tool, target or command, AutoDecision) for every decision
    learned: object = None        # auto mode: autoperm.Learned, what the person's answers taught
    strict: bool = False          # folder access is exact (an agent's gate): too little access is refused, not asked

    # ---- mode -------------------------------------------------------------------------
    def set_mode(self, mode: str, by_user: bool = False) -> bool:
        """Narrowing always works; widening only when the person asked for it."""
        if mode not in MODES:
            raise ValueError(f"unknown mode {mode}")
        if MODES.index(mode) > MODES.index(self.mode) and not by_user:
            return False
        self.mode = mode
        return True

    def set_command_rules(self, allow: list[str] | None = None, ask: list[str] | None = None) -> None:
        """Settings > Commands: globs run without asking, and globs that always ask (even in bypass)."""
        self.allow_commands = [str(a).strip() for a in (allow or []) if str(a).strip()]
        self.ask_commands = [str(a).strip() for a in (ask or []) if str(a).strip()]

    def set_trusted_sites(self, sites: list[str] | None) -> None:
        """Settings > Allowed download sites: network reads from these hosts (and their subdomains) go
        ahead without asking. A pip or npm install counts as a read from its registry."""
        self.trusted_sites = [str(s).strip().lower().removeprefix("https://").removeprefix("http://").strip("/")
                              for s in (sites or []) if str(s).strip()]

    def _trusted(self, tool: str, command: str) -> bool:
        sites = getattr(self, "trusted_sites", [])
        if not sites:
            return False
        host = urlparse(command).hostname if command.startswith(("http://", "https://")) else REGISTRY_HOST.get(tool)
        return bool(host) and any(host == s or host.endswith("." + s) for s in sites)

    def fork(self, folders: list[Folder] | None = None, free: list[str] | None = None) -> "PermissionGate":
        """A gate of its own for an agent: the same mode, rules and judge, its own folders, free folders, "always"
        answers and pending asks. Nothing an agent is granted ever widens the lead's gate."""
        g = PermissionGate(mode=self.mode, judge=self.judge, on_auto=self.on_auto, learned=self.learned)
        g.strict = True                  # an agent's folders are exactly what it was given: the lead's stay read-only
        g.set_folders(list(folders) if folders is not None else [Folder(f.path, f.access) for f in self.folders])
        g.always = list(self.always)
        g.set_free(list(free) if free is not None else [str(r) for r in getattr(self, "free", [])])
        g.set_command_rules(getattr(self, "allow_commands", []), getattr(self, "ask_commands", []))
        g.trusted_sites = list(getattr(self, "trusted_sites", []))
        return g

    @classmethod
    def open_for(cls, root: str) -> "PermissionGate":
        """Everything allowed inside one folder: for sandboxes (the proof's throwaway repos, tests). Never the default."""
        g = cls(mode="bypass")
        g.set_folders([Folder(str(root), "run")])
        return g

    @classmethod
    def read_only(cls, root: str) -> "PermissionGate":
        """Reads inside one folder, nothing else: what a process gets when its caller gave no gate."""
        g = cls(mode="plan")
        g.set_folders([Folder(str(root), "read")])
        return g

    def set_folders(self, folders: list[Folder]) -> None:
        self.folders = [Folder(str(Path(f.path).resolve()), f.access) for f in folders]

    def set_free(self, roots: list[str]) -> None:
        """Folders the person handed over whole (by default their user folder): reading, editing and running
        there go ahead without asking. Plan mode and the "always ask" command rules still hold."""
        self.free = [Path(r).resolve() for r in roots if r]

    def _is_free(self, target: str) -> bool:
        if not target:
            return False
        try:
            p = Path(target).resolve()
        except (OSError, ValueError):
            return False
        return any(p == r or r in p.parents for r in getattr(self, "free", []))

    # ---- the check ----------------------------------------------------------------------
    def _folder_for(self, target: str) -> Folder | None:
        if not target:
            return None
        try:
            p = Path(target).resolve()
        except (OSError, ValueError):
            return None
        best = None
        for f in self.folders:
            root = Path(f.path)
            if p == root or root in p.parents:
                if best is None or len(f.path) > len(best.path):
                    best = f
        return best

    def check(self, tool: str, perm: str, target: str = "", command: str = "", why: str = "") -> Decision:
        """Whether `tool` may do a `perm` action on `target` (a path; "" for none)."""
        if perm not in PERMS:
            return self._note(tool, Decision("deny", f"unknown permission {perm}"))
        if target and perm != "network":
            f = self._folder_for(target)
            need = {"read": "read", "edit": "edit", "run": "run"}[perm]
            if f is None:
                how = str(OUTSIDE_FOLDERS).lower()
                if self.mode != "plan" and (how == "ask" or (how == "ask-read" and need == "read")):
                    return self._ask_outside(tool, perm, target, command, why, need)
                return self._note(tool, Decision("deny", f"{target} is outside the allowed folders"))
            if ACCESS.index(f.access) < ACCESS.index(need):
                if f.attached and self.mode != "plan" and not self.strict:      # the person attached it: they decide
                    return self._ask_outside(tool, perm, target, command, why, need)
                return self._note(tool, Decision("deny", f"{f.path} allows {f.access}, not {need}"))
        verdict = POLICY[self.mode][perm]
        if perm == "network" and OPEN_WEB and tool in WEB_READERS:
            verdict = "allow"
        # The danger veto comes before every automatic allow: a free folder, an "always" answer or a learned
        # preference never lets a push, an rm -rf or a write to a key file through unasked. Only bypass mode
        # (the person's explicit choice) and the person's own Settings > Commands allow globs pass it.
        danger = self._danger(tool, perm, target, command) if verdict != "deny" and self.mode != "bypass" else None
        allowed_by_rule = bool(command) and any(fnmatch.fnmatch(command, g) for g in getattr(self, "allow_commands", []))
        if danger is not None and not allowed_by_rule:
            verdict = "ask"
        elif verdict == "ask" and perm != "network" and self._is_free(target):
            verdict = "allow"
        forced = danger is not None and not allowed_by_rule
        if command and verdict != "deny":
            if any(fnmatch.fnmatch(command, g) for g in getattr(self, "ask_commands", [])):
                verdict, forced = "ask", True
            elif verdict == "ask" and allowed_by_rule:
                verdict = "allow"
            elif verdict == "ask" and perm == "network" and not forced and self._trusted(tool, command):
                verdict = "allow"
        if verdict == "ask" and not forced and any(t == tool and _covers(g, target or command) for t, g in self.always):
            verdict = "allow"
        if forced and danger is not None:
            why = f"{why + ' · ' if why else ''}{danger}"
        if verdict == "ask" and self.mode == "auto" and not forced:
            from .autoperm import decide
            a = decide(tool, perm, target, command, why, self.judge, self.learned)
            if callable(self.on_auto):
                try:
                    self.on_auto(tool, target or command, a)
                except Exception:
                    pass
            if a.verdict == "allow":
                return self._note(tool, Decision("allow", f"auto mode ({a.by}): {a.reason}"))
            why = f"{why + ' · ' if why else ''}auto mode asks: {a.reason}"
        if verdict != "ask":
            return self._note(tool, Decision(verdict, f"{self.mode} mode: {perm} {verdict}"))
        rid = "ask-" + uuid.uuid4().hex[:8]
        base = self._always_base(target) if target else ""
        self.pending[rid] = AskRequest(rid, tool, perm, target, command, why or f"{tool} wants to {perm}",
                                       os.path.join(base, "*") if base else (command.split(" ")[0] + "*" if command else "*"))
        return self._note(tool, Decision("ask", f"{self.mode} mode asks before {perm}", rid))

    def _ask_outside(self, tool: str, perm: str, target: str, command: str, why: str, need: str) -> Decision:
        """Outside every allowed folder: the person decides (never auto mode); "always" grants that folder."""
        try:
            p = Path(target).resolve()
            base = str(p if p.is_dir() else p.parent)
        except (OSError, ValueError):
            base = ""
        rid = "ask-" + uuid.uuid4().hex[:8]
        req = AskRequest(rid, tool, perm, target, command,
                         (why + " · " if why else "") + f"{target} is outside the folders you allowed; 'always' allows {need} in {base}",
                         os.path.join(base, "*") if base else "*")
        req.grant = Folder(base, need) if base else None
        self.pending[rid] = req
        return self._note(tool, Decision("ask", f"outside the allowed folders: asks before {perm}", rid))

    @staticmethod
    def _danger(tool: str, perm: str, target: str, command: str) -> str | None:
        """Why the action is dangerous (irreversible, outward, credential-touching), or None."""
        if perm == "read":
            return None
        from .autoperm import danger_of
        return danger_of(tool, perm, target, command)

    def _always_base(self, target: str) -> str:
        """The folder an "always" answer covers: the target's own folder (the target itself when it
        is a folder), never above the allowed folder it sits in."""
        try:
            p = Path(target).resolve()
        except (OSError, ValueError):
            return ""
        base = p if p.is_dir() else p.parent
        f = self._folder_for(str(p))
        if f is not None:
            root = Path(f.path)
            if base != root and root not in base.parents:
                base = root
        return str(base)

    def answer(self, ask_id: str, choice: str) -> bool:
        """The person's answer (once | always | deny). True when the action may go ahead."""
        req = self.pending.pop(ask_id, None)
        if req is None:
            return False
        if self.mode == "auto" and self.learned is not None and choice in ("once", "always", "deny"):
            self.learned.record(req.tool, req.command, choice != "deny")
        if choice == "always":
            self.always.append((req.tool, req.always))
            grant = getattr(req, "grant", None)
            if grant is not None and grant.path:          # an outside folder the person allowed for good
                self.folders.append(Folder(str(Path(grant.path).resolve()), grant.access))
        return choice in ("once", "always")

    def _note(self, tool: str, d: Decision) -> Decision:
        self.log.append({"tool": tool, "verdict": d.verdict, "reason": d.reason})
        return d

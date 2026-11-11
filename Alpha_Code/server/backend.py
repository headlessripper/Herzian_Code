"""The backend behind the desktop contract: every method in desktop/src/contract/methods.ts.

State (sessions, settings, connectors, Alpha's mind) lives under the Alpha Code state
directory, never in the repo's live state/. API keys go to the OS keyring, never to a
settings file."""
from __future__ import annotations

import json
import os
import re
import subprocess
import threading
import time

from Core.config import setting
from Core.paths import state_dir

from ..contract import new_id, now
from ..core.internal import CortexInternal, NoInternal
from ..core.process import Mind
from ..instruments import keys
from ..instruments.agents import PRESET_AGENTS, SUBAGENTS_MAX, empty_agents
from ..instruments.cortex import PRESETS, CortexError, OpenAICortex, make_cortex
from ..instruments.mcp import MCPClient, MCPServerConfig
from ..instruments.permissions import MODES, Folder
from ..instruments.tools import CATALOG
from ..organs.self import PRINCIPLES
from ..organs.store import load_json, save_json
from .engine import Engine
from .forge import Forge
from .policy import best_cortex
from .plugins import BY_ID as PLUGINS_BY_ID, PLUGINS
from .remote import Remote
from .runner import Runner, clean as run_settings
from .session import Session

GIT_TIMEOUT_S = setting("ALPHA_AC_GIT_TIMEOUT_S", 60.0, "Seconds a git or gh command from the app may take.")
CORTEX_PROBE_S = setting("ALPHA_AC_CORTEX_PROBE_S", 1.0, "Seconds to wait for a local model server to answer a health check.")
SLEEP_AT = setting("ALPHA_AC_SLEEP_AT", "2:00", "When Alpha sleeps if Settings name no time (local, H:MM).")
SLEEP_WINDOW_MIN = setting("ALPHA_AC_SLEEP_WINDOW_MIN", 120, "Minutes after the sleep time a missed sleep still runs.")
SLEEP_CHECK_S = setting("ALPHA_AC_SLEEP_CHECK_S", 60.0, "Seconds between looks at the sleep clock.")
MORNING_HOUR = setting("ALPHA_AC_MORNING_HOUR", 7, "Local hour from which the morning summary is said.")


def sleep_due(t: time.struct_time, at: str, last_date: str | None) -> bool:
    """True inside the window after `at` ("H:MM") on a day Alpha has not slept yet."""
    m = re.fullmatch(r"\s*(\d{1,2})(?::(\d{2}))?\s*(am|pm)?\s*", at.lower())
    if not m:
        return False
    h, mi = int(m.group(1)) % 24, int(m.group(2) or 0)
    if m.group(3) == "pm" and h < 12:
        h += 12
    if m.group(3) == "am" and h == 12:
        h = 0
    since = (t.tm_hour * 60 + t.tm_min) - (h * 60 + mi)
    return 0 <= since < SLEEP_WINDOW_MIN and last_date != time.strftime("%Y-%m-%d", t)


CORTEX_PROBE_CACHE_S = setting("ALPHA_AC_CORTEX_PROBE_CACHE_S", 10.0, "Seconds a local model server's health is remembered.")

REMOTE = {"anthropic": "Anthropic (Claude)", "google": "Google (Gemini)"}
DEFAULT_SETTINGS = {"defaultCortex": "llama-server", "defaultMode": "default", "subagentsMax": SUBAGENTS_MAX,
                    "learning": True, "quarantineLessons": False, "notifications": True}


def _size_mb(root: str) -> int:
    total = 0
    for d, _, files in os.walk(root):
        for f in files:
            try:
                total += os.path.getsize(os.path.join(d, f))
            except OSError:
                pass
    return total // 2**20


class RpcError(Exception):
    def __init__(self, code: int, message: str):
        super().__init__(message)
        self.code = code


def _home() -> str:
    d = os.environ.get("ALPHA_CODE_HOME") or os.path.join(state_dir(), "alpha_code")
    os.makedirs(d, exist_ok=True)
    return d


class Backend:
    def __init__(self, home: str | None = None, emit=None, embedder=None):
        self.home = home or _home()
        self._emit = emit or (lambda ev, sid=None: None)
        self.mind = Mind.at(os.path.join(self.home, "mind"), embedder)
        self.sessions: dict[str, Session] = {}
        self.proposals: list[dict] = load_json(self._p("proposals.json"), [])
        self.settings = {**DEFAULT_SETTINGS, **load_json(self._p("settings.json"), {})}
        self.connectors: list[dict] = load_json(self._p("connectors.json"), [])
        self.tool_reviews: dict = load_json(self._p("tool_reviews.json"), {})
        self.downloads: list[dict] = []
        self._mcp: dict[str, MCPClient] = {}
        self._internal = None
        self._probes: dict[str, tuple[float, bool]] = {}
        self._lock = threading.RLock()
        self._load_sessions()
        self.engine = Engine(self.home, self.mind.lessons.embedder)
        self.forge = Forge(self)
        self.specialists: dict = load_json(self._p("specialists.json"), {})
        self.sleep_log: dict = load_json(self._p("sleep.json"), {})
        self._closing = threading.Event()
        self.remote = Remote(self)
        self.runner = Runner(self.home, self.emit, on_running=self._runner_up)
        if self.settings.get("code.remoteControl"):
            self._remote(True)

    # ---- plumbing -----------------------------------------------------------------------
    def _p(self, name: str) -> str:
        return os.path.join(self.home, name)

    def load(self, name: str, default):
        return load_json(self._p(name), default)

    def store(self, name: str, value) -> None:
        save_json(self._p(name), value)

    def _remote(self, on: bool) -> None:
        try:
            self.remote.start() if on else self.remote.stop()
        except OSError as e:
            self.settings["remote.error"] = f"Remote Control could not start: {e}"
        else:
            self.settings.pop("remote.error", None)

    def m_remote_status(self):
        return {"running": self.remote.running(), "links": self.remote.links(),
                **({"error": self.settings["remote.error"]} if self.settings.get("remote.error") else {})}

    # this computer (Bridge) and its projects (This PC)
    def m_system_info(self):
        from . import sysinfo
        snap = sysinfo.snapshot()
        snap["toolchain"] = sysinfo.toolchain()
        snap["cortexes"] = [{"id": p, "label": PRESETS[p]["label"], "url": self._cortex_url(p), "up": self._local_up(p)}
                            for p in PRESETS if PRESETS[p].get("local")]
        snap["alpha"] = {"home": self.home, "homeMb": _size_mb(self.home), "sessions": len(self.sessions),
                         "running": sum(1 for s in self.sessions.values() if s.status == "running"),
                         "memories": len(self.mind.project.records) + len(self.mind.episodes.episodes),
                         "lessons": len(self.mind.lessons.all()), "remote": self.remote.running()}
        return snap

    def m_projects_overview(self):
        by: dict[str, dict] = {}
        for s in self.sessions.values():
            p = by.setdefault(s.project, {"path": s.project, "name": os.path.basename(s.project) or s.project,
                                          "sessions": 0, "running": 0, "waiting": 0, "lastActive": 0.0, "worktrees": []})
            p["sessions"] += 1
            p["running"] += s.status == "running"
            p["waiting"] += s.status == "waiting"
            p["lastActive"] = max(p["lastActive"], s.updated)
            if os.path.normcase(s.workdir) != os.path.normcase(s.project):
                p["worktrees"].append({"sessionId": s.id, "path": s.workdir, "exists": os.path.isdir(s.workdir),
                                       "stale": bool(s.archived or s.landed), "title": s.title})
        out = []
        for p in sorted(by.values(), key=lambda p: -p["lastActive"]):
            if os.path.isdir(p["path"]):
                p["branch"] = self.git(p["path"], "rev-parse", "--abbrev-ref", "HEAD")
                p["dirty"] = len([l for l in self.git(p["path"], "status", "--porcelain").splitlines() if l.strip()])
                p["lastCommit"] = self.git(p["path"], "log", "-1", "--format=%s · %cr")
            else:
                p["missing"] = True
            out.append(p)
        return out

    def m_worktrees_prune(self):
        """Remove the worktrees of sessions that are archived or whose changes are on the ground."""
        removed = 0
        for s in self.sessions.values():
            if os.path.normcase(s.workdir) == os.path.normcase(s.project) or not (s.archived or s.landed):
                continue
            if os.path.isdir(s.workdir):
                self.git(s.project, "worktree", "remove", "--force", s.workdir)
            self.git(s.project, "worktree", "prune")
            s.workdir = s.project
            s.save()
            removed += 1
        return {"removed": removed}

    def m_plugins_list(self):
        have = {c.get("plugin") for c in self.connectors}
        return [{"id": p["id"], "name": p["name"], "description": p["description"], "installed": p["id"] in have,
                 "skills": [s["name"] for s in p["skills"]], "servers": [s["name"] for s in p["servers"]]}
                for p in PLUGINS]

    def m_plugins_install(self, id):
        p = PLUGINS_BY_ID.get(id)
        if p is None:
            raise RpcError(-32004, f"no plugin {id}")
        if any(c.get("plugin") == id for c in self.connectors):
            return {}
        for s in p["skills"]:
            v = self.m_skills_create(s["name"], s["description"], s["instructions"])
            next(c for c in self.connectors if c["id"] == v["id"])["plugin"] = id
        for srv in p["servers"]:
            c = self.add_connector(srv["name"], srv["command"], [os.path.expanduser(a) for a in srv["args"]])
            c["plugin"] = id
            threading.Thread(target=self._probe_connector, args=(c,), daemon=True).start()
        save_json(self._p("connectors.json"), self.connectors)
        self.emit({"type": "connectors.changed"})
        return {}

    def m_plugins_remove(self, id):
        for c in [c for c in self.connectors if c.get("plugin") == id]:
            if c["id"] in self._mcp:
                self._mcp.pop(c["id"]).stop()
            self.connectors.remove(c)
        save_json(self._p("connectors.json"), self.connectors)
        self.emit({"type": "connectors.changed"})
        return {}

    def emit(self, event: dict, session_id: str | None = None) -> None:
        self._emit(event, session_id)

    def _sessions_dir(self) -> str:
        return self._p("sessions")

    def save_session(self, s: Session) -> None:
        """Write the session's file whole (temp file, then rename), so a crash leaves
        either the old version or the new one, never half of one."""
        if s.id not in self.sessions:
            return                                   # deleted, or not registered yet
        d = self._sessions_dir()
        os.makedirs(d, exist_ok=True)
        with self._lock:
            data = json.dumps(s.to_dict())
            tmp = os.path.join(d, f".{s.id}.{threading.get_ident()}.tmp")
            with open(tmp, "w", encoding="utf-8", newline="\n") as f:
                f.write(data)
            os.replace(tmp, os.path.join(d, f"{s.id}.json"))

    def _load_sessions(self) -> None:
        d = self._sessions_dir()
        if not os.path.isdir(d):
            return
        for name in sorted(os.listdir(d)):
            if not name.endswith(".json") or name.startswith("."):
                continue
            try:
                with open(os.path.join(d, name), encoding="utf-8") as f:
                    s = Session.from_dict(self, json.load(f))
            except (OSError, ValueError, TypeError, KeyError):
                continue                             # a damaged file is skipped, never fatal
            self.sessions[s.id] = s
            s.save()

    def journal_path(self, sid: str) -> str:
        return os.path.join(self.home, "journals", f"{sid}.jsonl")

    def git(self, cwd: str, *args: str, check: bool = False) -> str:
        try:
            r = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, timeout=GIT_TIMEOUT_S)
        except (OSError, subprocess.TimeoutExpired) as e:
            if check:
                raise RpcError(-32000, f"git {' '.join(args)}: {e}")
            return ""
        if check and r.returncode != 0:
            raise RpcError(-32000, (r.stderr or r.stdout).strip() or f"git {args[0]} failed")
        return r.stdout.strip()

    def _session(self, sid: str) -> Session:
        s = self.sessions.get(sid)
        if s is None:
            raise RpcError(-32004, f"no session {sid}")
        return s

    # ---- cortex ---------------------------------------------------------------------------
    def _cortex_url(self, provider: str) -> str:
        return self.settings.get(f"url.{provider}") or PRESETS[provider]["url"] or ""

    def _local_up(self, provider: str) -> bool:
        """Whether a local model server answers (any reply but a server error counts: a 401 is a
        running server asking for a key). Remembered for CORTEX_PROBE_CACHE_S."""
        url = self._cortex_url(provider).rstrip("/")
        hit = self._probes.get(url)
        if hit and time.time() - hit[0] < CORTEX_PROBE_CACHE_S:
            return hit[1]
        import httpx
        ok = False
        for path in (("/models",) if url.endswith("/v1") else ("/health", "/v1/models")):
            try:
                if httpx.get(url + path, timeout=CORTEX_PROBE_S).status_code in (200, 401, 403):
                    ok = True
                    break
            except Exception:
                continue
        self._probes[url] = (time.time(), ok)
        return ok

    def cortex_ref(self, cid: str, up: dict | None = None) -> dict:
        provider, _, model = cid.partition(":")
        if provider in PRESETS:
            p = PRESETS[provider]
            local = bool(p.get("local"))
            alive = (up[provider] if up and provider in up else self._local_up(provider)) if local else keys.has_key(provider)
            return {"id": cid, "label": p["label"] + (f" · {model}" if model else ""),
                    "where": "local" if local else "remote",
                    "available": alive, "detail": self._cortex_url(provider) or "your endpoint"}
        if provider in REMOTE:
            on = self.settings.get("code.frontier") is not False
            ref = {"id": cid, "label": REMOTE[provider] + (f" · {model}" if model else ""), "where": "frontier",
                   "available": on and keys.has_key(provider)}
            if not on:
                ref["note"] = "Frontier cortex is off in Settings"
            elif not ref["available"]:
                ref["note"] = "add an API key in Settings"
            return ref
        return {"id": cid, "label": cid, "where": "remote", "available": False}

    def cortex(self, cid: str):
        provider, _, model = cid.partition(":")
        key = "" if PRESETS.get(provider, {}).get("local") else keys.get_key(provider)
        url = self.settings.get(f"url.{provider}") or None
        return make_cortex(provider, model or None, key, url)

    # ---- Route specialists: each specialty to the cortex with the best record in it ----------
    def record_specialist(self, agent: str, cortex_id: str, ok: bool) -> None:
        with self._lock:
            w, n = self.specialists.setdefault(agent, {}).get(cortex_id, [0, 0])
            self.specialists[agent][cortex_id] = [w + int(ok), n + 1]
            self.store("specialists.json", self.specialists)

    def route_specialist(self, agent: str, default_id: str):
        """(cortex id, cortex) for a specialty, or None to keep the session's own cortex."""
        ready = [cid for cid in self.specialists.get(agent, {}) if self._can_answer(cid)]
        best = best_cortex(self.specialists, agent, ready)
        if not best or best == default_id:
            return None
        try:
            return best, self.cortex(best)
        except Exception:
            return None

    def _can_answer(self, cid: str) -> bool:
        provider = cid.partition(":")[0]
        if PRESETS.get(provider, {}).get("local"):
            return self._local_up(provider)
        return bool(keys.get_key(provider))

    def internal(self):
        """The pinned internal model: the local server when it answers, otherwise none
        (organs fall back to their native mechanisms)."""
        if self._internal is None:
            c = OpenAICortex()
            self._internal = CortexInternal(c) if c.health() else NoInternal()
        return self._internal

    # ---- MCP ------------------------------------------------------------------------------
    def mcp_tools(self) -> list:
        out = []
        for c in self.connectors:
            if c.get("kind") != "mcp" or not c.get("enabled"):
                continue
            cl = self._mcp.get(c["id"])
            try:
                if cl is None:
                    cl = self._mcp[c["id"]] = MCPClient(MCPServerConfig(c["id"], c["name"], c["command"],
                                                                        c.get("args", []), c.get("env", {}))).start()
                out += cl.as_tools()
            except Exception as e:
                c["note"] = f"failed to start: {e}"
        return out

    # ---- the methods ------------------------------------------------------------------------
    def call(self, method: str, params: dict):
        fn = getattr(self, "m_" + method.replace(".", "_"), None)
        if fn is None:
            raise RpcError(-32601, f"unknown method {method}")
        try:
            return fn(**(params or {}))
        except TypeError as e:
            raise RpcError(-32602, f"bad params for {method}: {e}")

    # sessions
    def warm(self) -> None:
        """Load the embedding model now, off the boot path, so the first recall is quick; then wake
        Alpha's mind and its sleep clock."""
        from . import sysinfo                         # the Bridge's tool versions take seconds to read: read them now
        threading.Thread(target=sysinfo.toolchain, name="toolchain", daemon=True).start()
        getattr(self.mind.lessons.embedder, "warm", lambda: None)()
        self.engine.start()
        self.engine.ready.wait()
        self._clock = threading.Thread(target=self._sleep_clock, name="alpha-sleep", daemon=True)
        self._clock.start()
        self.runner.boot()

    # ---- Alpha's mind: one pathway (see engine.py), its sleep and its morning summary ----------
    def memory_person(self, s) -> str | None:
        """Whose memories a session sees: Per account keeps each driver apart; One shared sees all."""
        return None if self.settings.get("alpha.memoryScope") == "shared" else (getattr(s, "person", "") or "")

    def m_alpha_mind(self):
        return {**self.engine.state(), "sleepOn": self.settings.get("capabilities.sleep") is not False,
                "sleepAt": str(self.settings.get("alpha.sleepAt") or SLEEP_AT), "lastSleep": self.sleep_log.get("last")}

    def m_alpha_sleep(self):
        return self.sleep_now()

    def sleep_now(self) -> dict:
        rep = self.engine.sleep()
        if rep.get("slept"):
            self.sleep_log = {"last": rep, "date": time.strftime("%Y-%m-%d", time.localtime(rep["at"])), "reported": False}
            self.store("sleep.json", self.sleep_log)
            self.emit({"type": "alpha.mind", "sessionId": "", "feeling": self.engine.state().get("feeling"),
                       "surprise": 0.0, "rpe": 0.0, "outcome": "slept"})
        return rep

    def morning_summary(self) -> str:
        rep = self.sleep_log.get("last") or {}
        a, b = rep.get("after", {}), rep.get("before", {})
        lessons = [l for l in self.mind.lessons.all() if l.status not in ("rolled_back",)]
        return (f"Slept at {time.strftime('%H:%M', time.localtime(rep.get('at', time.time())))}: "
                f"{rep.get('pruned', 0)} faded links let go, {rep.get('merged', 0)} duplicate concepts merged. "
                f"Memory holds {a.get('observations', 0)} memories over {a.get('entities', 0)} concepts "
                f"({a.get('entities', 0) - b.get('entities', 0):+d}); {len(lessons)} lessons in force.")

    def sleep_tick(self, t: time.struct_time) -> None:
        """One look at the clock: sleep when it is time, then say the morning summary once."""
        busy = any(s.status == "running" for s in self.sessions.values())
        if (self.settings.get("capabilities.sleep") is not False and not busy
                and sleep_due(t, str(self.settings.get("alpha.sleepAt") or SLEEP_AT), self.sleep_log.get("date"))):
            self.sleep_now()
        if (self.sleep_log.get("last") and not self.sleep_log.get("reported") and t.tm_hour >= MORNING_HOUR
                and self.sleep_log.get("date") == time.strftime("%Y-%m-%d", t)):
            if self.settings.get("notify.morning") is not False:
                self.emit({"type": "notify", "kind": "morning", "sessionId": "", "title": "Good morning", "body": self.morning_summary()})
            self.sleep_log["reported"] = True
            self.store("sleep.json", self.sleep_log)

    def _sleep_clock(self) -> None:
        while not self._closing.wait(SLEEP_CHECK_S):
            try:
                self.sleep_tick(time.localtime())
            except Exception:
                pass

    def m_app_status(self):
        return {"ready": True, "stage": "ready"}

    def m_session_list(self):
        if self.settings.get("code.autoArchive"):
            day = time.time() - 86400
            for x in self.sessions.values():
                if x.landed and x.landed < day and not x.archived:
                    x.archived = True
                    x.save()
        return {"sessions": [s.summary() for s in sorted(self.sessions.values(), key=lambda s: -s.updated)],
                "proposals": self.proposals}

    def m_session_get(self, id):
        return self._session(id).full()

    def m_session_create(self, objective, project, cortexId, mode, constraints=None):
        if not os.path.isdir(project):
            raise RpcError(-32602, f"{project} is not a folder")
        if mode not in MODES:
            raise RpcError(-32602, f"unknown permission mode {mode!r}; one of {', '.join(MODES)}")
        if mode == "bypass" and self.settings.get("code.allowBypass") is False:
            raise RpcError(-32602, "bypass mode is off; allow it in Settings > Code > Local development")
        known = self.m_project_constraints(project)
        s = Session(self, objective, os.path.abspath(project), cortexId, mode, known + list(constraints or []))
        if self.settings.get("code.worktree"):
            self._worktree(s)
        for c in constraints or []:
            self.mind.project.add("constraint", c, "user", 0, os.path.basename(os.path.abspath(project)), "told")
        for c in s.constraints:
            s.add_record("constraint", c, "user", "reliable")
        self.sessions[s.id] = s
        s.save()
        if objective.strip():
            s._turn({"kind": "user", "id": new_id("t"), "text": objective})
            s.start()
        self.emit({"type": "session.summary", "summary": s.summary()})
        return {"id": s.id}

    def _worktree(self, s: Session) -> None:
        """A git worktree on its own branch for the session; a folder that is not a git repo
        (or has no commit yet) is worked in directly."""
        if not self.git(s.project, "rev-parse", "--verify", "HEAD"):
            return
        prefix = str(self.settings.get("code.branchPrefix") or "alpha-code").strip("/ ") or "alpha-code"
        path = self._p(os.path.join("worktrees", s.id))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        self.git(s.project, "worktree", "add", "-q", "-b", f"{prefix}/{s.id}", path, "HEAD", check=True)
        s.workdir = path
        s.gate.set_folders([Folder(path, "run")])

    def m_project_constraints(self, project):
        proj = os.path.basename(os.path.abspath(project))
        return [r.text for r in self.mind.project.constraints(proj)]

    def m_session_fork(self, id, fromTurnId):
        src = self._session(id)
        cut = next((i for i, t in enumerate(src.turns) if t["id"] == fromTurnId), len(src.turns) - 1)
        s = Session(self, src.objective_text, src.project, src.cortex_id, src.mode, src.constraints)
        s.title = src.title + " (fork)"
        s.turns = [dict(t) for t in src.turns[:cut + 1]]
        s.record = [dict(r) for r in src.record]
        self.sessions[s.id] = s
        s.save()
        self.emit({"type": "session.summary", "summary": s.summary()})
        return {"id": s.id}

    def m_session_update(self, id, title=None, pinned=None, archived=None):
        s = self._session(id)
        if title is not None:
            s.title = title
        if pinned is not None:
            s.pinned = bool(pinned)
        if archived is not None:
            s.archived = bool(archived)
        s._touch()
        return s.summary()

    def m_session_delete(self, id):
        s = self._session(id)
        s.stop()
        del self.sessions[id]
        try:
            os.remove(os.path.join(self._sessions_dir(), f"{id}.json"))
        except FileNotFoundError:
            pass
        return {}

    def m_session_send(self, id, text, attachments=None, person=None):
        s = self._session(id)
        if attachments:
            text += "\n\nAttached: " + ", ".join(attachments)
        s.send(text, person)
        return {}

    def m_session_pause(self, id):
        s = self._session(id)
        s.pause_ev.set()
        s.status, s.detail = "idle", "paused"
        s._touch()
        return {}

    def m_session_resume(self, id):
        s = self._session(id)
        s.pause_ev.clear()
        if s.thread is not None and s.thread.is_alive():
            s.status, s.detail = "running", ""
            s._touch()
        else:
            s.start()
        return {}

    def m_session_setMode(self, id, mode):
        s = self._session(id)
        s.gate.set_mode(mode, by_user=True)       # the app only calls this on the person's choice
        s.mode = s.gate.mode
        s._touch()
        return {}

    # proposals
    def m_proposal_accept(self, id):
        p = next((p for p in self.proposals if p["id"] == id), None)
        if p is None:
            raise RpcError(-32004, f"no proposal {id}")
        self.proposals.remove(p)
        save_json(self._p("proposals.json"), self.proposals)
        return {"sessionId": self.m_session_create(p["title"] + "\n" + p.get("why", ""), p["project"],
                                                    self.default_cortex(), self.default_mode())["id"]}

    def m_proposal_dismiss(self, id):
        self.proposals = [p for p in self.proposals if p["id"] != id]
        save_json(self._p("proposals.json"), self.proposals)
        return {}

    def propose(self, title: str, why: str, project: str) -> dict:
        p = {"id": new_id("prop"), "title": title, "why": why, "project": project}
        self.proposals.append(p)
        save_json(self._p("proposals.json"), self.proposals)
        return p

    # permissions and the record
    def m_permission_answer(self, sessionId, askId, choice):
        s = self._session(sessionId)
        s.answer(askId, choice)
        return {}

    def m_decision_pin(self, sessionId, entryId, pinned):
        s = self._session(sessionId)
        for e in s.record:
            if e["id"] == entryId:
                e["pinned"] = bool(pinned)
                self.emit({"type": "record", "sessionId": s.id, "entry": e}, s.id)
        return {}

    def m_decision_overrule(self, sessionId, entryId, constraint):
        s = self._session(sessionId)
        for e in s.record:
            if e["id"] == entryId:
                e["status"] = "outdated"
                self.emit({"type": "record", "sessionId": s.id, "entry": e}, s.id)
        self.mind.project.add("constraint", constraint, "user", s.step, os.path.basename(s.project), "told")
        s.constraints.append(constraint)
        if s.proc is not None:
            s.proc.agency.constraints.append(constraint)
            s.proc.inbox.append(f"The person overruled a decision. New constraint you must keep: {constraint}")
        return s.add_record("constraint", constraint, "user", "reliable")

    # cortex
    def m_cortex_list(self):
        from concurrent.futures import ThreadPoolExecutor
        local = [p for p, v in PRESETS.items() if v.get("local")]
        with ThreadPoolExecutor(len(local) or 1) as ex:          # probe the local servers at once, not in turn
            up = dict(zip(local, ex.map(self._local_up, local)))
        return [self.cortex_ref(i, up) for i in list(PRESETS) + list(REMOTE)]

    def default_cortex(self) -> str:
        return self.settings.get("code.defaultCortex") or self.settings.get("defaultCortex") or "llama-server"

    def default_mode(self) -> str:
        return self.settings.get("code.permissionMode") or self.settings.get("defaultMode") or "default"

    def m_cortex_switch(self, sessionId, cortexId, newSessionsToo=False):
        s = self._session(sessionId)
        s.cortex_id = cortexId
        if s.proc is not None:
            s.proc.cortex = self.cortex(cortexId)    # the instrument changes; Alpha's state does not
        if newSessionsToo:
            self.m_settings_set("code.defaultCortex", cortexId)
        s._touch()
        return {}

    # changes
    def _diff(self, cwd: str) -> list[dict]:
        text = self.git(cwd, "diff", "--no-color", "HEAD")
        untracked = self.git(cwd, "ls-files", "--others", "--exclude-standard").splitlines()
        files, cur, hunk = [], None, None
        for line in text.splitlines():
            if line.startswith("diff --git"):
                cur = {"path": line.split(" b/")[-1], "status": "M", "add": 0, "del": 0, "hunks": []}
                files.append(cur)
            elif cur is None:
                continue
            elif line.startswith("new file"):
                cur["status"] = "A"
            elif line.startswith("deleted file"):
                cur["status"] = "D"
            elif line.startswith("@@"):
                hunk = {"id": f"{cur['path']}#{len(cur['hunks'])}", "header": line, "lines": [], "state": "pending"}
                cur["hunks"].append(hunk)
            elif hunk is not None and line[:1] in (" ", "+", "-") and not line.startswith(("+++", "---")):
                hunk["lines"].append({"t": line[0], "s": line[1:]})
                cur["add"] += line[0] == "+"
                cur["del"] += line[0] == "-"
        for u in untracked:
            try:
                body = open(os.path.join(cwd, u), encoding="utf-8").read().splitlines()
            except (OSError, UnicodeDecodeError):
                body = []
            files.append({"path": u, "status": "A", "add": len(body), "del": 0, "hunks": [
                {"id": f"{u}#0", "header": f"@@ -0,0 +1,{len(body)} @@", "lines": [{"t": "+", "s": l} for l in body],
                 "state": "pending"}]})
        return files

    def m_terminal_history(self, sessionId):
        return list(self._session(sessionId).term)

    def m_changes_list(self, sessionId):
        s = self._session(sessionId)
        base = self.git(s.workdir, "rev-parse", "--short", "HEAD")
        return {"files": self._diff(s.workdir), "pr": getattr(s, "pr", None), "repo": s.workdir, "base": base}

    def m_changes_hunk(self, sessionId, path, hunkId, action):
        s = self._session(sessionId)
        if action == "accept":
            return {}
        f = next((f for f in self._diff(s.workdir) if f["path"] == path), None)
        h = next((h for h in (f or {}).get("hunks", []) if h["id"] == hunkId), None)
        if h is None:
            raise RpcError(-32004, f"no hunk {hunkId}")
        if f["status"] == "A" and path in self.git(s.workdir, "ls-files", "--others", "--exclude-standard").splitlines():
            os.remove(os.path.join(s.workdir, path))
        else:
            patch = (f"--- a/{path}\n+++ b/{path}\n{h['header']}\n" +
                     "".join(f"{l['t']}{l['s']}\n" for l in h["lines"]))
            r = subprocess.run(["git", "apply", "-R", "--unidiff-zero", "-"], cwd=s.workdir, input=patch,
                               capture_output=True, text=True, timeout=GIT_TIMEOUT_S)
            if r.returncode != 0:
                raise RpcError(-32000, r.stderr.strip() or "could not revert the hunk")
        self.emit({"type": "changes", "sessionId": s.id}, s.id)
        return {}

    def m_changes_commit(self, sessionId, message):
        s = self._session(sessionId)
        self.git(s.workdir, "add", "-A", check=True)
        self.git(s.workdir, "commit", "-m", message, check=True)
        return {"sha": self.git(s.workdir, "rev-parse", "--short", "HEAD")}

    def m_changes_push(self, sessionId):
        s = self._session(sessionId)
        self.git(s.workdir, "push", "-u", "origin", "HEAD", check=True)
        return {}

    def _gh(self, cwd: str, *args: str) -> str:
        try:
            r = subprocess.run(["gh", *args], cwd=cwd, capture_output=True, text=True, timeout=GIT_TIMEOUT_S)
        except (OSError, subprocess.TimeoutExpired) as e:
            raise RpcError(-32000, f"gh: {e}")
        if r.returncode != 0:
            raise RpcError(-32000, (r.stderr or r.stdout).strip())
        return r.stdout.strip()

    def m_changes_pr(self, sessionId, draft):
        s = self._session(sessionId)
        url = self._gh(s.workdir, "pr", "create", "--fill", *(["--draft"] if draft else []))
        s.pr = {"url": url.splitlines()[-1] if url else "", "ci": "pending", "draft": bool(draft)}
        return {"url": s.pr["url"]}

    def m_changes_land(self, sessionId):
        """Put the changes on the ground: from the session's worktree into your checkout
        (a commit on its branch, merged into the branch you have out). Without a worktree,
        the open PR is merged."""
        s = self._session(sessionId)
        if os.path.normcase(os.path.abspath(s.workdir)) == os.path.normcase(os.path.abspath(s.project)):
            self._gh(s.project, "pr", "merge", "--squash")
        else:
            self.git(s.workdir, "add", "-A", check=True)
            if self.git(s.workdir, "status", "--porcelain"):
                self.git(s.workdir, "commit", "-m", f"Alpha: {s.title}", check=True)
            branch = self.git(s.workdir, "rev-parse", "--abbrev-ref", "HEAD")
            self.git(s.project, "merge", "--no-ff", "--no-edit", branch, check=True)
        s.landed = time.time()
        s._touch()
        return {}

    # background tasks
    def _tasks(self, sid: str | None = None) -> list[dict]:
        out = []
        for s in self.sessions.values():
            if sid and s.id != sid or s.proc is None:
                continue
            for name, p in s.proc.ctx.background.items():
                alive = getattr(p, "poll", lambda: 0)() is None
                out.append({"id": f"{s.id}:{name}", "sessionId": s.id, "title": name, "kind": "server",
                            "status": "running" if alive else "done", "keepAwake": False, "tail": [], "detail": ""})
            pool = getattr(s.proc, "_pool", None)
            for r in (pool.runs.values() if pool else []):
                out.append({"id": f"{s.id}:{r.id}", "sessionId": s.id, "title": r.objective[:60], "kind": "subagent",
                            "status": {"running": "running", "done": "done", "stopped": "stopped"}.get(r.state, "failed"),
                            "keepAwake": False, "tail": [r.result[-200:]] if r.result else [], "detail": r.profile.role})
        return out

    def m_tasks_list(self, sessionId=None):
        return self._tasks(sessionId)

    def m_tasks_stop(self, id):
        sid, _, name = id.partition(":")
        s = self._session(sid)
        if s.proc is not None:
            p = s.proc.ctx.background.get(name)
            if p is not None:
                p.terminate()
            pool = getattr(s.proc, "_pool", None)
            if pool:
                pool.stop(name)
        return {}

    def m_tasks_keepAwake(self, id, on):
        return {}

    # the side thread
    def m_sidechat_history(self, sessionId):
        return self._session(sessionId).side

    def m_sidechat_send(self, sessionId, text):
        self._session(sessionId).side_send(text)
        return {}

    def m_sidechat_toSession(self, sessionId, text):
        self._session(sessionId).send(text)
        return {}

    # agents
    def m_agents_graph(self, sessionId):
        s = self._session(sessionId)
        agents = [{"id": "alpha", "role": "Alpha", "cortex": s.cortex_id, "objective": s.objective_text[:120],
                   "step": s.step, "maxSteps": 0, "track": [0, 0],
                   "state": {"running": "running", "waiting": "waiting", "done": "done", "failed": "failed"}.get(s.status, "resting"),
                   "tools": [], "jobs": 0}]
        pool = getattr(s.proc, "_pool", None) if s.proc else None
        for r in (pool.runs.values() if pool else []):
            agents.append({"id": r.id, "role": r.profile.role, "cortex": s.cortex_id, "objective": r.objective[:120],
                           "step": r.step, "maxSteps": r.profile.max_steps, "track": [0, 0],
                           "state": {"running": "running", "done": "done", "stopped": "resting"}.get(r.state, "failed"),
                           "spawnedBy": "alpha", "tools": r.profile.tools})
        for a in PRESET_AGENTS + empty_agents():
            agents.append({"id": a.id, "role": a.role, "cortex": a.cortex or s.cortex_id, "objective": a.description,
                           "step": 0, "maxSteps": a.max_steps, "track": [0, 0], "state": "resting", "tools": a.tools})
        entries = [{**e, "writtenBy": e["by"], "readBy": ["alpha"]} for e in s.record]
        return {"agents": agents, "entries": entries}

    def m_agents_stop(self, sessionId, agentId):
        s = self._session(sessionId)
        if agentId == "alpha":
            s.stop()
        elif s.proc is not None and getattr(s.proc, "_pool", None):
            s.proc._pool.stop(agentId)
        return {}

    def m_agents_wake(self, sessionId, agentId):
        s = self._session(sessionId)
        if agentId == "alpha":
            s.start()
        return {}

    # tools
    def m_tools_list(self):
        sm = self.mind.self_model
        out = []
        for t in CATALOG:
            e = sm.instruments.get("tool:" + t.name) if sm else None
            out.append({"id": t.name, "name": t.name, "kind": "builtin", "group": t.group, "core": t.core,
                        "perms": t.perm, "uses": e.trials if e else 0,
                        "asPredicted": round(e.demonstrated, 3) if e and e.demonstrated is not None else None,
                        "stage": self.tool_reviews.get(t.name, "in-use"), "history": [], "helped": [],
                        "note": t.description})
        from ..instruments.computer import COMPUTER_TOOLS
        extra = [(t, self.settings.get("capabilities.computerUse") is True) for t in COMPUTER_TOOLS]
        extra.append((self.forge.tool(), self.settings.get("capabilities.forge") is not False))
        for t, on in extra:
            e = sm.instruments.get("tool:" + t.name) if sm else None
            out.append({"id": t.name, "name": t.name, "kind": "builtin", "group": t.group, "core": False, "perms": t.perm,
                        "uses": e.trials if e else 0, "asPredicted": None, "stage": "in-use" if on else "retired",
                        "history": [], "helped": [], "note": t.description + ("" if on else " (off in Settings > Capabilities)")})
        for c in self.connectors:
            if c.get("kind") != "mcp":
                continue
            for name in c.get("tools", []):
                tid = f"mcp__{c['id']}__{name}"
                e = sm.instruments.get("tool:" + tid) if sm else None
                out.append({"id": tid, "name": name, "kind": "plugin", "group": c["name"], "perms": c.get("perm", "run"),
                            "uses": e.trials if e else 0, "asPredicted": None, "stage": "in-use" if c.get("enabled") else "retired",
                            "history": [], "helped": [], "note": f"From the MCP server {c['name']}"})
        for lesson in self.mind.lessons.all():
            if lesson.kind == "forged tool":
                out.append({"id": lesson.id, "name": lesson.content.get("name", lesson.id), "kind": "forged",
                            "version": str(lesson.version), "perms": "run", "uses": len(lesson.evidence["supporting"]),
                            "asPredicted": None, "group": "forged", "note": lesson.content.get("description", ""),
                            "stage": self.tool_reviews.get(lesson.id) or ("proposed" if lesson.status == "provisional" else "registered"),
                            "history": [{"version": str(v.version), "date": v.provenance.get("time", ""), "note": v.status}
                                        for v in self.mind.lessons.history(lesson.id)], "helped": []})
        return out

    def m_tools_review(self, toolId, verdict):
        self.tool_reviews[toolId] = "registered" if verdict == "approve" else "retired"
        save_json(self._p("tool_reviews.json"), self.tool_reviews)
        try:
            l = self.mind.lessons.get(toolId)
            if verdict == "reject":
                self.mind.lessons.rollback(l.id)
        except KeyError:
            pass
        return {}

    # memory
    _KIND = {"decision": "decision", "procedure": "procedure"}

    def _nodes(self, project: str | None = None) -> tuple[list[dict], list[dict]]:
        nodes, edges, projects = [], [], set()
        for r in self.mind.project.records:
            if project and r.project != project:
                continue
            projects.add(r.project)
            nodes.append({"id": r.id, "label": r.text, "kind": self._KIND.get(r.kind, "fact"), "source": r.source,
                          "strength": {"reliable": 1.0, "confirmed": 0.9, "unverified": 0.5}.get(r.status, 0.2),
                          "stale": r.status == "outdated", "project": r.project, "born": r.born,
                          "contradicted": r.status == "contradicted", "history": r.history})
            if r.project:
                edges.append({"a": r.id, "b": "project:" + r.project})
        for e in self.mind.episodes.episodes[-200:]:
            if project and e.project != project:
                continue
            projects.add(e.project)
            nodes.append({"id": e.id, "label": e.objective[:120], "kind": "episode", "source": "lived",
                          "strength": 0.6, "stale": False, "project": e.project, "born": e.time})
            if e.project:
                edges.append({"a": e.id, "b": "project:" + e.project})
        for l in self.mind.lessons.all():
            if l.status in ("rolled_back", "task-local"):
                continue
            nodes.append({"id": l.id, "label": l.content.get("rule", ""), "kind": "procedure", "source": "lived",
                          "strength": l.confidence, "stale": l.status == "demoted", "born": l.provenance.get("time", ""),
                          "history": [{"when": v.provenance.get("time", ""), "text": f"v{v.version} {v.status}"}
                                      for v in self.mind.lessons.history(l.id)]})
            ep = l.provenance.get("episode")
            if ep:
                edges.append({"a": l.id, "b": ep})
        # Alpha's graph memory: the concepts its jobs and conversations wired together.
        if project is None:
            gn, ge = self.engine.graph()
            names = {n["label"].lower(): n["id"] for n in gn}
            nodes += gn
            edges += ge
            for p in projects:
                if p and p.lower() in names:
                    edges.append({"a": names[p.lower()], "b": "project:" + p})
        for p in sorted(x for x in projects if x):
            nodes.append({"id": "project:" + p, "label": p, "kind": "project", "source": "lived", "strength": 1.0,
                          "stale": False, "project": p, "born": ""})
        return nodes, edges

    def m_memory_graph(self, scope, sessionId=None, at=None):
        project = os.path.basename(self._session(sessionId).project) if scope == "session" and sessionId else None
        nodes, edges = self._nodes(project)
        return {"nodes": nodes, "edges": edges, "asOf": at or now()}

    def m_memory_why(self, nodeId):
        if nodeId.startswith("g:"):                      # a concept of Alpha's graph memory: the memories that name it
            return self.engine.why(int(nodeId[2:]))
        try:
            r = self.mind.project.get(nodeId)
            return [{"text": r.text, "source": r.source, "where": r.project or "project", "when": r.born}] + \
                   [{"text": h["text"], "source": r.source, "where": r.project, "when": h["when"]} for h in r.history]
        except KeyError:
            pass
        try:
            l = self.mind.lessons.get(nodeId)
            return [{"text": f"after: {l.content.get('mistake', '')}", "source": "lived",
                     "where": l.provenance.get("episode", ""), "when": l.provenance.get("time", "")}]
        except KeyError:
            raise RpcError(-32004, f"no memory {nodeId}")

    def _node(self, nid: str) -> dict:
        return next(n for n in self._nodes()[0] if n["id"] == nid)

    def m_memory_correct(self, nodeId, text):
        try:
            self.mind.project.correct(nodeId, text)
        except KeyError:
            raise RpcError(-32004, f"no memory {nodeId}")
        return self._node(nodeId)

    def m_memory_forget(self, nodeId):
        try:
            self.mind.lessons.rollback(nodeId)
        except KeyError:
            self.mind.project.forget(nodeId)
        return {}

    def m_memory_merge(self, a, b):
        ra, rb = self.mind.project.get(a), self.mind.project.get(b)
        merged = self.mind.project.correct(a, ra.text if len(ra.text) >= len(rb.text) else rb.text)
        self.mind.project.forget(b)
        return self._node(merged.id)

    def m_memory_export(self):
        lines = ["# What Alpha knows", ""]
        for r in self.mind.project.live():
            lines.append(f"- [{r.kind}] {r.text} ({r.status}, {r.project or 'any project'})")
        lines += ["", "## Lessons", ""]
        for l in self.mind.lessons.all():
            if l.status not in ("rolled_back",):
                lines.append(f"- When {l.content.get('situation', '')}: {l.content.get('rule', '')} ({l.status})")
        return {"markdown": "\n".join(lines) + "\n"}

    def m_memory_import(self, text, **_):
        added = 0
        for line in text.splitlines():
            m = re.match(r"\s*[-*]\s+(?:\[(\w+)\]\s+)?(.+)", line)
            if m and len(m.group(2)) > 3:
                kind = m.group(1) if m.group(1) in ("constraint", "decision", "fact", "procedure") else "fact"
                self.mind.project.add(kind, m.group(2).strip(), "read", 0, "", "read", "unverified")
                added += 1
        return {"added": added}

    # ---- the model runner (runner.py): Alpha's own llama-server ----------------------------------
    def _runner_up(self, port: int) -> None:
        """A model the runner started answers: it is the llama-server cortex now."""
        url = f"http://127.0.0.1:{port}"
        with self._lock:
            if url.rstrip("/") != (PRESETS["llama-server"]["url"] or "").rstrip("/"):
                self.settings["url.llama-server"] = url
            else:
                self.settings.pop("url.llama-server", None)
            self.store("settings.json", self.settings)
            self._probes.clear()
            self._internal = None
        self.emit({"type": "settings.changed", "key": "url.llama-server", "value": self.settings.get("url.llama-server") or ""})

    def _run(self, fn, *a, **k):
        try:
            return fn(*a, **k)
        except ValueError as e:
            raise RpcError(-32000, str(e))
        except OSError as e:
            raise RpcError(-32000, f"{type(e).__name__}: {e}")
        except Exception as e:
            if type(e).__module__.startswith("httpx"):
                raise RpcError(-32000, f"Hugging Face could not be reached: {e}")
            raise

    def m_models_list(self):
        from . import sysinfo
        r = self.runner
        return {"engine": r.engine(), "folders": r.folders(), "models": r.models(), "status": r.status(),
                "downloads": list(r.downloads.values()), "gpus": sysinfo.gpus(), "memory": sysinfo.memory()}

    def m_models_status(self):
        return self.runner.status()

    def m_models_settings(self, path, patch=None, reset=False):
        if reset:
            return self.runner.reset_settings(path)
        return self._run(self.runner.save_settings, path, patch) if patch else self.runner.settings(path)

    def m_models_estimate(self, path, settings=None):
        return self._run(lambda: self.runner.estimate(path, run_settings(settings or {})))

    def m_models_start(self, path, settings=None):
        return self._run(self.runner.start, path, settings)

    def m_models_stop(self):
        return self.runner.stop()

    def m_models_logs(self, since=0):
        return self.runner.logs(int(since))

    def m_models_folder(self, path, add=True):
        return self._run(self.runner.folder, path, bool(add))

    def m_models_autostart(self, on=None):
        return self.runner.autostart(on)

    def m_models_search(self, query):
        return self._run(self.runner.search, query)

    def m_models_files(self, repo):
        return self._run(self.runner.files, repo)

    def m_models_download(self, repo, file):
        return self._run(self.runner.download, repo, file)

    def m_models_cancel(self, id):
        return self._run(self.runner.cancel, id)

    def m_models_delete(self, path):
        self._run(self.runner.delete, path)
        return {}

    # downloads
    def m_downloads_list(self):
        return self.downloads

    def m_downloads_answer(self, id, allow):
        for d in self.downloads:
            if d["id"] == id:
                d["state"] = "running" if allow else "cancelled"
                self.emit({"type": "download", "download": d})
        return {}

    # settings, identity, connectors
    def m_settings_get(self):
        out = dict(self.settings)
        for p in list(PRESETS) + list(REMOTE):
            if not PRESETS.get(p, {}).get("local"):
                out[f"hasKey.{p}"] = keys.has_key(p)
        return out

    def m_settings_set(self, key, value):
        if key.startswith("apiKey."):
            provider = key.split(".", 1)[1]
            if value:
                keys.set_key(provider, str(value))
            else:
                keys.delete_key(provider)
            self.emit({"type": "settings.changed", "key": f"hasKey.{provider}", "value": bool(value)})
            return self.m_settings_get()
        self.settings[key] = value
        if key == "code.remoteControl":
            self._remote(bool(value))
        save_json(self._p("settings.json"), {k: v for k, v in self.settings.items() if not k.startswith("hasKey.")})
        self.emit({"type": "settings.changed", "key": key, "value": value})
        return self.m_settings_get()

    def m_identity_get(self):
        return {"name": "Alpha", "persona": "A synthetic mind that works with you on your software. "
                "Connected models are its instruments; its memory, lessons and principles are its own.",
                "values": list(PRINCIPLES)}

    def m_connectors_list(self):
        builtin = [{"id": "builtin", "name": "Alpha's tools", "kind": "plugin", "enabled": True,
                    "tools": [t.name for t in CATALOG], "perms": "read, edit, run, network"}]
        return builtin + [self._connector_view(c) for c in self.connectors]

    @staticmethod
    def _connector_view(c: dict) -> dict:
        return {"id": c["id"], "name": c["name"], "kind": c.get("kind", "mcp"), "enabled": c.get("enabled", True),
                "tools": c.get("tools", []), "perms": c.get("perm", "run"),
                **({"note": c["note"]} if c.get("note") else {})}

    def m_connectors_toggle(self, id, enabled):
        for c in self.connectors:
            if c["id"] == id:
                c["enabled"] = bool(enabled)
                if not enabled and id in self._mcp:
                    self._mcp.pop(id).stop()
        save_json(self._p("connectors.json"), self.connectors)
        return {}

    def add_connector(self, name: str, command: str, args: list[str] | None = None, env: dict | None = None) -> dict:
        c = {"id": new_id("mcp"), "name": name, "kind": "mcp", "command": command, "args": args or [],
             "env": env or {}, "enabled": True, "perm": "run", "note": "starting…"}
        self.connectors.append(c)
        save_json(self._p("connectors.json"), self.connectors)
        return c

    def _probe_connector(self, c: dict) -> None:
        """Start a newly added MCP server once, so the list shows its tools (or why it failed)."""
        try:
            cl = self._mcp.get(c["id"]) or MCPClient(MCPServerConfig(c["id"], c["name"], c["command"],
                                                                     c.get("args", []), c.get("env", {}))).start()
            self._mcp[c["id"]] = cl
            c["tools"] = [t["name"] for t in cl.tools]
            c.pop("note", None)
        except Exception as e:
            c["note"] = f"failed to start: {e}"
        save_json(self._p("connectors.json"), self.connectors)
        self.emit({"type": "connectors.changed"})

    def m_connectors_add(self, name, command, args=None, env=None):
        name, command = (name or "").strip(), (command or "").strip()
        if not name or not command:
            raise RpcError(-32602, "an MCP server needs a name and a command")
        c = self.add_connector(name, command, [str(a) for a in (args or [])], {str(k): str(v) for k, v in (env or {}).items()})
        threading.Thread(target=self._probe_connector, args=(c,), daemon=True).start()
        return self._connector_view(c)

    def m_connectors_remove(self, id):
        c = next((x for x in self.connectors if x["id"] == id), None)
        if c is None:
            raise RpcError(-32004, f"no connector {id}")
        if id in self._mcp:
            self._mcp.pop(id).stop()
        self.connectors.remove(c)
        save_json(self._p("connectors.json"), self.connectors)
        self.emit({"type": "connectors.changed"})
        return {}

    def m_skills_create(self, name, description, instructions):
        name, instructions = (name or "").strip(), (instructions or "").strip()
        if not name or not instructions:
            raise RpcError(-32602, "a skill needs a name and instructions")
        c = {"id": new_id("skill"), "name": name, "kind": "skill", "enabled": True, "tools": [],
             "perm": (description or "").strip() or instructions.splitlines()[0][:80],
             "instructions": instructions, "note": "yours"}
        self.connectors.append(c)
        save_json(self._p("connectors.json"), self.connectors)
        self.emit({"type": "connectors.changed"})
        return self._connector_view(c)

    def skill_guidance(self) -> str:
        """The enabled skills, as the cortex reads them at the start of a session."""
        on = [c for c in self.connectors if c.get("kind") == "skill" and c.get("enabled") and c.get("instructions")]
        return "" if not on else "Skills the person gave you (follow them when they apply):\n" + "\n".join(
            f"- {c['name']} ({c.get('perm', '')}): {c['instructions']}" for c in on)

    def m_events_subscribe(self, sessionId=None):
        return {}            # handled by the connection (server/app.py)

    def shutdown(self) -> None:
        self._closing.set()
        self.runner.close()
        self.engine.close()
        for s in self.sessions.values():
            s.stop()
        for c in self._mcp.values():
            c.stop()
        self.remote.stop()

"""The backend behind the desktop contract: every method in desktop/src/contract/methods.ts.

State (sessions, settings, connectors, Alpha's mind) lives under the Herzian Code state
directory, never in the repo's live state/. API keys go to the OS keyring, never to a
settings file."""
from __future__ import annotations

import json
import logging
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
from ..instruments.agents import (AGENT_MAX_STEPS, PRESET_AGENTS, READ, SUBAGENTS_MAX, AgentProfile, Record, SubagentPool,
                                  empty_agents, tools_from)
from ..instruments.cortex import PRESETS, CortexError, OpenAICortex, make_cortex
from ..instruments.mcp import MCPClient, MCPServerConfig
from ..instruments.permissions import MODES, Folder
from ..instruments.tools import BY_NAME, CATALOG
from ..organs.self import PRINCIPLES
from ..organs.store import load_json, save_json
from .engine import Engine
from .forge import Forge
from .policy import best_cortex, session_options
from . import providers as PROV
from .plugins import PluginStore, marketplace, skill_index, MARKETPLACES
from .remote import Remote
from .devserver import DevServer
from .runner import Runner, clean as run_settings
from .session import Session
from .tasks import TaskRegistry
from ..core.router import Router
from ..instruments.profiles import ModelProfiles

CLONE_TIMEOUT_S = setting("HERZIAN_CLONE_TIMEOUT_S", 600.0, "Seconds a git clone from This PC may take.")
GIT_TIMEOUT_S = setting("HERZIAN_GIT_TIMEOUT_S", 60.0, "Seconds a git or gh command from the app may take.")
CORTEX_PROBE_S = setting("HERZIAN_CORTEX_PROBE_S", 1.0, "Seconds to wait for a local model server to answer a health check.")
SLEEP_AT = setting("HERZIAN_SLEEP_AT", "2:00", "When Alpha sleeps if Settings name no time (local, H:MM).")
SLEEP_WINDOW_MIN = setting("HERZIAN_SLEEP_WINDOW_MIN", 120, "Minutes after the sleep time a missed sleep still runs.")
SLEEP_CHECK_S = setting("HERZIAN_SLEEP_CHECK_S", 60.0, "Seconds between looks at the sleep clock.")
MORNING_HOUR = setting("HERZIAN_MORNING_HOUR", 7, "Local hour from which the morning summary is said.")
SHUTDOWN_GRACE_S = setting("HERZIAN_SHUTDOWN_GRACE_S", 10.0, "Seconds running sessions get to stop cleanly and save before Herzian Code exits.")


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


CORTEX_PROBE_CACHE_S = setting("HERZIAN_CORTEX_PROBE_CACHE_S", 10.0, "Seconds a local model server's health is remembered.")

REMOTE = {"anthropic": "Anthropic (Claude)", "google": "Google (Gemini)"}
from ..voice import VOICE_DEFAULT, VOICE_SPEED  # noqa: E402

DEFAULT_SETTINGS = {"defaultCortex": "llama-server", "defaultMode": "auto", "subagentsMax": SUBAGENTS_MAX,
                    "learning": True, "quarantineLessons": False, "notifications": True,
                    "code.fullAccessHome": True, "code.anywhere": True,
                    "voice.default": str(VOICE_DEFAULT), "voice.speed": str(float(VOICE_SPEED)), "voice.autoRead": False,
                    "voice.language": "", "updates.auto": False}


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
    d = os.environ.get("HERZIAN_HOME") or os.path.join(state_dir(), "alpha_code")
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
        self._self_lock = threading.Lock()                  # refresh_self: one know_self at a time
        self._self_running = self._self_again = False
        self.tasks = TaskRegistry(self._p("tasks.json"), lambda: self.emit({"type": "tasks.changed"}))
        self.profiles = ModelProfiles(self._p("model_profiles.json"))
        from ..instruments import templates as _templates
        _templates.use_book(self._p("template_book.json"))     # chat-template plans that worked, per model
        from ..core.checkpoint import Checkpoints
        self.checkpoints = Checkpoints(self._p("checkpoints"))     # long sessions: each job's saved place
        from ..core.verify import Calibration
        self.verify_calibration = Calibration(self._p("verify_calibration.json"))   # what audits taught
        from ..instruments.autoperm import Learned
        self.auto_learned = Learned(self._p("auto_permissions.json"))              # what the person's answers taught auto mode
        self.router = Router(cache_dir=self._p("router"))       # Needle 3 (bundled) loads in warm(); rules until then
        from ..models import build_models
        self.models = build_models(self.home, internal=self.internal,
                                   needle=lambda: self.router._vote.embedder if self.router._vote is not None else None,
                                   graph_embedder=self.mind.lessons.embedder)
        from ..models.specialist_deps import SpecialistScheduler
        # A capability a job needs (an image described, a summary) waits for its model, even one loading on the CPU.
        self.specialist_jobs = SpecialistScheduler(self.models, emit=lambda ev: self.emit(ev), loading=self._specialist_loading)
        self._load_sessions()
        self.engine = Engine(self.home, self.mind.lessons.embedder)
        self.forge = Forge(self)
        from ..environments import configure as _configure_envs
        from ..instruments.registry import default_registry
        _configure_envs(self.home)
        self.instruments = default_registry()          # every tool by where it comes from (spec P2)
        self.instruments.register("mcp", "mcp", self.mcp_tools, description="tools of connected MCP servers")
        self.instruments.register("forge", "forge", lambda: self.forge.approved(), description="tools Herzian made and you approved")
        self.plugins = PluginStore(self.home)
        self.custom_agents: list[dict] = load_json(self._p("agents.json"), [])
        self.agent_record = Record(self._p("agent_record.json"))      # how each agent did on each kind of job
        self._agent_emit: dict[str, float] = {}
        self.specialists: dict = load_json(self._p("specialists.json"), {})
        self.sleep_log: dict = load_json(self._p("sleep.json"), {})
        self._closing = threading.Event()
        self.remote = Remote(self)
        self.runner = Runner(self.home, self._runner_emit, on_running=self._runner_up, token=self._hf_token)
        from ..voice import Voice
        self.voice = Voice(lambda e: self.emit(e), lambda: self.settings)   # OpenVox: replies read aloud, speech heard
        self.dev = DevServer(self, self.home)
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

    def m_projects_clone(self, url, into=""):
        """Clone a git repository (GitHub URL, owner/name, or any git URL or local repo) into a folder; returns its path.
        `into` is the parent folder (default: the person's Documents)."""
        url = str(url or "").strip()
        if re.fullmatch(r"[\w.-]+/[\w.-]+", url):                       # owner/name -> GitHub
            url = f"https://github.com/{url}.git"
        ok = re.match(r"^(https?://|git@|ssh://|file://)[^\s;&|`$<>]+$", url) or (os.path.isdir(url) and os.path.isdir(os.path.join(url, ".git")))
        if not ok:
            raise RpcError(-32602, "That is not a git URL (try https://github.com/owner/name or owner/name).")
        parent = str(into or "").strip() or os.path.join(os.path.expanduser("~"), "Documents")
        name = re.sub(r"\.git$", "", url.rstrip("/\\").replace("\\", "/").split("/")[-1].split(":")[-1]) or "repo"
        dest = os.path.join(parent, name)
        if os.path.exists(dest) and os.listdir(dest):
            raise RpcError(-32000, f"{dest} already exists; pick another folder.")
        os.makedirs(parent, exist_ok=True)
        try:
            r = subprocess.run(["git", "clone", "--", url, dest], capture_output=True, text=True, timeout=float(CLONE_TIMEOUT_S),
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except FileNotFoundError:
            raise RpcError(-32000, "git is not installed on this PC (get it from git-scm.com).")
        except subprocess.TimeoutExpired:
            raise RpcError(-32000, "The clone took too long and was stopped.")
        if r.returncode != 0:
            raise RpcError(-32000, (r.stderr or r.stdout or "git clone failed").strip().splitlines()[-1])
        return {"path": dest, "name": name}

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

    # ---- plugins (Claude Code format: skills, agents, commands, MCP servers) -------------------------
    def m_plugins_list(self):
        return self.plugins.listing()

    def m_plugins_marketplaces(self):
        return [m.strip() for m in str(MARKETPLACES).split(",") if m.strip()]

    def m_plugins_browse(self, repo):
        try:
            return marketplace(str(repo))
        except Exception as e:
            raise RpcError(-32000, f"could not read the marketplace {repo}: {e}")

    def _plugin_servers(self, pid: str) -> None:
        """Add a plugin's MCP servers as connectors (tagged with the plugin) and start them once."""
        for p, _ in self.plugins.installed():
            if p.id != pid:
                continue
            for srv in p.servers:
                if any(c.get("plugin") == pid and c["name"] == srv["name"] for c in self.connectors):
                    continue
                c = self.add_connector(srv["name"], srv["command"], srv["args"], srv["env"], srv.get("url", ""),
                                       srv.get("headers"))
                c["plugin"] = pid
                threading.Thread(target=self._probe_connector, args=(c,), daemon=True).start()

    def m_plugins_install(self, id=None, source=None):
        try:
            p = self.plugins.install(str(source or id or ""))
        except Exception as e:
            raise RpcError(-32000, f"could not install: {e}")
        self._plugin_servers(p.id)
        save_json(self._p("connectors.json"), self.connectors)
        self.emit({"type": "connectors.changed"})
        self.refresh_self()
        return p.view()

    def m_plugins_toggle(self, id, enabled):
        self.plugins.toggle(id, enabled)
        for c in self.connectors:
            if c.get("plugin") == id:
                c["enabled"] = bool(enabled)
                if not enabled and c["id"] in self._mcp:
                    self._mcp.pop(c["id"]).stop()
        save_json(self._p("connectors.json"), self.connectors)
        self.emit({"type": "connectors.changed"})
        self.refresh_self()
        return {}

    def m_plugins_remove(self, id):
        self.plugins.remove(id)
        for c in [c for c in self.connectors if c.get("plugin") == id]:
            if c["id"] in self._mcp:
                self._mcp.pop(c["id"]).stop()
            self.connectors.remove(c)
        save_json(self._p("connectors.json"), self.connectors)
        self.emit({"type": "connectors.changed"})
        self.refresh_self()
        return {}

    def m_skills_list(self):
        rows = [{"name": s.name, "description": s.description, "plugin": s.plugin, "kind": s.kind}
                for k, s in self.plugins.skills().items() if ":" not in k]
        rows += [{"name": c["name"], "description": c.get("perm", ""), "plugin": "", "kind": "skill"}
                 for c in self.connectors if c.get("kind") == "skill" and c.get("enabled")]
        return rows

    def m_skills_read(self, name):
        s = self.plugins.skills().get(name)
        if s is not None:
            return {"name": s.name, "text": s.body()}
        c = next((c for c in self.connectors if c.get("kind") == "skill" and c["name"] == name), None)
        if c is None:
            raise RpcError(-32004, f"no skill {name}")
        return {"name": name, "text": c.get("instructions", "")}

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

    # ---- where Alpha may work ------------------------------------------------------------
    @staticmethod
    def user_folder() -> str:
        return os.environ.get("USERPROFILE") or os.path.expanduser("~")

    @staticmethod
    def drives() -> list[str]:
        if os.name != "nt":
            return ["/"]
        import string
        return [f"{d}:\\" for d in string.ascii_uppercase if os.path.exists(f"{d}:\\")]

    def grant(self, gate, project: str, workdir: str | None = None) -> None:
        """The session's folders: its project (and worktree); the person's user folder, whole, without asking
        (Settings > Code > Full access in my user folder); and every drive, asked first (Work anywhere)."""
        folders = [Folder(project, "run")] + ([Folder(workdir, "run")] if workdir and workdir != project else [])
        free = [project] + ([workdir] if workdir else [])
        if self.settings.get("code.fullAccessHome", True):
            folders.append(Folder(self.user_folder(), "run"))
            free.append(self.user_folder())
        if self.settings.get("code.anywhere", True):
            folders += [Folder(d, "run") for d in self.drives()]
        gate.set_folders(folders)
        gate.set_free(free if self.settings.get("code.fullAccessHome", True) else [])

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
        inf = PROV.info(provider)
        model = model or ("" if provider == "llama-server" else str(self.settings.get(f"model.{provider}") or inf.get("default") or ""))
        base = {"provider": provider, "model": model, "setup": inf.get("setup", []), "keyUrl": inf.get("keyUrl", ""),
                "keyHint": inf.get("keyHint", ""), "suggest": inf.get("suggest", []), "action": inf.get("action", "")}
        full = f"{provider}:{model}" if model else provider
        if provider in PRESETS:
            p = PRESETS[provider]
            local = bool(p.get("local"))
            has = False if local else self._has_key(provider)
            alive = (up[provider] if up and provider in up else self._local_up(provider)) if local else has
            where = "local" if local else inf.get("where", "remote")
            ref = {**base, "id": full, "label": inf.get("label") or p["label"], "where": where, "available": alive,
                   "hasKey": has, "detail": (model or "") if not local else (self._cortex_url(provider) or "your endpoint"),
                   "url": self._cortex_url(provider), "needsKey": not local}
            if local and provider == "llama-server" and alive:
                running = os.path.basename(str(self.runner.status().get("model") or ""))
                if running:
                    ref["detail"] = running
            if not alive:
                ref["note"] = "not running" if local else "needs an API key"
            if where == "frontier" and self.settings.get("code.frontier") is False:
                ref["available"], ref["note"] = False, "Frontier cortex is off in Settings"
            return ref
        if provider in REMOTE:
            on = self.settings.get("code.frontier") is not False
            has = self._has_key(provider)
            ref = {**base, "id": full, "label": REMOTE[provider], "where": "frontier", "available": on and has,
                   "hasKey": has, "detail": model, "needsKey": True}
            if not on:
                ref["note"] = "Frontier cortex is off in Settings"
            elif not has:
                ref["note"] = "needs an API key"
            return ref
        return {"id": cid, "label": cid, "where": "remote", "available": False}

    @staticmethod
    def _has_key(provider: str) -> bool:
        try:
            return keys.has_key(provider)
        except Exception:
            return False

    def m_cortex_models(self, provider):
        """The models a provider has, asked of it with the person's key."""
        provider = str(provider)
        key = "" if PRESETS.get(provider, {}).get("local") else (keys.get_key(provider) or "")
        if provider == "google":
            from ..instruments.cortex import GOOGLE_URL
            url = GOOGLE_URL
        else:
            url = self._cortex_url(provider) if provider in PRESETS else ""
        if provider == "llama-server" and not url.rstrip("/").endswith("/v1"):
            url = url.rstrip("/") + "/v1"
        if not key and not PRESETS.get(provider, {}).get("local") and provider not in ("openrouter",):
            return {"models": [], "error": "add the API key first"}
        try:
            return {"models": PROV.models(provider, key, url)}
        except Exception as e:
            return {"models": [], "error": f"could not list {provider}'s models: {e}"}

    def m_cortex_setModel(self, provider, model):
        self.m_settings_set(f"model.{provider}", str(model or "").strip())
        return self.cortex_ref(str(provider))

    def m_cortex_setKey(self, provider, key):
        self.m_settings_set(f"apiKey.{provider}", str(key or "").strip())
        return self.cortex_ref(str(provider))

    def m_cortex_setUrl(self, provider, url):
        self.m_settings_set(f"url.{provider}", str(url or "").strip())
        self._probes.clear()
        return self.cortex_ref(str(provider))

    def m_cortex_test(self, cortexId):
        """A tiny call to check a cortex answers (a few tokens)."""
        try:
            r = self.cortex(str(cortexId)).chat([{"role": "user", "content": "Reply with the single word: ready"}], max_tokens=256)
            return {"ok": True, "reply": (r.content or "").strip()[:80]}
        except Exception as e:
            return {"ok": False, "error": str(e)[:300]}

    def cortex(self, cid: str):
        provider, _, model = cid.partition(":")
        if not model and provider != "llama-server":
            model = str(self.settings.get(f"model.{provider}") or PROV.info(provider).get("default") or "")
        key = "" if PRESETS.get(provider, {}).get("local") else keys.get_key(provider)
        url = self.settings.get(f"url.{provider}") or None
        c = make_cortex(provider, model or None, key, url)
        c.think = bool(self.settings.get("code.thinking"))
        from ..models.specialists import see
        c.see = lambda url: see(self.models, url)
        if provider == "llama-server":                # the runner knows whether the loaded model has its image encoder
            st = self.runner.status_
            if st.get("state") == "running" and (not st.get("mmproj") or st.get("vision") is False):
                c.blind = True
        return c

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
        out, started = [], False
        for c in self.connectors:
            if c.get("kind") != "mcp" or not c.get("enabled"):
                continue
            cl = self._mcp.get(c["id"])
            try:
                if cl is None:
                    cl = self._mcp[c["id"]] = MCPClient(self._mcp_cfg(c)).start()
                    c["tools"] = [t["name"] for t in cl.tools]
                    c.pop("note", None)
                    started = True
                out += cl.as_tools()
            except Exception as e:
                c["note"] = f"failed to start: {e}"
                self.emit({"type": "connectors.changed"})
        if started:                                  # a new server's tools: the harness changed
            self.refresh_self()
        return out

    # ---- Capability Intelligence: what Herzian has beyond a task's tool box -----------------------------------
    _SPECIALIST_USE = {"vision": ("describe_image", "sees images for a model that cannot"),
                       "chat": ("delegate", "summarizes, reviews and extracts"),
                       "reasoner": ("delegate", "reasons step by step on a hard question"),
                       "embed": ("code_search", "finds code by meaning")}

    def capability_sources(self, opts: dict | None = None) -> list:
        """Capabilities a task's tool box does not hold, each with its live state: specialist models, agents, MCP
        servers (connected, failed or off), installed applications, and what the person's settings turned off."""
        from ..instruments.capabilities import Capability
        from .policy import INSTALL_TOOLS, SPECIALIST_TOOLS, WEB_TOOLS
        opts = opts if opts is not None else session_options(self.settings)
        out: list = []
        sp = getattr(self, "specialist_servers", None)
        for role, (tool, what) in self._SPECIALIST_USE.items():
            st = str((getattr(sp, "status", {}) or {}).get(role, "")) if sp is not None else ""
            if st.startswith(("started", "already up")):
                state, why = "available", ""
            elif st.startswith(("downloading", "downloaded")) or (st.startswith("no llama-server")
                                                                  and getattr(self.runner, "installing_engines", False)):
                state, why = "loading", "it is being set up (its model or the llama.cpp runtime is downloading)"
            elif not st:
                state, why = "not installed", "this computer has no model for it yet (Models > Discover)"
            else:
                state, why = "failed", st[:160]
            out.append(Capability(f"specialist:{role}", f"{role} specialist", what, "specialist", "vision" if role == "vision" else "specialists",
                                  "specialist", tool, state, why))
        hear = self.voice.have("hear") if getattr(self, "voice", None) is not None else False
        out.append(Capability("transcribe_audio", "speech recognition", "turns speech in audio files into text", "specialist", "audio",
                              "tool" if hear else "specialist", "transcribe_audio", "available" if hear else "not installed",
                              "" if hear else "the speech model is not downloaded (Settings > Voice)"))
        try:
            for a in self.agent_profiles():
                out.append(Capability(f"agent:{a.id}", a.role, a.description, "agent", "agents", "agent", "deploy_agent"))
        except Exception:
            pass
        try:                                            # plugins: what each brings, on, off or ready to install
            for pv in self.plugins.listing():
                brings = [f"{len(pv[k])} {k}" for k in ("skills", "commands", "agents", "servers") if pv.get(k)]
                what = (pv.get("description") or "")[:140] + (" Brings " + ", ".join(brings) + "." if brings else "")
                if not pv.get("installed"):
                    state, why = "not installed", "ready to install in Settings > Customize > Plugins"
                elif not pv.get("enabled"):
                    state, why = "disabled", "installed but turned off in Settings > Customize > Plugins"
                else:
                    state, why = "available", ""
                out.append(Capability(f"plugin:{pv['id']}", f"plugin {pv.get('name') or pv['id']}", what, f"plugin:{pv['id']}",
                                      "plugins", "provider", "", state, why))
            for name, s in self.plugins.skills().items():
                if ":" in name:
                    continue
                out.append(Capability(f"skill:{name}", name, s.description or s.kind, f"plugin:{s.plugin}" if s.plugin else "skill",
                                      "skills", "skill", "use_skill"))
        except Exception:
            pass
        for c in self.connectors:
            if c.get("kind") == "skill" and c.get("enabled"):
                out.append(Capability(f"skill:{c['name']}", c["name"], (c.get("instructions") or c.get("perm") or "")[:160],
                                      "skill", "skills", "skill", "use_skill"))
        for c in self.connectors:
            if c.get("kind") != "mcp":
                continue
            name, tools = c.get("name", c.get("id", "?")), c.get("tools") or []
            if not c.get("enabled"):
                state, why = "disabled", "turned off in Settings > Customize > Connectors"
            elif c.get("note"):
                state, why = "disconnected", f"{c['note']}; capability(action='request') tries to reconnect it"
            elif c.get("id") in self._mcp:
                state, why = "available", ""
            else:
                state, why = "disconnected", "not started yet; capability(action='request') starts it"
            src = f" (from plugin {c['plugin']})" if c.get("plugin") else ""
            out.append(Capability(f"mcp:{name}", f"MCP server {name}", f"{len(tools)} tools{src}" + (": " + ", ".join(tools[:12]) if tools else ""),
                                  f"mcp:{name}", "MCP", "provider", "", state, why))
        try:
            for row in self.instruments.describe():
                if row["kind"] == "environment":
                    out.append(Capability(row["name"], row["name"].split(":", 1)[-1], row.get("description", ""), "environment:" + row["name"].split(":", 1)[-1],
                                          "3d" if any(k in row["name"].lower() for k in ("blender", "cad", "fusion", "freecad")) else "applications",
                                          "provider", "", "available" if row["available"] else "not installed",
                                          "" if row["available"] else "the application is not installed on this computer"))
        except Exception:
            pass
        if not opts.get("computer"):
            out.append(Capability("computer", "computer control", "screenshots, clicking and typing in desktop applications",
                                  "computer", "computer", "provider", "", "disabled", "Computer use is off (Settings > Capabilities)"))
        if not opts.get("forge"):
            out.append(Capability("forge", "the Forge", "makes new tools, tested and reviewed", "forge", "made by Herzian",
                                  "provider", "", "disabled", "the Forge is off (Settings > Capabilities)"))
        why_off = {**{n: "web tools are off (Settings > Capabilities)" for n in WEB_TOOLS},
                   **{n: "downloads are off (Settings > Capabilities)" for n in INSTALL_TOOLS},
                   **{n: "agents and specialists are off (Settings > Capabilities)" for n in SPECIALIST_TOOLS}}
        for n in opts.get("denied") or []:
            if n in BY_NAME:
                t = BY_NAME[n]
                out.append(Capability(n, n, t.description, "builtin", t.group, "tool", n, "disabled", why_off.get(n, "turned off in Settings")))
        return out

    def capability_request(self, cap, why: str = "", session_id: str = "") -> str:
        """Make a capability usable when Herzian can (start or restart an MCP server), else tell the person exactly what
        is needed; never grants a permission or changes a setting by itself."""
        if cap.provider.startswith("mcp:") and cap.state in ("disconnected", "failed"):
            name = cap.provider.split(":", 1)[1]
            c = next((c for c in self.connectors if c.get("kind") == "mcp" and c.get("name") == name), None)
            if c is not None:
                old = self._mcp.pop(c.get("id"), None)
                try:
                    if old is not None:
                        old.stop()
                except Exception:
                    pass
                c.pop("note", None)
                self.mcp_tools()
                if c.get("id") in self._mcp and not c.get("note"):
                    return f"{cap.id} is connected again ({len(c.get('tools') or [])} tools); capability_search finds them"
                return f"{cap.id} could not connect: {c.get('note', 'no answer')}"
        self.emit({"type": "notify", "kind": "needsMe", "sessionId": session_id, "title": f"Herzian needs {cap.name}",
                   "body": (f"{why}. " if why else "") + f"It is {cap.state}" + (f": {cap.reason}" if cap.reason else "") + "."})
        return f"{cap.id} is {cap.state}" + (f" ({cap.reason})" if cap.reason else "") + "; the person has been told what it needs"

    def m_capabilities_list(self):
        """Settings/Tools: every capability Herzian knows of and its state, as a fresh task would see it."""
        from ..instruments.capabilities import CapabilityIntelligence
        from ..instruments.permissions import PermissionGate
        from ..instruments.tools import ToolBox, ToolContext
        from ..instruments.workspace import Workspace
        opts = session_options(self.settings)
        box = ToolBox(ToolContext(Workspace(self.home), PermissionGate(mode="default")),
                      extra=[*self.mcp_tools(), *self.instruments.tools(("environment",)),
                             *([*self.forge.tools(), *self.forge.approved()] if opts["forge"] else [])])
        for n in opts["denied"]:
            box.tools.pop(n, None)
        hci = CapabilityIntelligence(box, lambda: self.capability_sources(opts))
        rows = hci.index()
        from dataclasses import asdict
        return {"counts": hci.counts(rows), "items": [asdict(r) for r in rows]}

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
        threading.Thread(target=self.router.warm, name="router", daemon=True).start()
        from ..models.bundled import SpecialistServers
        self.specialist_servers = SpecialistServers()   # the bundled summarizer/reviewer and code-search embedder (not self.specialists: that is the routing record)
        self.specialist_servers.engine_exe = lambda: (self.runner.exe() or [""])[-1]
        self.runner.on_engine = self._engine_installed
        threading.Thread(target=self._place_and_start, name="specialists", daemon=True).start()
        self.engine.start()
        self.engine.ready.wait()
        self._clock = threading.Thread(target=self._sleep_clock, name="alpha-sleep", daemon=True)
        self._clock.start()
        self.runner.boot()
        self.runner.ensure_engines()
        self.self_update.watch()                       # newer releases: installed by itself (updates.auto) or announced
        self.dev.boot()
        self.refresh_self()

    # ---- The GPU broker: helpers on the GPU when it has room and they are in demand ------------
    def _place_and_start(self) -> None:
        """Decide where each helper runs (gpu.py), then start the specialist servers there."""
        from ..gpu import PRIORS, VOICE_VRAM_MB, GpuBroker
        from ..voice import hear_gpu_ok, speak_gpu_ok
        sp = self.specialist_servers
        b = self.gpu = GpuBroker()
        try:
            for role in sp.owned():
                need = sp.need_mb(role)
                if need:
                    cpu_ms, gpu_ms, rate = PRIORS[role]
                    b.register(role, need, lambda d, r=role: sp.set_device(r, d), cpu_ms, gpu_ms, rate)
            for part, ok in (("hear", hear_gpu_ok), ("speak", speak_gpu_ok)):
                if ok():
                    cpu_ms, gpu_ms, rate = PRIORS[f"voice-{part}"]
                    b.register(f"voice-{part}", int(VOICE_VRAM_MB[part]), lambda d, p=part: self.voice.set_device(p, d),
                               cpu_ms, gpu_ms, rate, device=self.voice.device[part])
            names = {"specialist": "chat", "embedder": "embed", "reasoner": "reasoner", "vision": "vision"}
            self.models.on_use = lambda name, ms: b.touch(names.get(name, name), ms)
            self.voice.on_use = b.touch
            self.runner.before_load = b.make_room
            b.place()
        except Exception as e:
            logging.getLogger(__name__).warning("GPU broker could not place the helpers: %s", e)
        self.specialist_servers.start()
        b.start()
        threading.Thread(target=self._check_bundled_vision, name="vision-check", daemon=True).start()

        def arrived(role: str) -> None:              # a specialist's model finished downloading: place it, start it
            sp.plan([role])
            need = sp.need_mb(role)
            if need and role in PRIORS:
                cpu_ms, gpu_ms, rate = PRIORS[role]
                b.register(role, need, lambda d, r=role: sp.set_device(r, d), cpu_ms, gpu_ms, rate)
                b.admit(role)
            sp.start([role])
        sp.fetch_missing(arrived)

    def _engine_installed(self, path: str) -> None:
        """A llama.cpp engine was installed: specialists that could not start for want of llama-server start now."""
        sp = getattr(self, "specialist_servers", None)
        if sp is None:
            return
        idle = [r for r, st in sp.status.items() if str(st).startswith("no llama-server")]
        if idle:
            sp.plan(idle)
            sp.start(idle)
            threading.Thread(target=self._check_bundled_vision, name="vision-check", daemon=True).start()

    _ROLE_SERVER = {"describe_image": "vision", "summarize": "chat", "review": "chat", "extract": "chat",
                    "reason": "reasoner", "embed_code": "embed"}

    def _specialist_loading(self, role: str) -> bool:
        """The bundled server for `role` is starting or its model is downloading: worth waiting for."""
        sp = getattr(self, "specialist_servers", None)
        st = str((getattr(sp, "status", {}) or {}).get(self._ROLE_SERVER.get(role, role), "")) if sp is not None else ""
        if st.startswith("no llama-server") and getattr(self.runner, "installing_engines", False):
            return True                     # the llama.cpp runtime is downloading on the first run; it starts after
        return st.startswith(("started", "downloading", "downloaded", "already up"))

    def _check_bundled_vision(self) -> None:
        """Once the bundled vision specialist answers, prove it takes an image; the Models page shows the result."""
        from ..models import VISION_URL, SPECIALIST_KEY
        from ..models.multimodal import smoke_test
        sp = getattr(self, "specialist_servers", None)
        if sp is None or not str(sp.status.get("vision", "")).startswith(("started", "already up")):
            return
        t0 = time.time()
        while time.time() - t0 < 600:
            b = self.models.backends.get("vision")
            self.models.refresh("describe_image")
            if b is not None and b.available():
                ok, said = smoke_test(str(VISION_URL), SPECIALIST_KEY)
                sp.status["visionCheck"] = ("passed: " if ok else "failed: ") + said[:200]
                if not ok:
                    self.models.errors["describe_image"] = f"vision: {said[:300]}"
                    logging.getLogger(__name__).warning("vision specialist failed its check: %s", said)
                return
            time.sleep(3)

    def m_specialists_jobs(self):
        """The specialist monitor: calls waiting, running, finished, and the last failure of each role."""
        return {**self.specialist_jobs.status(), "errors": dict(self.models.errors)}

    def m_gpu_status(self):
        b = getattr(self, "gpu", None)
        return b.status() if b is not None else {"gpu": None, "on": False, "forceCpu": False, "budgetMb": 0, "helpers": [], "moves": []}

    def m_gpu_hint(self, helper="", perMinute=6.0):
        """The app expects a helper to be used soon (voice mode opened, an image attached)."""
        b = getattr(self, "gpu", None)
        if b is not None:
            b.hint(str(helper), float(perMinute or 6.0))
            threading.Thread(target=b.rebalance, name="gpu-hint", daemon=True).start()
        return {"ok": True}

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

    @property
    def self_update(self):
        if getattr(self, "_self_update", None) is None:
            from .selfupdate import BackendUpdater
            self._self_update = BackendUpdater(self.home, self.runner._http_get, self.emit, settings=lambda: self.settings,
                                               busy=lambda: any(s.status == "running" for s in self.sessions.values()))
        return self._self_update

    def m_app_updateStatus(self):
        """Settings > About: this backend's version and whether a newer one is out (checked every few hours)."""
        return self._run(self.self_update.check)

    def m_app_updateCheck(self):
        return self._run(self.self_update.check, True)

    def m_app_update(self):
        """Download and stage the newest backend (or git pull in a source checkout); the app restarts it."""
        return self.self_update.install()

    def m_app_updateRollback(self):
        return self.self_update.rollback()

    def m_app_downloadUpdate(self):
        """Settings > Updates: download the newest app installer in the background (app.update events carry its
        progress and, once done, its path); the app then runs it and quits."""
        su = self.self_update
        if not su.latest_app.get("asset"):
            su.check(True)
        if not su.latest_app.get("asset"):
            raise RpcError(-32000, "no app installer is published yet")

        def go():
            try:
                su.download_app()
            except Exception as e:                      # kept in app_progress for the page
                logging.getLogger(__name__).warning("app update download failed: %s", e)
        threading.Thread(target=go, daemon=True, name="app-update").start()
        return {"ok": True, "started": True}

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

    def scratch_folder(self) -> str:
        """A folder of its own for a conversation started without one: files the model makes go here until the
        person picks a folder (session.setProject)."""
        p = self._p(os.path.join("chats", time.strftime("%Y-%m-%d-%H%M%S") + "-" + new_id("c")[-4:]))
        os.makedirs(p, exist_ok=True)
        return p

    def is_scratch(self, project: str) -> bool:
        root = os.path.normcase(os.path.abspath(self._p("chats")))
        return os.path.normcase(os.path.abspath(project or "")).startswith(root + os.sep)

    def resolve_project(self, project: str) -> str:
        """A full path, or a folder name the person knows it by (a past session's project, or a folder in their
        user folder, Documents or Desktop). No folder at all: a scratch folder of its own."""
        if not str(project or "").strip():
            return self.scratch_folder()
        p = os.path.expandvars(os.path.expanduser(str(project).strip().strip('"')))
        if os.path.isdir(p):
            return os.path.abspath(p)
        if os.path.isfile(p):
            raise RpcError(-32602, f"“{os.path.basename(p)}” is a file, not a folder. Attach it to the message "
                                   "instead, or pick the folder it is in.")
        name = os.path.basename(p.rstrip("\\/"))
        for s in sorted(self.sessions.values(), key=lambda s: -s.updated):
            if os.path.basename(s.project.rstrip("\\/")).lower() == name.lower() and os.path.isdir(s.project):
                return s.project
        home = self.user_folder()
        for base in (home, os.path.join(home, "Documents"), os.path.join(home, "Desktop"), os.path.join(home, "OneDrive", "Documents")):
            if os.path.isdir(os.path.join(base, name)):
                return os.path.join(base, name)
        raise RpcError(-32602, f"The folder “{name}” could not be found (it may have been moved, renamed or "
                               f"deleted: {p}). Pick it again, or choose “No folder” to just chat.")

    def m_session_create(self, objective, project, cortexId, mode, constraints=None, attachments=None):
        project = self.resolve_project(project)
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
        if self.is_scratch(s.project):
            s.add_record("constraint", f"No project folder was chosen: this conversation has its own scratch folder "
                         f"{s.project}. Just talking needs no folder. When work needs one, make files here, or create "
                         f"a folder where the person wants it (ask where if it matters), or ask them to pick one.",
                         "user", "reliable")
        self.sessions[s.id] = s
        s.save()
        if objective.strip():
            turn = {"kind": "user", "id": new_id("t"), "text": objective}
            if attachments:
                turn["attachments"] = list(attachments)
                s.attachments = list(attachments)
            s._turn(turn)
            s.dispatch(objective, attachments)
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
        self.grant(s.gate, s.project, path)

    def m_session_setProject(self, id, project):
        """Give a conversation that started without a folder (or in another one) the folder to work in. Files the
        model made in its scratch folder stay there; the model is told where they are."""
        s = self._session(id)
        new = self.resolve_project(project)
        old, was_scratch = s.project, self.is_scratch(s.project)
        s.project = s.workdir = new
        self.grant(s.gate, new)
        s.save()
        made = [f for f in os.listdir(old) if not f.startswith(".")] if was_scratch and os.path.isdir(old) else []
        note = f"The person chose the folder to work in: {new}." + (
            f" Files made before are still in {old}: {', '.join(made[:20])}." if made else "")
        s.add_record("constraint", note, "user", "reliable")
        self.emit({"type": "session.summary", "summary": s.summary()})
        return s.summary()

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
        s.send(text, person, list(attachments or []))
        return {}

    # ---- attachments (instruments/attachments.py): what the person gives Alpha to see ----------
    def m_attachments_put(self, name, data):
        """A pasted or dropped file without a path on disk, saved so it can be attached like any other."""
        from ..instruments.attachments import kind, preview, save_upload
        path = self._run(save_upload, self.home, str(name or ""), str(data or ""))
        k = kind(path)
        return {"path": path, "name": os.path.basename(path), "kind": k, "size": os.path.getsize(path),
                "thumb": (preview(path) or "") if k == "image" else ""}

    def m_picture_give(self, sessionId, id, path=""):
        """The screenshot or photo the person sent for Alpha's ask (path "" declines)."""
        return {"ok": self._session(sessionId).give_picture(str(id), str(path or ""))}

    def m_attachments_info(self, paths):
        """Kind, size and (for images) a thumbnail of each attachment, for the composer's chips."""
        from ..instruments.attachments import kind, preview
        out = []
        for p in paths or []:
            if not os.path.exists(p):
                out.append({"path": p, "name": os.path.basename(p), "kind": "missing", "size": 0, "thumb": ""})
                continue
            k = kind(p)
            out.append({"path": p, "name": os.path.basename(p.rstrip("\\/")) or p, "kind": k,
                        "size": os.path.getsize(p) if k != "folder" else 0, "thumb": preview(p) if k == "image" else ""})
        return out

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

    def m_session_setStyle(self, id, style):
        """Chat, Work, or Auto (the router decides per message): how the session treats what the person says."""
        from .session import STYLES
        if style not in STYLES:
            raise RpcError(-32602, f"unknown style {style!r}; one of {', '.join(STYLES)}")
        s = self._session(id)
        s.style = style
        s._touch()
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
        return [self.cortex_ref(i, up) for i in list(dict.fromkeys(list(PRESETS) + list(REMOTE)))]

    def default_cortex(self) -> str:
        return self.settings.get("code.defaultCortex") or self.settings.get("defaultCortex") or "llama-server"

    def default_mode(self) -> str:
        return self.settings.get("code.permissionMode") or self.settings.get("defaultMode") or "auto"

    def m_cortex_switch(self, sessionId="", cortexId="", newSessionsToo=False, everywhere=False):
        """Think with another cortex from the next step. `everywhere`: every open session and every new one (the
        default the whole app uses); else this session (and new ones with `newSessionsToo`)."""
        if not cortexId:
            raise RpcError(-32602, "no cortex given")
        targets = [x for x in self.sessions.values() if not getattr(x, "archived", False)] if everywhere else [self._session(sessionId)]
        for s in targets:
            if s.cortex_id == cortexId:
                continue
            s.cortex_id = cortexId
            if s.proc is not None:
                s.proc.cortex = self.cortex(cortexId)    # the instrument changes; Alpha's state does not
            self.emit({"type": "mission", "sessionId": s.id, "mission": s.mission()}, s.id)   # the top bar shows it now
            s._touch()
        if everywhere or newSessionsToo:
            self.m_settings_set("code.defaultCortex", cortexId)
        return {"cortexId": cortexId, "sessions": len(targets)}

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

    @staticmethod
    def _touched(s) -> dict:
        t = dict(getattr(s, "touched", None) or {})
        if s.proc is not None:
            t.update({k: v for k, v in s.proc.ws.touched.items() if k not in t})
        return t

    def _touched_diff(self, s) -> list[dict]:
        """What Alpha changed, from its own record of each file before its first edit (works without git)."""
        import difflib
        out = []
        for rel, before in sorted(self._touched(s).items()):
            p = os.path.join(s.workdir, rel)
            try:
                now = open(p, encoding="utf-8", errors="replace").read() if os.path.isfile(p) else None
            except OSError:
                now = None
            if now == before:
                continue
            status = "A" if before is None else "D" if now is None else "M"
            f = {"path": rel, "status": status, "add": 0, "del": 0, "hunks": []}
            hunk = None
            for line in difflib.unified_diff((before or "").splitlines(), (now or "").splitlines(), lineterm="", n=3):
                if line.startswith(("---", "+++")):
                    continue
                if line.startswith("@@"):
                    hunk = {"id": f"{rel}#{len(f['hunks'])}", "header": line, "lines": [], "state": "pending"}
                    f["hunks"].append(hunk)
                elif hunk is not None and line[:1] in (" ", "+", "-"):
                    hunk["lines"].append({"t": line[0], "s": line[1:]})
                    f["add"] += line[0] == "+"
                    f["del"] += line[0] == "-"
            out.append(f)
        return out

    def m_changes_list(self, sessionId):
        s = self._session(sessionId)
        is_git = self.git(s.workdir, "rev-parse", "--is-inside-work-tree") == "true"
        base = self.git(s.workdir, "rev-parse", "--short", "HEAD") if is_git else ""
        files = self._diff(s.workdir) if is_git else []
        have = {f["path"] for f in files}
        files += [f for f in self._touched_diff(s) if f["path"] not in have]
        return {"files": files, "pr": getattr(s, "pr", None), "repo": s.workdir, "base": base, "git": is_git}

    def m_changes_init(self, sessionId):
        """Make the session's folder a git repository, so its changes can be committed and pushed."""
        s = self._session(sessionId)
        self.git(s.workdir, "init", check=True)
        self.emit({"type": "changes", "sessionId": s.id}, s.id)
        return {}

    def m_changes_file(self, sessionId, path):
        """One changed file before and after (for the side-by-side view)."""
        s = self._session(sessionId)
        before = self._touched(s).get(path)
        if before is None and self.git(s.workdir, "rev-parse", "--is-inside-work-tree") == "true":
            before = self.git(s.workdir, "show", f"HEAD:{path}") or None
        p = os.path.join(s.workdir, path)
        after = open(p, encoding="utf-8", errors="replace").read() if os.path.isfile(p) else None
        return {"path": path, "before": before, "after": after}

    def m_changes_hunk(self, sessionId, path, hunkId, action):
        s = self._session(sessionId)
        if action == "accept":
            return {}
        touched = self._touched(s)
        if path in touched and self.git(s.workdir, "rev-parse", "--is-inside-work-tree") != "true":
            p = os.path.join(s.workdir, path)                 # no git: put the file back as it was before Alpha
            before = touched[path]
            if before is None:
                if os.path.isfile(p):
                    os.remove(p)
            else:
                os.makedirs(os.path.dirname(p) or ".", exist_ok=True)
                with open(p, "w", encoding="utf-8", newline="") as fh:
                    fh.write(before)
            self.emit({"type": "changes", "sessionId": s.id}, s.id)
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
        """Everything running in the background: Alpha's own runs, background commands it started, agents and
        subagents, and model downloads."""
        out = []
        held = getattr(self, "awake_ids", set())
        for s in self.sessions.values():
            if sid and s.id != sid:
                continue
            if s.status in ("running", "waiting"):
                out.append({"id": f"{s.id}:alpha", "sessionId": s.id, "title": s.title, "kind": "session",
                            "status": "running" if s.status == "running" else "waiting", "keepAwake": f"{s.id}:alpha" in held,
                            "tail": [t.get("text", "")[-200:] for t in s.turns[-2:] if t.get("kind") == "alpha"],
                            "detail": s.detail or f"step {s.step}", "started": s.started})
            bg = s.proc.ctx.background if s.proc is not None else {}
            for name, p in bg.items():
                alive = getattr(p, "poll", lambda: 0)() is None
                out.append({"id": f"{s.id}:{name}", "sessionId": s.id, "title": name, "kind": "server",
                            "status": "running" if alive else "done", "keepAwake": f"{s.id}:{name}" in held,
                            "tail": list(getattr(p, "_alpha_tail", []))[-6:], "detail": str(getattr(p, "args", ""))[:120]})
            pool = getattr(s, "pool", None)
            for r in (pool.runs.values() if pool else []):
                out.append({"id": f"{s.id}:{r.id}", "sessionId": s.id, "title": r.objective[:80], "kind": "subagent",
                            "status": {"running": "running", "done": "done", "stopped": "stopped"}.get(r.state, "failed"),
                            "keepAwake": f"{s.id}:{r.id}" in held, "tail": (r.log[-4:] + ([r.result[-200:]] if r.result else [])),
                            "detail": f"{r.profile.role} · step {r.step}/{r.profile.max_steps}"})
        if not sid:
            for d in getattr(self.runner, "downloads", lambda: [])() if callable(getattr(self.runner, "downloads", None)) else []:
                out.append(d)
        # Live items are recorded, so the list keeps them once they end and across restarts.
        for t in out:
            if t.get("kind") in ("server", "subagent", "download") and t.get("id"):
                self.tasks.upsert(t["id"], notify=False, kind=t["kind"], title=t.get("title"), sessionId=t.get("sessionId"),
                                  status=t.get("status"), detail=t.get("detail"), tail=t.get("tail"))
        seen = {t["id"] for t in out if t.get("id")}
        out += [t for t in self.tasks.list(sid) if t["id"] not in seen]
        return out

    def m_tasks_list(self, sessionId=None):
        return self._tasks(sessionId)

    def m_tasks_stop(self, id):
        sid, _, name = id.partition(":")
        s = self._session(sid)
        if name == "alpha":
            s.stop()
            return {}
        if s.proc is not None:
            p = s.proc.ctx.background.get(name)
            if p is not None:
                from ..instruments.procs import kill_tree
                kill_tree(p)                              # the server and everything it started
        if getattr(s, "pool", None):
            s.pool.stop(name)
        self.emit({"type": "tasks.changed"})
        return {}

    def m_tasks_keepAwake(self, id, on):
        """Mark one task to hold the PC awake while it runs (the desktop app holds the lock; this keeps the flag)."""
        held = self.__dict__.setdefault("awake_ids", set())
        if on:
            held.add(id)
        else:
            held.discard(id)
        self.emit({"type": "tasks.changed"})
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
    def agent_profiles(self) -> list[AgentProfile]:
        """Every agent Alpha can deploy: the presets, the person's own, and those plugins bring."""
        custom = [AgentProfile(a["id"], a.get("role") or a["id"], a.get("description", ""), a.get("tools") or list(READ),
                               int(a.get("maxSteps") or AGENT_MAX_STEPS), a.get("cortex") or None,
                               a.get("prompt") or f"You are {a.get('role') or a['id']}, one of Alpha's agents. {a.get('description', '')}")
                  for a in self.custom_agents]
        plug = [AgentProfile(d.id, d.name, d.description, tools_from(d.tools),
                             prompt=d.instructions or f"You are {d.name}. {d.description}") for d in self.plugins.agents()]
        return list(PRESET_AGENTS) + custom + plug

    def _agent_kind(self, aid: str) -> str:
        if any(a["id"] == aid for a in self.custom_agents):
            return "custom"
        if ":" in aid:
            return "plugin"
        return "preset"

    def session_pool(self, s) -> SubagentPool:
        if getattr(s, "pool", None) is None:
            s.pool = SubagentPool(int(self.settings.get("code.subagentsMax") or SUBAGENTS_MAX), self.agent_record,
                                  on_finish=self.agent_finished)
        return s.pool

    def agent_finished(self, run) -> None:
        """An agent's job is over: the ontology keeps who did what and how it went, beside the harness's self-index."""
        onto = self.mind.ontology
        if onto is None:
            return
        try:
            from ..instruments.agents import kind_of
            onto.add(f"task:{run.id}", "herzian.Task", "herzian", {"objective": run.objective[:300], "state": run.state,
                     "kind": kind_of(run.objective), "merge": run.merge[:200], "after": list(run.after)}, source="lived")
            if onto.get(f"agent:{run.profile.id}", "herzian") is None:
                onto.add(f"agent:{run.profile.id}", "herzian.Agent", "herzian", {"description": run.profile.description[:200]})
            onto.relate(f"agent:{run.profile.id}", "worked_on" if run.state == "done" else "failed_at", f"task:{run.id}",
                        "herzian", source="lived", strict=False)
            for a in run.after:
                if onto.get(f"task:{a}", "herzian") is not None:
                    onto.relate(f"task:{run.id}", "depends_on", f"task:{a}", "herzian", source="lived", strict=False)
        except Exception:
            pass

    def agent_step(self, s, run) -> None:
        """An agent took a step: the Agents canvas and the bubble's Tasks follow it live (at most 4 updates a second)."""
        t = time.time()
        if run.state == "running" and t - self._agent_emit.get(s.id, 0) < 0.25:
            return
        self._agent_emit[s.id] = t
        self.tasks.upsert(f"{s.id}:{run.id}", notify=False, kind="subagent", sessionId=s.id, title=run.objective[:80],
                          status={"running": "running", "done": "done", "stopped": "stopped"}.get(run.state, "failed"),
                          detail=f"{run.profile.role} · step {run.step}/{run.profile.max_steps}",
                          tail=(run.log[-4:] + ([run.result[-200:]] if run.result else [])), parent=f"{s.id}:alpha")
        try:
            self.emit({"type": "agents", "sessionId": s.id, "graph": self.m_agents_graph(s.id)}, s.id)
        except Exception:
            pass
        self.emit({"type": "tasks.changed"})
        if run.state in ("done", "failed"):
            s.add_record("finding" if run.state == "done" else "failure",
                         f"{run.profile.role}: {(run.result or '')[:400]}", run.id, "unverified")

    def m_agents_graph(self, sessionId):
        s = self._session(sessionId)
        agents = [{"id": "alpha", "role": "Alpha", "cortex": s.cortex_id, "objective": s.objective_text[:120],
                   "step": s.step, "maxSteps": s.limits.get("max_steps", 0), "track": [0, 0],
                   "state": {"running": "running", "waiting": "waiting", "done": "done", "failed": "failed"}.get(s.status, "resting"),
                   "tools": [], "jobs": 0, "kind": "alpha"}]
        pool = getattr(s, "pool", None)
        jobs: dict[str, int] = {}
        for r in (pool.runs.values() if pool else []):
            jobs[r.profile.id] = jobs.get(r.profile.id, 0) + 1
            agents.append({"id": r.id, "role": r.profile.role, "cortex": r.profile.cortex or s.cortex_id,
                           "objective": r.objective[:200], "step": r.step, "maxSteps": r.profile.max_steps,
                           "track": [r.step, r.profile.max_steps],
                           "state": {"running": "running", "done": "done", "partial": "done", "stopped": "resting"}.get(r.state, "failed"),
                           "spawnedBy": r.spawned_by, "tools": r.profile.tools, "result": (r.result or "")[:1200],
                           "log": r.log[-12:], "profile": r.profile.id, "kind": "run", "after": list(r.after),
                           "verified": r.verified[:600], "merge": r.merge[:300], "redo": r.redo, "task": r.state,
                           "contract": r.contract, "report": r.report, "why": r.why[:400], "tokens": r.usage.total})
        for a in self.agent_profiles():
            done, total = self.agent_record.rate(a.id)
            agents.append({"id": a.id, "role": a.role, "cortex": a.cortex or s.cortex_id, "objective": a.description,
                           "step": 0, "maxSteps": a.max_steps, "track": [0, 0], "state": "resting", "tools": a.tools,
                           "jobs": jobs.get(a.id, 0), "kind": self._agent_kind(a.id), "record": [done, total]})
        entries = [{**e, "writtenBy": e["by"], "readBy": ["alpha"]} for e in s.record]
        return {"agents": agents, "entries": entries}

    def m_agents_deploy(self, sessionId, agentId, objective):
        """The person sends one of Alpha's agents to do something, in the session's folder, now."""
        from ..instruments.tools import ToolContext, Workspace
        s = self._session(sessionId)
        objective = (objective or "").strip()
        if not objective:
            raise RpcError(-32602, "say what the agent should do")
        prof = next((a for a in self.agent_profiles() if a.id == agentId), None)
        if prof is None:
            raise RpcError(-32004, f"no agent {agentId}")
        ctx = s.proc.ctx if s.proc is not None and s.thread is not None and s.thread.is_alive() else \
            ToolContext(Workspace(s.workdir), s.gate, s._ask)
        try:
            cortex = self.cortex(prof.cortex or s.cortex_id)
            run, _ = self.session_pool(s).spawn(objective, cortex, ctx, profile=prof,
                                                on_step=lambda r: self.agent_step(s, r), spawned_by="you")
        except (RuntimeError, CortexError) as e:
            raise RpcError(-32000, str(e))
        self.agent_step(s, run)
        return {"id": run.id}

    def m_agents_stop(self, sessionId, agentId):
        s = self._session(sessionId)
        if agentId == "alpha":
            s.stop()
        elif getattr(s, "pool", None):
            s.pool.stop(agentId)
        return {}

    def m_agents_wake(self, sessionId, agentId, objective=None):
        s = self._session(sessionId)
        if agentId == "alpha":
            s.start()
            return {}
        pool = getattr(s, "pool", None)
        last = next((r for r in reversed(list(pool.runs.values())) if r.profile.id == agentId), None) if pool else None
        job = (objective or "").strip() or (last.objective if last else "")
        if not job:          # woken with no job and none before: it does what it is for, on this project
            prof = next((a for a in self.agent_profiles() if a.id == agentId), None)
            if prof is None:
                raise RpcError(-32004, f"no agent {agentId}")
            job = (f"You were woken on this project ({s.objective_text[:200]}). As its {prof.role}: {prof.description} "
                   "Look over the project, do what your role is for where it is clearly worth it, and report what you found and did.")
        return self.m_agents_deploy(sessionId, agentId, job)

    def refresh_self(self) -> None:
        """Re-index the harness in the background: one run at a time, and asks made while it runs fold into one
        more run after it (every step used to start its own, hundreds at once, starving the session's work)."""
        with self._self_lock:
            if self._self_running:
                self._self_again = True
                return
            self._self_running = True

        def run():
            while True:
                try:
                    self.know_self()
                finally:
                    with self._self_lock:
                        if not self._self_again:
                            self._self_running = False
                            return
                        self._self_again = False

        threading.Thread(target=run, name="know-self", daemon=True).start()

    def know_self(self) -> dict:
        """One picture of the harness: its models, instruments, tools, environments, agents and skills go into the
        ontology, so routing, permissions, memory and the model all reason over the same named things."""
        onto = self.mind.ontology
        if onto is None:
            return {}
        try:
            from ..instruments.tools import CATALOG
            from ..ontology.learn import make_placer
            from ..ontology.operational import index
            from ..models.specialists import embed
            if onto.placer is None:
                onto.placer = make_placer(lambda texts: embed(self.models, texts))
            insts = self.instruments.describe()
            envs = [{"name": i["name"].split(":", 1)[-1], "available": i["available"], "tools": i["tools"]}
                    for i in insts if i["kind"] == "environment"]
            try:
                skills = self.m_skills_list()
            except Exception:
                skills = []
            st = index(onto, models=self.models.status(), instruments=insts, tools=CATALOG,
                       agents=[{"name": a.id, "description": a.description, "tools": a.tools} for a in self.agent_profiles()],
                       skills=skills, environments=envs)
            return st
        except Exception as e:                       # knowledge of itself is a help, never a reason to fail
            return {"error": str(e)[:200]}

    def m_ontology_status(self):
        """Settings and the Memory canvas: how big the ontology is and what it has learned beyond its seed."""
        onto = self.mind.ontology
        if onto is None:
            return {"entities": 0, "relations": 0, "byType": {}, "learned": {"types": [], "relations": [], "pending": {}}}
        st = onto.stats()
        return {"entities": st["entities"], "relations": st["relations"], "byType": st["by_type"], "learned": onto.learned(),
                "contradictions": onto.contradictions()[:20]}

    def m_ontology_learn(self, text, project="", sessionId=""):
        """Have the model read text and add what it names to the ontology (typed, resolved, checked)."""
        onto = self.mind.ontology
        if onto is None:
            raise RpcError(-32000, "the ontology is off")
        from ..ontology.learn import extract
        cortex = self.cortex(self._session(sessionId).cortex_id if sessionId else self.default_cortex())
        return extract(onto, str(text), lambda m, n: cortex.chat(m, None, max_tokens=n, temperature=0.0).content,
                       os.path.basename(project) if project else "")

    def m_agents_list(self):
        return [{"id": a.id, "role": a.role, "description": a.description, "tools": a.tools, "maxSteps": a.max_steps,
                 "cortex": a.cortex or "", "prompt": a.prompt, "kind": self._agent_kind(a.id)} for a in self.agent_profiles()]

    def m_agents_save(self, agent):
        a = dict(agent or {})
        role = str(a.get("role") or "").strip()
        if not role:
            raise RpcError(-32602, "an agent needs a name")
        a["id"] = a.get("id") if a.get("id") and self._agent_kind(a["id"]) == "custom" else "my-" + re.sub(r"[^a-z0-9]+", "-", role.lower()).strip("-")
        a["tools"] = [t for t in (a.get("tools") or []) if isinstance(t, str)] or list(READ)
        self.custom_agents = [x for x in self.custom_agents if x["id"] != a["id"]] + [a]
        save_json(self._p("agents.json"), self.custom_agents)
        return a

    def m_agents_delete(self, id):
        self.custom_agents = [x for x in self.custom_agents if x["id"] != id]
        save_json(self._p("agents.json"), self.custom_agents)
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
        extra += [(t, self.settings.get("capabilities.forge") is not False) for t in self.forge.tools()]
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

    def m_tools_board(self):
        """Every tool's state, the way it moves: installed (known to Herzian), connected (its server is up),
        authorized (the permission gate lets it run without asking), available (on for jobs), exposed (in some
        running job's tool list now) and executing (a call in flight)."""
        from ..instruments.tools import RUNNING
        exposed = set()
        gate = None
        for s in self.sessions.values():
            p = getattr(s, "proc", None)
            if p is not None and s.status == "running":
                exposed |= set(getattr(p.box, "loaded", []) or [])
                gate = gate or getattr(p.ctx, "gate", None)
        rows = []
        for t in self.m_tools_list():
            name = t["name"] if t["kind"] != "plugin" else t["id"]
            mcp = t["kind"] == "plugin"
            cid = t["id"].split("__")[1] if mcp and t["id"].count("__") >= 2 else ""
            connected = (cid in self._mcp) if mcp else True
            available = t.get("stage") not in ("retired", "proposed", "rejected")
            try:
                auth = gate is None or gate.check(name, t.get("perms") if t.get("perms") in ("read", "edit", "run", "network") else "run").verdict == "allow"
            except Exception:
                auth = False
            state = ("executing" if RUNNING.get(name) else "exposed" if name in exposed else "available" if available and connected
                     else "connected" if connected else "installed")
            rows.append({"id": t["id"], "name": t["name"], "kind": t["kind"], "group": t.get("group", ""), "state": state,
                         "installed": True, "connected": connected, "authorized": bool(auth), "available": available,
                         "exposed": name in exposed, "executing": int(RUNNING.get(name, 0))})
        return rows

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
        """Forget for good: the memory is erased from its store, not hidden. A concept takes the memories that
        are only about it; a lesson goes with all its versions."""
        nid = str(nodeId)
        try:
            if nid.startswith("g:"):
                self.engine.forget(int(nid[2:]))
            elif nid.startswith("project:"):
                raise RpcError(-32000, "a project is not a memory; forget its memories one by one")
            elif any(r.id == nid for r in self.mind.project.records):
                self.mind.project.forget(nid)
            elif any(v.id == nid for v in self.mind.lessons.versions):
                self.mind.lessons.purge(nid)
            else:
                self.mind.episodes.forget(nid)
        except (KeyError, ValueError):
            raise RpcError(-32004, f"no memory {nid}")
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

    def m_models_template(self, path):
        """How Herzian talks to a model file: its template fingerprint, the plans in order, what the book recorded."""
        from ..instruments import templates as T
        from ..instruments.cortex import REASONING_EFFORT
        path = str(path)
        if not os.path.isfile(path):
            raise RpcError(-32602, f"no model file {path}")
        fp, meta = T.from_gguf(path)
        key = T.model_key(path)
        return {"fingerprint": {k: getattr(fp, k) for k in ("family", "tools", "thinking", "system", "has_template", "source")},
                "plans": [p.to_dict() for p in T.BOOK.choose(key, fp, REASONING_EFFORT)],
                "book": T.BOOK.entry(key), "templateChars": len(meta.get("tokenizer.chat_template") or "")}

    def m_models_status(self):
        return self.runner.status()

    def m_instruments_list(self):
        """Every instrument provider: its kind, whether it is there now, and its tools."""
        return self.instruments.describe()

    def m_router_status(self):
        """The orchestration router: what serves each role, the ranking by judged record, every backend."""
        return self.models.status()

    # ---- Windows privacy permissions (microphone, camera, notifications) -------------------------
    def m_permissions_status(self):
        from . import winperm
        return winperm.status()

    def m_permissions_open(self, id=""):
        from . import winperm
        return self._run(winperm.open_settings, str(id or ""))

    # ---- Voice (OpenVox): read replies aloud, hear the person ----------------------------------
    def m_voice_status(self):
        return self.voice.status()

    def m_voice_prepare(self):
        return self._run(self.voice.prepare)

    def m_voice_speak(self, text="", voice="", speed=None, id=""):
        return self._run(self.voice.speak, str(text or ""), str(voice or ""), speed, str(id or ""))

    def m_voice_stop(self, id=""):
        self.voice.stop(str(id or ""))
        return {"ok": True}

    def m_voice_transcribe(self, audio="", rate=16000):
        return self._run(self.voice.transcribe, str(audio or ""), int(rate or 16000))

    def m_router_interaction(self):
        """The chat-vs-work router (Needle 3) and the bundled specialist servers: what loaded, and why not."""
        sp = getattr(self, "specialist_servers", None)
        return {**self.router.state(), "specialists": dict(sp.status) if sp is not None else {}}

    def m_router_route(self, request):
        """Classify a request, serve it with the best backend for what it needs, judge the result."""
        from ..models.specialists import route
        return route(self.models, request)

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

    def m_models_logs(self, since=0, channel="llama"):
        """A log on the Models page: llama (the cortex's llama-server), network, specialists, or app (everything else)."""
        if channel in ("llama", "", None):
            return self.runner.logs(int(since))
        from .. import logbook
        try:
            return logbook.read(str(channel), int(since))
        except ValueError as e:
            raise RpcError(-32602, str(e))

    def m_models_folder(self, path, add=True):
        return self._run(self.runner.folder, path, bool(add))

    def m_models_autostart(self, on=None):
        return self.runner.autostart(on)

    def _runner_emit(self, ev: dict) -> None:
        """The runner's events, and each model download again as a download for the bubble's download manager."""
        self.emit(ev)
        if ev.get("type") == "models.download":
            self.emit({"type": "download", "download": model_download(ev["download"])})

    @staticmethod
    def _hf_token() -> str:
        """The person's Hugging Face token, from the OS credential store (never a file)."""
        try:
            return keys.get_key("huggingface") or ""
        except Exception:
            return ""

    def m_models_engine_update(self, tag="", kind=""):
        """Models > Runtime: install or update llama.cpp engines (one kind, or every default engine that is missing
        and every installed one with a newer build out)."""
        return self.runner.update_engine(str(tag or "") or None, str(kind or "") or None)

    def m_models_engineUpdate(self, tag="", kind=""):
        return self.m_models_engine_update(tag, kind)

    def m_models_engineCheck(self):
        """Look for a newer llama.cpp build now (otherwise every HERZIAN_LLAMA_CHECK_S)."""
        return self._run(self.runner.check_engines, True)

    def m_models_enginePref(self, pref="auto"):
        """Which engine runs models: auto (switches by GPU, model and failures) or one kind."""
        return self.runner.set_engine_pref(str(pref or "auto"))

    def m_models_vision(self, path):
        """Find or fetch a vision model's image encoder (mmproj) and restart it with one."""
        return self._run(self.runner.acquire_projector, str(path))

    def m_models_search(self, query="", sort="downloads", vision=False, author=""):
        return self._run(self.runner.search, str(query or ""), str(sort or "downloads"), bool(vision), str(author or ""))

    def m_models_card(self, repo):
        return self._run(self.runner.card, repo)

    def m_models_files(self, repo):
        from . import sysinfo
        vram = max([g.get("vramMb", 0) for g in sysinfo.gpus()] or [0])
        return self._run(self.runner.files, repo, vram)

    def m_models_pause(self, id):
        return self._run(self.runner.pause, id)

    def m_models_resume(self, id):
        return self._run(self.runner.resume, id)

    def m_models_download(self, repo, file):
        return self._run(self.runner.download, repo, file)

    def m_models_cancel(self, id):
        return self._run(self.runner.cancel, id)

    def m_models_delete(self, path):
        self._run(self.runner.delete, path)
        return {}

    # downloads
    def m_downloads_list(self):
        return self.downloads + [model_download(d) for d in self.runner.store.list() if d["state"] != "cancelled"]

    def m_downloads_answer(self, id, allow):
        for d in self.downloads:
            if d["id"] == id:
                d["state"] = "running" if allow else "cancelled"
                self.emit({"type": "download", "download": d})
        return {}

    # ---- the developer server (devserver.py): Alpha's OpenAI-compatible API and web chat --------------
    def m_dev_status(self):
        return self.dev.status()

    def m_dev_configure(self, patch):
        return self._run(self.dev.configure, dict(patch or {}))

    def m_dev_keyCreate(self, name=""):
        return self._run(self.dev.key_create, name)

    def m_dev_keyRevoke(self, id):
        return self._run(self.dev.key_revoke, id)

    def m_dev_passcode(self, value=""):
        return self._run(self.dev.set_passcode, str(value or ""))

    def m_dev_logs(self, since=0):
        return self.dev.logs(int(since))

    def m_dev_tunnel(self, on):
        return self._run(self.dev.set_tunnel, bool(on))

    # Settings > Environment (envtab.py): Alpha's tunables, changed into the person's own overrides file
    def m_env_list(self):
        from . import envtab
        return envtab.listing()

    def m_env_set(self, key, value=None):
        from . import envtab
        return self._run(envtab.change, key, value)

    # settings, identity, connectors
    def m_settings_get(self):
        out = dict(self.settings)
        for p in dict.fromkeys([q for q in list(PRESETS) + list(REMOTE) if not PRESETS.get(q, {}).get("local")] + ["huggingface"]):
            if not PRESETS.get(p, {}).get("local"):
                try:
                    out[f"hasKey.{p}"] = keys.has_key(p)
                except Exception:
                    out[f"hasKey.{p}"] = False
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
        if key == "code.thinking":                   # running jobs pick it up from their next step
            for sess in list(self.sessions.values()):
                if getattr(sess, "proc", None) is not None and getattr(sess.proc, "cortex", None) is not None:
                    sess.proc.cortex.think = bool(value)
        if key == "code.remoteControl":
            self._remote(bool(value))
        if key in ("code.fullAccessHome", "code.anywhere"):
            for s in self.sessions.values():
                self.grant(s.gate, s.project, s.workdir)
        save_json(self._p("settings.json"), {k: v for k, v in self.settings.items() if not k.startswith("hasKey.")})
        self.emit({"type": "settings.changed", "key": key, "value": value})
        return self.m_settings_get()

    @property
    def profile(self):
        if getattr(self, "_profile", None) is None:
            from .profile import Profile
            self._profile = Profile(self._p("profile.json"))
        return self._profile

    def m_profile_get(self):
        return self.profile.view()

    def m_profile_set(self, patch=None, onboarded=None):
        """The first-run welcome and Settings > Your Alpha > You: the person's name and how to address them."""
        v = self.profile.update(dict(patch or {}), onboarded)
        self.emit({"type": "profile", "profile": v})
        return v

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
                "command": c.get("url") or " ".join([c.get("command", ""), *c.get("args", [])]).strip(),
                "plugin": c.get("plugin", ""),
                **({"note": c["note"]} if c.get("note") else {})}

    def m_connectors_toggle(self, id, enabled):
        for c in self.connectors:
            if c["id"] == id:
                c["enabled"] = bool(enabled)
                if not enabled and id in self._mcp:
                    self._mcp.pop(id).stop()
        save_json(self._p("connectors.json"), self.connectors)
        return {}

    @staticmethod
    def _mcp_cfg(c: dict) -> MCPServerConfig:
        return MCPServerConfig(c["id"], c["name"], c.get("command", ""), c.get("args", []), c.get("env", {}),
                               url=c.get("url", ""), headers=c.get("headers") or {})

    def add_connector(self, name: str, command: str, args: list[str] | None = None, env: dict | None = None,
                      url: str = "", headers: dict | None = None) -> dict:
        c = {"id": new_id("mcp"), "name": name, "kind": "mcp", "command": command, "args": args or [],
             "env": env or {}, "url": url or "", "headers": headers or {}, "enabled": True, "perm": "run",
             "note": "starting…"}
        self.connectors.append(c)
        save_json(self._p("connectors.json"), self.connectors)
        return c

    def _probe_connector(self, c: dict) -> None:
        """Start a newly added MCP server once, so the list shows its tools (or why it failed)."""
        try:
            old = self._mcp.pop(c["id"], None)
            if old is not None:
                old.stop()
            cl = MCPClient(self._mcp_cfg(c)).start()
            self._mcp[c["id"]] = cl
            c["tools"] = [t["name"] for t in cl.tools]
            c.pop("note", None)
        except Exception as e:
            c["note"] = f"failed to start: {e}"
        save_json(self._p("connectors.json"), self.connectors)
        self.emit({"type": "connectors.changed"})
        self.refresh_self()

    def m_connectors_add(self, name, command="", args=None, env=None, url="", headers=None):
        name, command, url = (name or "").strip(), (command or "").strip(), (url or "").strip()
        if not name or not (command or url):
            raise RpcError(-32602, "an MCP server needs a name and a command (or a URL)")
        if command and not args and " " in command:            # "npx -y @x/server" typed as one line
            import shlex
            parts = shlex.split(command, posix=os.name != "nt")
            command, args = parts[0], parts[1:]
        c = self.add_connector(name, command, [str(a) for a in (args or [])], {str(k): str(v) for k, v in (env or {}).items()},
                               url, {str(k): str(v) for k, v in (headers or {}).items()})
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
        self.refresh_self()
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
        self.refresh_self()
        return self._connector_view(c)

    def m_connectors_restart(self, id):
        c = next((x for x in self.connectors if x["id"] == id), None)
        if c is None:
            raise RpcError(-32004, f"no connector {id}")
        c["note"] = "starting…"
        threading.Thread(target=self._probe_connector, args=(c,), daemon=True).start()
        return self._connector_view(c)

    def skill_guidance(self) -> str:
        """The skills index the cortex reads at the start of a session: names and when to use each, never their
        full text (use_skill loads that when one applies)."""
        own = [c for c in self.connectors if c.get("kind") == "skill" and c.get("enabled") and c.get("instructions")]
        return skill_index(self.plugins.skills(), own)

    def skill_map(self) -> dict:
        """name -> a function returning the skill's full text, for use_skill."""
        out = {k: s.body for k, s in self.plugins.skills().items()}
        for c in self.connectors:
            if c.get("kind") == "skill" and c.get("enabled") and c.get("instructions"):
                out[c["name"]] = (lambda t=c["instructions"]: t)
        return out

    def skill_files(self) -> dict:
        """skill name -> its folder, for read_skill_file."""
        return {k: os.path.dirname(s.path) for k, s in self.plugins.skills().items() if s.kind == "skill"}

    def m_events_subscribe(self, sessionId=None):
        return {}            # handled by the connection (server/app.py)

    def shutdown(self) -> None:
        """Stop in dependency order: no new work, then the work in flight (sessions, their agents and background
        processes, given SHUTDOWN_GRACE_S to reach a safe point and save), then the tools and services they used,
        and the memory engine last, once nothing can still be writing to it."""
        from ..instruments.procs import kill_tree
        self._closing.set()
        self.dev.close()                                    # no new API requests
        sessions = list(self.sessions.values())
        for s in sessions:
            s.stop()
            pool = getattr(s, "pool", None)
            for rid in list(getattr(pool, "runs", {}) or {}):
                pool.stop(rid)
        deadline = time.time() + float(SHUTDOWN_GRACE_S)
        for s in sessions:
            t = getattr(s, "thread", None)
            if t is not None and t.is_alive() and t is not threading.current_thread():
                t.join(max(0.0, deadline - time.time()))
        for s in sessions:
            proc = getattr(s, "proc", None)
            for name, p in list((getattr(getattr(proc, "ctx", None), "background", None) or {}).items()):
                kill_tree(p)
            try:
                s.save()
            except Exception:
                pass
        for c in self._mcp.values():
            c.stop()
        self.remote.stop()
        self.voice.stop()
        self.runner.close()
        if getattr(self, "gpu", None) is not None:
            self.gpu.stop()
        self.engine.close()


def model_download(d: dict) -> dict:
    """A model download (store.py) as the bubble's download manager shows it."""
    state = {"error": "failed", "verifying": "running"}.get(d["state"], d["state"])
    return {"id": d["id"], "name": d["file"].split("/")[-1], "source": f"Hugging Face · {d['repo']}",
            "why": "a model for Alpha's runner", "sizeBytes": int(d.get("totalMb") or 0) * 2**20,
            "doneBytes": int(d.get("doneMb") or 0) * 2**20, "state": state, "kind": "model",
            "speedMbS": d.get("speedMbS") or 0.0, "etaS": d.get("etaS"), "note": d.get("note") or "",
            "error": d.get("error") or "", "verifying": d["state"] == "verifying", "path": d.get("path") or ""}

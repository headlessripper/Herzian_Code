"""Alpha's own model runner: it finds GGUF models on this computer, runs one of them in the bundled llama-server
(llama.cpp: CUDA, Vulkan or CPU) with the settings the person chose for it, and keeps it healthy. A model
it runs is the "llama-server (local)" cortex, so Alpha can think with it at once.

One model runs at a time: the GPU holds one model, not two. The server is a child of the backend (on Windows it
sits in a job object), so it never outlives Herzian Code. Models can also be found and downloaded from Hugging
Face, into the app's own models folder."""
from __future__ import annotations

import collections
import os
import re
import shlex
import socket
import subprocess
import sys
import threading
import time

from Core.config import setting
from Core.paths import MODELS_DIR, ROOT

from ..instruments import gguf
from .store import HTTP_TIMEOUT_S, ModelStore
from ..organs.store import load_json, save_json

EXE = setting("HERZIAN_RUN_EXE", "", "llama-server the model runner uses (empty = the bundled one, then tools/llama.cpp).")
HOST = setting("HERZIAN_RUN_HOST", "127.0.0.1", "Address the model runner serves on (keep it local).")
PORT = setting("HERZIAN_RUN_PORT", 8080, "Port the model runner serves a model on.")
CONTEXT = setting("HERZIAN_RUN_CONTEXT", 8192, "Context window (tokens) a model runs with unless its settings say otherwise.")
GPU_LAYERS = setting("HERZIAN_RUN_GPU_LAYERS", "auto", "Layers on the GPU by default: auto (fit to memory), all, or a number.")
BATCH = setting("HERZIAN_RUN_BATCH", 2048, "Logical batch size a model runs with by default.")
UBATCH = setting("HERZIAN_RUN_UBATCH", 512, "Physical batch size a model runs with by default.")
PARALLEL = setting("HERZIAN_RUN_PARALLEL", 1, "Requests a running model serves at once by default.")
LOG_LINES = setting("HERZIAN_RUN_LOG_LINES", 2000, "Lines of the model server's log the runner keeps.")
LOAD_TIMEOUT_S = setting("HERZIAN_RUN_LOAD_TIMEOUT_S", 600.0, "Seconds a model may take to load before the runner gives up.")
HEALTH_S = setting("HERZIAN_RUN_HEALTH_S", 0.5, "Seconds between health checks while a model loads or runs.")
ENGINE_FAIL_S = setting("HERZIAN_ENGINE_FAIL_S", 86400.0,
                        "Seconds an engine that failed to start a model is passed over by the automatic engine choice.")
SCAN_DEPTH = setting("HERZIAN_RUN_SCAN_DEPTH", 4, "Folder depth the runner searches for GGUF files.")
TEMPLATE_PROBE = setting("HERZIAN_RUN_TEMPLATE_PROBE", True, "Check a model's chat template with two small calls once it loads.")
LOAD_HEADROOM_MB = setting("HERZIAN_RUN_LOAD_HEADROOM_MB", 1024,
                            "Memory (MB) left free when checking that a model fits in VRAM plus free RAM before it loads.")
LOAD_CHECK = setting("HERZIAN_RUN_LOAD_CHECK", True, "Check a model before loading it: a whole GGUF, not a bundled specialist, and fits this PC's memory.")
TEMPLATE_TRIES = setting("HERZIAN_RUN_TEMPLATE_TRIES", 3, "Chat-template plans the runner tries on a model before keeping the last one.")

STATE = "runner.json"
SPLIT = re.compile(r"-(\d{5})-of-(\d{5})\.gguf$", re.I)
FLASH = ("auto", "on", "off")
LOAD = ("auto", "mmap", "mlock", "mmap+mlock", "none")
REASONING = ("model", "deepseek", "auto", "none")      # model = what the chat-template plan says for its family
BUILTIN_TEMPLATES = ("chatml", "llama3", "llama2", "mistral-v1", "mistral-v3", "mistral-v7", "gemma", "phi3", "phi4",
                     "chatglm4", "granite", "deepseek", "deepseek2", "deepseek3", "command-r", "zephyr", "vicuna")


def defaults() -> dict:
    return {"context": CONTEXT, "gpuLayers": GPU_LAYERS, "threads": 0, "batch": BATCH, "ubatch": UBATCH,
            "flashAttn": "auto", "cacheK": "f16", "cacheV": "f16", "parallel": PARALLEL, "port": PORT,
            "loadMode": "auto", "fit": True, "temperature": None, "reasoning": "model", "template": "auto",
            "vision": True, "extra": "",
            "topK": None, "topP": None, "minP": None, "repeatPenalty": None, "seed": None,
            "cpuMoe": 0, "kvOffload": True, "ropeScale": None}


def clean(s: dict) -> dict:
    """Settings as the runner accepts them: unknown keys dropped, numbers bounded, choices checked."""
    d, out = defaults(), {}
    for k, v in s.items():
        if k not in d:
            continue
        if k in ("context", "threads", "batch", "ubatch", "parallel", "port"):
            v = int(v)
            lo = {"port": 1, "parallel": 1, "threads": 0, "context": 0}.get(k, 1)
            if v < lo or (k == "port" and v > 65535):
                raise ValueError(f"{k} must be at least {lo}" + (" and at most 65535" if k == "port" else ""))
        elif k == "gpuLayers":
            v = str(v).strip().lower()
            if v not in ("auto", "all") and not v.isdigit():
                raise ValueError("gpuLayers is auto, all or a number of layers")
        elif k == "flashAttn" and v not in FLASH or k == "loadMode" and v not in LOAD or k == "reasoning" and v not in REASONING:
            raise ValueError(f"{k} must be one of {FLASH if k == 'flashAttn' else LOAD if k == 'loadMode' else REASONING}")
        elif k in ("cacheK", "cacheV") and v not in gguf.CACHE_BYTES:
            raise ValueError(f"{k} must be one of {', '.join(gguf.CACHE_BYTES)}")
        elif k in ("temperature", "topP", "minP", "repeatPenalty", "ropeScale"):
            v = None if v in (None, "") else float(v)
        elif k in ("topK", "seed"):
            v = None if v in (None, "") else int(v)
        elif k == "cpuMoe":
            v = max(0, int(v or 0))
        elif k == "kvOffload":
            v = bool(v)
        elif k in ("fit", "vision"):
            v = bool(v)
        elif k == "extra":
            v = str(v)
            shlex.split(v)
        elif k == "template":
            v = str(v or "auto").strip()
            if v not in ("auto", "embedded") and v not in BUILTIN_TEMPLATES and not (v.endswith(".jinja") and os.path.isfile(v)):
                raise ValueError("template is auto, embedded, a built-in name (" + ", ".join(BUILTIN_TEMPLATES) +
                                 ") or a .jinja file")
        out[k] = v
    return out


def command(exe: list[str], model: str, s: dict, host: str = HOST, mmproj: str | None = None, api_key: str = "",
            plan=None) -> list[str]:
    s = {**defaults(), **s}
    tmpl = plan.server_args() if plan is not None else ["--jinja"]
    if s["reasoning"] not in ("model", "auto"):          # the person's choice beats the plan's
        tmpl = [a for i, a in enumerate(tmpl) if a != "--reasoning-format" and (i == 0 or tmpl[i - 1] != "--reasoning-format")]
    cmd = [*exe, "-m", model, "--host", host, "--port", str(s["port"]), "-ngl", str(s["gpuLayers"]),
           "-b", str(s["batch"]), "-ub", str(s["ubatch"]), "-np", str(s["parallel"]), "-fa", s["flashAttn"],
           "-ctk", s["cacheK"], "-ctv", s["cacheV"], "--fit", "on" if s["fit"] else "off",
           *tmpl, "--alias", os.path.basename(model)]
    if s["context"]:
        cmd += ["-c", str(s["context"])]
    if s["threads"]:
        cmd += ["-t", str(s["threads"])]
    if s["loadMode"] != "auto":
        cmd += ["--load-mode", s["loadMode"]]
    if s["reasoning"] not in ("model", "auto"):
        cmd += ["--reasoning-format", s["reasoning"]]
    elif plan is None and s["reasoning"] == "model":
        cmd += ["--reasoning-format", "deepseek"]
    if s["temperature"] is not None:
        cmd += ["--temp", str(s["temperature"])]
    for key, flag in (("topK", "--top-k"), ("topP", "--top-p"), ("minP", "--min-p"), ("repeatPenalty", "--repeat-penalty"),
                      ("seed", "--seed")):
        if s.get(key) is not None:
            cmd += [flag, str(s[key])]
    if s.get("cpuMoe"):        # MoE expert weights of the first N layers stay in RAM: big MoE models fit small GPUs
        cmd += ["--n-cpu-moe", str(s["cpuMoe"])]
    if s.get("kvOffload") is False:
        cmd += ["--no-kv-offload"]
    if s.get("ropeScale"):
        cmd += ["--rope-scaling", "yarn", "--rope-scale", str(s["ropeScale"])]
    if mmproj and s["vision"]:
        cmd += ["--mmproj", mmproj]
    if api_key:
        cmd += ["--api-key", api_key]
    return cmd + shlex.split(s["extra"], posix=os.name != "nt")


def _bundled_exe() -> list[str]:
    """Where llama-server can be: the setting, beside the packaged backend, then the repo's tools/llama.cpp."""
    name = "llama-server.exe" if os.name == "nt" else "llama-server"
    here = os.path.dirname(sys.executable) if getattr(sys, "frozen", False) else None
    places = [EXE] if EXE else []
    if here:   # resources/sidecar/AlphaVectis/AlphaVectis.exe -> resources/llama/
        places += [os.path.join(here, "..", "..", "llama", name), os.path.join(here, "llama", name)]
    places.append(os.path.join(ROOT, "tools", "llama.cpp", name))
    return [os.path.normpath(p if os.path.isabs(p) else os.path.join(ROOT, p)) for p in places]


class _Job:
    """Windows job object that kills its processes when the backend exits, however it exits."""

    def __init__(self):
        self.h = None
        if os.name != "nt":
            return
        try:
            import ctypes
            from ctypes import wintypes
            k = ctypes.WinDLL("kernel32", use_last_error=True)
            k.CreateJobObjectW.restype = wintypes.HANDLE
            h = k.CreateJobObjectW(None, None)

            class Basic(ctypes.Structure):
                _fields_ = [("a", ctypes.c_int64), ("b", ctypes.c_int64), ("LimitFlags", wintypes.DWORD),
                            ("c", ctypes.c_size_t), ("d", ctypes.c_size_t), ("e", wintypes.DWORD),
                            ("f", ctypes.c_size_t), ("g", wintypes.DWORD), ("h", wintypes.DWORD)]

            class Ext(ctypes.Structure):
                _fields_ = [("Basic", Basic), ("Io", ctypes.c_uint64 * 6), ("p", ctypes.c_size_t),
                            ("j", ctypes.c_size_t), ("pp", ctypes.c_size_t), ("jp", ctypes.c_size_t)]

            info = Ext()
            info.Basic.LimitFlags = 0x2000          # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            if k.SetInformationJobObject(h, 9, ctypes.byref(info), ctypes.sizeof(info)):
                self.h, self.k = h, k
        except Exception:
            self.h = None

    def add(self, proc: subprocess.Popen) -> None:
        if self.h:
            try:
                self.k.AssignProcessToJobObject(self.h, int(proc._handle))
            except Exception:
                pass


class Runner:
    def __init__(self, home: str, emit=None, on_running=None, http=None, exe: list[str] | None = None, token=None):
        self.home = home
        self.installing_engines = False      # the first-run llama.cpp download is under way
        self.models_dir = os.path.join(home, "models")
        os.makedirs(self.models_dir, exist_ok=True)
        self._emit = emit or (lambda ev: None)
        self._on_running = on_running or (lambda port: None)
        self._http = http
        self._exe = exe
        self.before_load = None                       # (need_mb) -> None: the GPU broker makes room before a load
        self.state = load_json(os.path.join(home, STATE), {"folders": [], "per": {}, "last": None, "autostart": False})
        self.proc: subprocess.Popen | None = None
        self.status_ = {"state": "stopped"}
        self.log: collections.deque[str] = collections.deque(maxlen=LOG_LINES)
        self.log_n = 0
        self.store = ModelStore(self.models_dir, self._emit, token=token, client=self._http_get)
        self._lock = threading.RLock()
        self._job = _Job()
        self._meta: dict[tuple, dict] = {}
        self._version: str | None = None
        self._plans: list = []
        self._try = 0
        self._api_key = ""
        self.vision_note = ""
        from .engine_update import EngineUpdater
        self.updater = EngineUpdater(home, self._http_get, self._emit)

    # ---- state ---------------------------------------------------------------------------------------------
    def _save(self) -> None:
        save_json(os.path.join(self.home, STATE), self.state)

    def _http_get(self):
        if self._http is None:
            import httpx
            self._http = httpx.Client(timeout=HTTP_TIMEOUT_S, follow_redirects=True,
                                      headers={"User-Agent": "AlphaCode-model-runner"})
        return self._http

    # ---- engines: which llama-server runs, switching between them, keeping them current ----------------------
    def engines(self) -> dict[str, str]:
        """kind -> llama-server path for every engine on this computer (installed, bundled or set)."""
        from .engine_update import kind_of
        out = {k: v["path"] for k, v in self.updater.installed_all().items() if os.path.isfile(v["path"])}
        for k, pth in (self.state.get("engines") or {}).items():
            if k not in out and pth and os.path.isfile(pth):
                out[k] = pth
        legacy = self.state.get("engine")
        if legacy and os.path.isfile(legacy):
            out.setdefault(kind_of(os.path.dirname(legacy)), legacy)
        for p in _bundled_exe():
            if os.path.isfile(p):
                out.setdefault(kind_of(os.path.dirname(p)), p)
        return out

    def pick_engine(self, settings: dict | None = None, skip: set[str] | None = None) -> str:
        """Which engine kind to run: the person's choice when it is installed; otherwise (auto) the GPU engine this
        computer can use, unless the model runs on the CPU (GPU layers 0), the GPU engine failed recently, or it is
        not installed; then the CPU engine; then whatever exists."""
        from .engine_update import hardware
        have = self.engines()
        skip = set(skip or ())
        avail = [k for k in have if k not in skip]
        if not avail:
            return ""
        pref = str(self.state.get("enginePref") or "auto")
        if pref in avail:
            return pref
        cpu_only = settings is not None and str(settings.get("gpuLayers", "auto")) in ("0", "cpu")
        failed = self.state.get("engineFail") or {}
        recent = lambda k: time.time() - float(failed.get(k, 0)) < ENGINE_FAIL_S
        hw = hardware()
        order = ["cpu"] if cpu_only else []
        if hw.get("nvidia"):
            order += ["cuda", "vulkan"]
        if hw.get("amd"):
            order += ["rocm", "vulkan"]
        if hw.get("intel"):
            order += ["vulkan"]
        order += ["cpu", "vulkan", "cuda", "rocm"]
        good = [k for k in order if k in avail and not recent(k)]
        return good[0] if good else next(k for k in order if k in avail)

    def exe(self, kind: str | None = None) -> list[str] | None:
        if self._exe:      # absolute, so the server can run from its own folder (where its DLLs are)
            return [os.path.abspath(p) if os.path.isfile(p) else p for p in self._exe]
        if EXE:
            for p in _bundled_exe():
                if os.path.isfile(p):
                    return [p]
            return None
        have = self.engines()
        k = kind or self.pick_engine()
        return [have[k]] if k in have else None

    def engine(self) -> dict:
        from .engine_update import (KIND_LABEL, LLAMA_MIN_BUILD, build_of, default_kinds, hardware, offered_kinds,
                                    version_of)
        exe = self.exe()
        kind = self.pick_engine() if not self._exe else ""
        if exe and self._version is None:
            self._version = version_of(exe)
        hw = hardware()
        have = self.engines()
        self._versions = getattr(self, "_versions", {})
        latest = self.updater.latest
        rows = []
        running = self.status_.get("engine") if self.status_.get("state") in ("running", "loading") else ""
        for k in offered_kinds(hw):
            pth = have.get(k, "")
            if pth and pth not in self._versions:
                self._versions[pth] = version_of([pth])
            v = self._versions.get(pth, "") if pth else ""
            b = build_of(v)
            lt = latest.get(k) or {}
            rows.append({"kind": k, "label": KIND_LABEL.get(k, k), "installed": bool(pth), "path": pth, "version": v,
                         "build": b, "latest": lt.get("tag", ""), "latestBuild": lt.get("build"),
                         "updateAvailable": bool(pth and b and lt.get("build") and lt["build"] > b),
                         "default": k in default_kinds(hw), "active": k == kind, "running": k == running,
                         "failedAt": (self.state.get("engineFail") or {}).get(k)})
        b = build_of(self._version or "")
        if hw.get("nvidia"):
            gpu_note = f"{hw['nvidia']['name']} · driver supports CUDA {hw['nvidia'].get('cuda') or '?'}"
        else:
            gpu_note = ", ".join(hw.get("amd") or hw.get("intel") or []) or "no supported GPU"
        return {"found": bool(exe), "path": exe[-1] if exe else "", "version": self._version or "", "backend": kind or "cpu",
                "build": b, "minBuild": int(LLAMA_MIN_BUILD), "old": b is not None and b < int(LLAMA_MIN_BUILD),
                "update": dict(self.updater.progress), "engines": rows, "pref": str(self.state.get("enginePref") or "auto"),
                "hardware": gpu_note, "checked": self.updater.checked, "checkError": self.updater.check_error,
                "updateAvailable": any(r["updateAvailable"] for r in rows)}

    def _cuda(self) -> str | None:
        from .engine_update import hardware
        nv = hardware().get("nvidia")
        return (nv or {}).get("cuda") or None

    def check_engines(self, force: bool = False) -> dict:
        """Look for newer llama.cpp builds (network; cached). Returns engine()."""
        from .engine_update import hardware, offered_kinds
        self.updater.check(offered_kinds(hardware()), self._cuda(), force=force)
        self._versions = {}
        return self.engine()

    def set_engine_pref(self, pref: str) -> dict:
        from .engine_update import KINDS
        pref = pref if pref in KINDS else "auto"
        self.state["enginePref"] = pref
        self._save()
        self._version = None
        return self.engine()

    def update_engine(self, tag: str | None = None, kind: str | None = None) -> dict:
        """Install or update llama.cpp engines (in the background, one after another): `kind` alone, or every
        default engine that is missing and every installed one with a newer build out."""
        from .engine_update import KINDS, default_kinds, hardware
        hw = hardware()
        have = self.engines()
        if kind:
            if kind not in KINDS:
                return {"ok": False, "note": f"unknown engine {kind}"}
            kinds = [kind]
        else:
            self.updater.check(list(set(have) | set(default_kinds(hw))), self._cuda())
            kinds = [k for k in default_kinds(hw) if k not in have]
            for k in have:
                lt, cur = self.updater.latest.get(k) or {}, None
                from .engine_update import build_of, version_of
                cur = build_of(version_of([have[k]]))
                if tag or (lt.get("build") and (cur or 0) < lt["build"]):
                    kinds.append(k)
            if not kinds:
                return {"ok": True, "started": False, "note": "llama.cpp is up to date", "kinds": []}
        if getattr(self, "_engine_job", None) is not None and self._engine_job.is_alive():
            return {"ok": False, "note": "an engine update is already running"}

        def go():
            for k in kinds:
                r = self.updater.install(k, tag, self._cuda() if k == "cuda" else None)
                if not r.get("ok"):
                    self._add_log(f"[runner] {k} engine: {r.get('note')}")
                    continue
                eng = dict(self.state.get("engines") or {})
                eng[k] = r["path"]
                self.state["engines"] = eng
                (self.state.get("engineFail") or {}).pop(k, None)
                self._save()
                self._version, self._versions = None, {}
                if not r.get("already"):
                    self._add_log(f"[runner] llama.cpp {r.get('tag')} ({k}) installed: {r['path']}")
                    in_use = {self.status_.get("enginePath", "")} | set(getattr(self, "busy_exes", lambda: set())())
                    self.updater.remove_old(k, in_use)
                cb = getattr(self, "on_engine", None)
                if cb is not None:
                    try:
                        cb(r["path"])
                    except Exception as e:
                        self._add_log(f"[runner] after the engine update: {e}")
        self._engine_job = threading.Thread(target=go, daemon=True, name="engine-update")
        self._engine_job.start()
        return {"ok": True, "started": True, "kinds": kinds, "backend": kinds[0]}

    def ensure_engines(self) -> None:
        """At start: install the default engines that are missing (HERZIAN_LLAMA_AUTO_INSTALL), then keep checking
        for newer builds every HERZIAN_LLAMA_CHECK_S."""
        from .engine_update import LLAMA_AUTO_INSTALL, LLAMA_CHECK_S, default_kinds, hardware
        if self._exe or EXE or os.environ.get("PYTEST_CURRENT_TEST"):
            return

        def loop():
            hw = hardware()
            missing = [k for k in default_kinds(hw) if k not in self.engines()]
            if missing and LLAMA_AUTO_INSTALL:
                self._add_log(f"[runner] installing the llama.cpp engines this computer needs: {', '.join(missing)}")
                self.installing_engines = True          # specialists wait for it instead of failing (Backend._specialist_loading)
                try:
                    self.update_engine(kind=None)
                finally:
                    self.installing_engines = False
            while True:
                try:
                    self.check_engines(force=True)
                    self._emit({"type": "models.engine", "progress": dict(self.updater.progress)})
                except Exception:
                    pass
                time.sleep(max(600.0, float(LLAMA_CHECK_S)))
        threading.Thread(target=loop, daemon=True, name="engine-check").start()

    # ---- folders and models --------------------------------------------------------------------------------
    def builtin_folders(self) -> list[str]:
        home = os.path.expanduser("~")
        repo = [] if getattr(sys, "frozen", False) else [MODELS_DIR]    # the packaged app has no repo models/ folder
        out = [self.models_dir, *repo, os.path.join(home, ".lmstudio", "models"),
               os.path.join(home, ".cache", "lm-studio", "models")]
        seen, keep = set(), []
        for p in out:
            n = os.path.normcase(os.path.abspath(p))
            if n not in seen:
                seen.add(n)
                keep.append(p)
        return keep

    def folders(self) -> list[dict]:
        return ([{"path": p, "builtin": True, "exists": os.path.isdir(p), "own": p == self.models_dir}
                 for p in self.builtin_folders()] +
                [{"path": p, "builtin": False, "exists": os.path.isdir(p), "own": False} for p in self.state["folders"]])

    def folder(self, path: str, add: bool) -> list[dict]:
        path = os.path.abspath(os.path.expanduser(path))
        if add:
            if not os.path.isdir(path):
                raise ValueError(f"no folder {path}")
            if path not in self.state["folders"]:
                self.state["folders"].append(path)
        else:
            self.state["folders"] = [f for f in self.state["folders"] if os.path.normcase(f) != os.path.normcase(path)]
        self._save()
        return self.folders()

    def _gguf_files(self, root: str) -> list[str]:
        out = []
        base = root.rstrip("\\/").count(os.sep)
        for d, dirs, files in os.walk(root):
            if d.count(os.sep) - base >= SCAN_DEPTH:
                dirs[:] = []
            dirs[:] = [x for x in dirs if not x.startswith(".") or x in (".lmstudio",)]
            out += [os.path.join(d, f) for f in files if f.lower().endswith(".gguf")]
        return out

    def meta(self, path: str) -> dict:
        st = os.stat(path)
        key = (path, st.st_mtime, st.st_size)
        if key not in self._meta:
            self._meta[key] = gguf.read(path)
        return self._meta[key]

    @staticmethod
    def hidden(path: str) -> bool:
        """The bundled specialist and embedding models: they run on their own servers from boot, never as the cortex,
        so they stay off the model list."""
        from ..models.bundled import FIRST_RUN
        name = os.path.basename(path).lower()
        return name in {p.file.lower() for p in FIRST_RUN} or os.path.basename(os.path.dirname(path)).lower() == "cactus"

    def preflight(self, path: str, s: dict) -> list[str]:
        """Why a model should not load, if anything: checked before the running model is stopped, so a bad pick never
        leaves the person with nothing running. [] when it is safe to load."""
        if not os.path.isfile(path):
            return [f"there is no model file at {path}"]
        if path.lower().endswith(".part") or os.path.isfile(path + ".part"):
            return ["this model is still downloading"]
        if self.hidden(path):
            return ["this is one of Herzian's built-in specialist models; it already runs on its own and cannot be the cortex"]
        m = self.meta(path)
        if not m:
            return ["this file is not a readable GGUF model (it may be damaged or only partly downloaded)"]
        if "embed" in str(m.get("general.name", "")).lower() or m.get("pooling_type"):
            return ["this is an embedding model: it turns text into vectors and cannot chat or use tools"]
        if not LOAD_CHECK:
            return []
        out = []
        need = self.estimate(path, s)["totalMb"]
        from . import sysinfo
        try:
            mem = sysinfo.memory()
            free_ram = max(0, int(mem.get("totalMb", 0)) - int(mem.get("usedMb", 0)))
        except Exception:
            free_ram = 0
        try:
            vram = sum(max(0, g["vramMb"] - g["usedMb"]) for g in sysinfo.gpus())
        except Exception:
            vram = 0
        held = 0                                      # what the running model holds comes free when it stops
        cur = self.status()
        if cur.get("state") in ("running", "loading") and cur.get("model") and os.path.isfile(cur["model"]):
            try:
                held = self.estimate(cur["model"])["totalMb"]
            except Exception:
                held = 0
        room = held + free_ram + (vram if str(s.get("gpuLayers", "auto")) not in ("0", "cpu") else 0) - int(LOAD_HEADROOM_MB)
        if free_ram and need > room:
            out.append(f"it needs about {need:,} MB but this PC has about {max(0, room):,} MB free (RAM plus GPU); "
                       "lower its context length or close other programs")
        return out

    def models(self) -> list[dict]:
        out, seen = [], set()
        for f in self.folders():
            if not f["exists"]:
                continue
            files = self._gguf_files(f["path"])
            for p in files:
                n = os.path.normcase(os.path.abspath(p))
                name = os.path.basename(p)
                split = SPLIT.search(name)
                if n in seen or "mmproj" in name.lower() or (split and split.group(1) != "00001") or self.hidden(p):
                    continue
                seen.add(n)
                try:
                    size = os.path.getsize(p)
                    if split:     # a model in parts: count every part
                        stem = name[:split.start()]
                        size = sum(os.path.getsize(q) for q in files
                                   if os.path.basename(q).startswith(stem) and SPLIT.search(os.path.basename(q)))
                    m = self.meta(p)
                except OSError:
                    continue
                from ..models.multimodal import looks_vision, pair
                mmproj = pair(p)
                out.append({"path": p, "file": name, "name": m.get("general.name") or m.get("general.basename") or name[:-5],
                            "folder": f["path"], "sizeMb": size // 2**20, "arch": m.get("general.architecture", ""),
                            "params": m.get("general.size_label", ""), "quant": gguf.quant(name, m),
                            "layers": m.get("block_count", 0), "trainedContext": m.get("context_length", 0),
                            "experts": m.get("expert_count", 0), "vision": bool(mmproj), "mmproj": mmproj or "",
                            "visionMissing": not mmproj and looks_vision(p), "own": f["own"],
                            "kvMbPer1k": gguf.kv_mb(m, 1024), "settings": self.settings(p)})
        return sorted(out, key=lambda x: x["name"].lower())

    def settings(self, path: str) -> dict:
        return {**defaults(), **self.state["per"].get(path, {})}

    def save_settings(self, path: str, patch: dict) -> dict:
        with self._lock:
            self.state["per"][path] = {**self.state["per"].get(path, {}), **clean(patch)}
            self._save()
        return self.settings(path)

    def reset_settings(self, path: str) -> dict:
        self.state["per"].pop(path, None)
        self._save()
        return self.settings(path)

    def estimate(self, path: str, s: dict | None = None) -> dict:
        """Memory a run needs: the weights plus the KV cache at the chosen context."""
        s = {**self.settings(path), **(s or {})}
        m = self.meta(path)
        weights = os.path.getsize(path) // 2**20
        ctx = s["context"] or m.get("context_length", 0)
        kv = gguf.kv_mb(m, ctx, s["cacheK"], s["cacheV"])
        return {"weightsMb": weights, "kvMb": kv, "totalMb": weights + kv + 300 + s["ubatch"] // 2}

    # ---- run -----------------------------------------------------------------------------------------------
    def status(self) -> dict:
        st = dict(self.status_)
        if self.proc is not None:
            st["pid"] = self.proc.pid
        st["autostart"] = bool(self.state.get("autostart"))
        st["last"] = self.state.get("last")
        return st

    def _set(self, **st) -> None:
        self.status_ = st
        self._emit({"type": "models.status", "status": self.status()})

    def _port_busy(self, host: str, port: int) -> bool:
        with socket.socket() as s:
            s.settimeout(0.3)
            return s.connect_ex((host if host != "0.0.0.0" else "127.0.0.1", port)) == 0

    # ---- chat templates (instruments/templates.py) -------------------------------------------------------------
    def template_plans(self, path: str, s: dict) -> list:
        """Plans for this model, best first: the one that passed before, then by what the file says about itself.
        A template chosen in the model's settings is used as it is."""
        from ..instruments import templates as T
        from ..instruments.cortex import REASONING_EFFORT
        fp, _ = T.from_gguf(path)
        choice = str(s.get("template") or "auto")
        if choice == "auto":
            return T.BOOK.choose(T.model_key(path), fp, REASONING_EFFORT)
        fam = T.BY_NAME.get(fp.family, T.UNKNOWN)
        src, name = (("embedded", "") if choice == "embedded" else ("file", choice) if choice.endswith(".jinja")
                     else ("builtin", choice))
        mode = "native" if src == "file" or (src == "embedded" and fp.tools) else "prompted"
        return [T.TemplatePlan(fam.name, src, name, mode, fam.reasoning, dict(fam.think_off), "chosen in the model's settings")]

    def _probe(self, path: str, port: int, plan) -> dict | None:
        if not TEMPLATE_PROBE or plan is None:
            return None
        from ..instruments import templates as T
        from ..instruments.cortex import OpenAICortex
        try:
            cx = OpenAICortex(f"http://127.0.0.1:{port}", self._api_key, local_kwargs=True, timeout=120.0)
        except Exception:
            return None
        cx.template_key = T.model_key(path)
        res = T.probe(cx, plan)
        T.BOOK.record(cx.template_key, plan, res)
        self._add_log(f"[runner] chat template {plan.key()} ({plan.family}): " +
                      ("passed" if res.get("ok") else "inconclusive" if res.get("ok") is None else
                       "failed" + (f", leaked {res['leak']}" if res.get("leak") else "") +
                       ("" if res.get("tool") else ", no valid tool call")))
        return res

    def start(self, path: str, overrides: dict | None = None, api_key: str = "", _plans: list | None = None,
              _try: int = 0, _skip: set | None = None) -> dict:
        if not os.path.isfile(path):
            raise ValueError(f"no model file {path}")
        kind = "" if (self._exe or EXE) else self.pick_engine(self.settings(path) if not overrides else
                                                                {**self.settings(path), **overrides}, _skip)
        exe = self.exe(kind or None)
        if not exe:
            raise ValueError("llama.cpp is not installed yet: Models > Runtime > Download llama.cpp")
        self._engine_kind, self._engine_skip = kind, set(_skip or ())
        if not os.path.isfile(path):
            raise ValueError(f"no model file {path}")
        if overrides:
            self.save_settings(path, overrides)
        s = self.settings(path)
        if self.before_load is not None and not _try and str(s.get("gpuLayers", "auto")) not in ("0", "cpu"):
            try:                                      # the GPU broker moves helpers off the GPU for the cortex
                self.before_load(int(self.estimate(path, s)["totalMb"]))
            except Exception as e:
                self._add_log(f"[runner] could not make GPU room: {e}")
        problems = self.preflight(path, s)
        if problems:                                  # nothing is stopped: the model that runs now keeps running
            raise ValueError("Not loading this model: " + "; ".join(problems) + ".")
        self.stop()
        if self._port_busy(HOST, s["port"]):
            raise ValueError(f"port {s['port']} is already in use by another program; pick another port in this model's settings")
        from ..models.multimodal import MMPROJ_AUTOFETCH, looks_vision, pair
        mmproj = s.get("mmproj") if s.get("mmproj") and os.path.isfile(str(s.get("mmproj"))) else pair(path)
        if mmproj:
            self._add_log(f"[runner] image encoder: {os.path.basename(mmproj)}")
        elif s["vision"] and MMPROJ_AUTOFETCH and looks_vision(path):
            threading.Thread(target=self.acquire_projector, args=(path,), daemon=True, name="runner-mmproj").start()
        try:
            plans = _plans if _plans else self.template_plans(path, s)
        except Exception as e:                       # a template plan never stops a model from starting
            self._add_log(f"[runner] no chat-template plan: {e}")
            plans = []
        plan = plans[0] if plans else None
        self._plans, self._try, self._api_key = plans, _try, api_key
        cmd = command(exe, path, s, HOST, mmproj, api_key, plan)
        from .engine_update import features, supported
        cmd, dropped = supported(cmd, features(exe))       # an older build: never a flag it would reject
        if dropped:
            self._add_log("[runner] this llama.cpp build does not take: " + ", ".join(dropped) + " (update the engine for them)")
        with self._lock:
            self.log.clear()
            self._add_log("$ " + " ".join("<key>" if i and cmd[i - 1] == "--api-key" else c for i, c in enumerate(cmd)))
            self.proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                         text=True, encoding="utf-8", errors="replace", bufsize=1,
                                         cwd=os.path.dirname(exe[-1]) if os.path.isabs(exe[-1]) else None,
                                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            self._job.add(self.proc)
            self.state["last"] = path
            self._save()
            proc = self.proc
        self._set(state="loading", model=path, name=os.path.basename(path), port=s["port"], since=time.time(),
                  mmproj=mmproj or "", vision=None, engine=kind, enginePath=exe[-1],
                  url=f"http://127.0.0.1:{s['port']}", settings=s, progress=0.0,
                  template=plan.to_dict() if plan else None, templateTry=_try + 1)
        threading.Thread(target=self._read, args=(proc,), daemon=True, name="runner-log").start()
        threading.Thread(target=self._watch, args=(proc, s["port"]), daemon=True, name="runner-health").start()
        return self.status()

    def _add_log(self, line: str) -> None:
        self.log.append(line)
        self.log_n += 1

    def _read(self, proc: subprocess.Popen) -> None:
        for line in proc.stdout:
            line = line.rstrip("\r\n")
            with self._lock:
                self._add_log(line)
            if proc is self.proc and self.status_.get("state") == "loading" and "load_tensors" in line:
                self.status_["progress"] = min(0.9, self.status_.get("progress", 0) + 0.15)

    def _watch(self, proc: subprocess.Popen, port: int) -> None:
        import httpx
        url, t0 = f"http://127.0.0.1:{port}/health", time.time()
        while proc is self.proc:
            code = proc.poll()
            if code is not None:
                kind = getattr(self, "_engine_kind", "")
                if self.status_.get("state") == "loading" and kind and self._switch_engine(kind, code):
                    return
                if self.status_.get("state") != "stopping":
                    tail = [l for l in list(self.log)[-40:] if re.search(r"(?i)error|failed|out of memory|unable", l)]
                    self._set(state="error", model=self.status_.get("model"), name=self.status_.get("name"),
                              error=(tail[-1] if tail else f"llama-server exited (code {code})"), code=code)
                with self._lock:
                    if proc is self.proc:
                        self.proc = None
                return
            try:
                ok = httpx.get(url, timeout=2).status_code == 200
            except Exception:
                ok = False
            st = self.status_.get("state")
            if ok and st == "loading":
                plan = self._plans[0] if self._plans else None
                res = self._probe(self.status_.get("model") or "", port, plan)
                if proc is not self.proc:
                    return
                if res is not None and res.get("ok") is False and len(self._plans) > 1                         and self._try + 1 < int(TEMPLATE_TRIES):
                    nxt = self._plans[1:]
                    self._add_log(f"[runner] trying the next chat template: {nxt[0].key()} ({nxt[0].reason})")
                    threading.Thread(target=self._retry, args=(self.status_.get("model"), nxt, self._try + 1),
                                     daemon=True, name="runner-retemplate").start()
                    return
                self._set(**{**self.status_, "state": "running", "progress": 1.0, "ready": time.time(),
                             "templateCheck": res})
                if (self.state.get("engineFail") or {}).pop(getattr(self, "_engine_kind", ""), None) is not None:
                    self._save()
                if self.status_.get("mmproj"):
                    threading.Thread(target=self._check_vision, args=(port,), daemon=True, name="runner-vision").start()
                self._on_running(port)
            elif st == "loading" and time.time() - t0 > LOAD_TIMEOUT_S:
                self._add_log(f"[runner] the model did not load within {LOAD_TIMEOUT_S:.0f}s")
                self.stop()
                self._set(state="error", model=self.status_.get("model"), error="the model took too long to load")
                return
            time.sleep(HEALTH_S)

    def _switch_engine(self, kind: str, code: int) -> bool:
        """The model's llama-server exited while loading. When the log points at the engine (CUDA/driver/Vulkan/
        missing DLL) rather than the model or memory, mark that engine failed and load with the next one."""
        text = "\n".join(list(self.log)[-60:])
        engine_fault = re.search(r"(?i)cuda|cublas|ggml_cuda|no cuda-capable|driver|vulkan|hip|rocm|\.dll|"
                                 r"illegal instruction|0xc0000135|0xc000001d|backend", text) \
            and not re.search(r"(?i)out of memory|failed to allocate|unknown model architecture|failed to load model", text)
        if not engine_fault and code not in (3221225781, 3221225501, -1073741515, -1073741795):
            return False
        skip = set(getattr(self, "_engine_skip", set())) | {kind}
        nxt = self.pick_engine(self.settings(self.status_.get("model") or ""), skip)
        if not nxt or nxt in skip:
            return False
        fails = dict(self.state.get("engineFail") or {})
        fails[kind] = time.time()
        self.state["engineFail"] = fails
        self._save()
        self._add_log(f"[runner] the {kind} engine failed to start this model (exit {code}); switching to the {nxt} engine")
        with self._lock:
            self.proc = None
        model = self.status_.get("model") or ""
        threading.Thread(target=self._start_quiet, args=(model, skip), daemon=True, name="runner-switch").start()
        return True

    def _start_quiet(self, model: str, skip: set) -> None:
        try:
            self.start(model, api_key=self._api_key, _plans=list(self._plans or []), _try=self._try, _skip=skip)
        except ValueError as e:
            self._set(state="error", model=model, error=str(e))

    # ---- vision: the right image encoder, fetched when missing, proven with one image -------------------------
    def _check_vision(self, port: int) -> None:
        """Send one small image: the model sees (vision True) or the encoder does not work (False, with why)."""
        from ..models.multimodal import smoke_test
        ok, said = smoke_test(f"http://127.0.0.1:{port}", self._api_key)
        self._add_log(f"[runner] vision check: {'passed' if ok else 'failed'} ({said[:120]})")
        if self.status_.get("state") == "running":
            self._set(**{**self.status_, "vision": ok, "visionCheck": said[:300]})

    def acquire_projector(self, path: str) -> dict:
        """A vision model loaded without its image encoder: download the mmproj its Hugging Face repo ships, then
        restart the model with it. Returns what happened."""
        from ..models.multimodal import choose_remote, pair, repo_of
        if pair(path):
            return {"ok": True, "note": "already paired"}
        repo = repo_of(path, self.models_dir)
        if not repo:
            msg = "no image encoder beside this model and it was not downloaded here, so its repo is unknown; add its mmproj file to its folder"
            self._add_log("[runner] " + msg)
            self.vision_note = msg
            return {"ok": False, "note": msg}
        try:
            pick = choose_remote(self.store.files(repo), path)
        except Exception as e:
            self._add_log(f"[runner] could not list {repo}: {e}")
            return {"ok": False, "note": str(e)}
        if pick is None:
            msg = f"{repo} ships no image encoder (mmproj); this model cannot see images"
            self._add_log("[runner] " + msg)
            self.vision_note = msg
            return {"ok": False, "note": msg}
        self._add_log(f"[runner] fetching the image encoder {pick['file']} from {repo}")
        d = self.store.download(repo, pick["file"])
        t0 = time.time()
        while time.time() - t0 < 6 * 3600:
            cur = self.store.downloads.get(d["id"]) or {}
            if cur.get("state") in ("done", "failed", "cancelled", "error", "paused"):
                break
            time.sleep(2)
        got = pair(path)
        if not got:
            return {"ok": False, "note": f"the encoder download ended {cur.get('state', '?')}: {cur.get('error', '')}"}
        self._add_log(f"[runner] image encoder ready: {os.path.basename(got)}; restarting the model with it")
        if self.status_.get("model") == path and self.status_.get("state") in ("running", "loading"):
            threading.Thread(target=self._retry, args=(path, list(self._plans or []), 0), daemon=True).start()
        return {"ok": True, "note": got}

    def _retry(self, path: str, plans: list, n: int) -> None:
        port = int(self.settings(path)["port"])
        self.stop()
        t0 = time.time()
        while self._port_busy(HOST, port) and time.time() - t0 < 15:     # the old server lets go of the port
            time.sleep(0.25)
        try:
            self.start(path, api_key=self._api_key, _plans=plans, _try=n, _skip=getattr(self, "_engine_skip", None))
        except ValueError as e:
            self._set(state="error", model=path, error=str(e))

    def stop(self) -> dict:
        with self._lock:
            proc, self.proc = self.proc, None
        if proc is not None and proc.poll() is None:
            self.status_["state"] = "stopping"
            proc.terminate()
            try:
                proc.wait(10)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(5)
            self._add_log("[runner] stopped")
        if proc is not None or self.status_.get("state") not in ("stopped", "error"):
            self._set(state="stopped")
        return self.status()

    def logs(self, since: int = 0) -> dict:
        with self._lock:
            lines = list(self.log)
            first = self.log_n - len(lines)
        start = max(0, since - first)
        return {"lines": lines[start:], "next": self.log_n}

    def autostart(self, on: bool | None = None) -> dict:
        if on is not None:
            self.state["autostart"] = bool(on)
            self._save()
        return {"autostart": bool(self.state.get("autostart")), "last": self.state.get("last")}

    def boot(self) -> None:
        """Start the last model when the person asked for that."""
        last = self.state.get("last")
        if self.state.get("autostart") and last and os.path.isfile(last) and self.exe():
            try:
                self.start(last)
            except ValueError as e:
                self._set(state="error", model=last, error=str(e))

    # ---- Hugging Face (store.py) ----------------------------------------------------------------------------
    @property
    def downloads(self) -> dict[str, dict]:
        return self.store.downloads

    def search(self, query: str = "", sort: str = "downloads", vision: bool = False, author: str = "") -> list[dict]:
        return self.store.search(query, sort, vision, author)

    def card(self, repo: str) -> dict:
        return self.store.card(repo)

    def files(self, repo: str, vram_mb: int = 0) -> list[dict]:
        return self.store.files(repo, vram_mb)

    def download(self, repo: str, file: str) -> dict:
        return self.store.download(repo, file)

    def cancel(self, id: str) -> dict:
        return self.store.cancel(id)

    def pause(self, id: str) -> dict:
        return self.store.pause(id)

    def resume(self, id: str) -> dict:
        return self.store.resume(id)

    def delete(self, path: str) -> None:
        """Delete a model the runner downloaded (only files inside its own models folder)."""
        full = os.path.abspath(path)
        own = os.path.abspath(self.models_dir)
        if os.path.commonpath([full, own]) != own or not full.lower().endswith(".gguf"):
            raise ValueError("only models Herzian Code downloaded can be deleted here; remove the folder instead")
        if self.status_.get("model") == path:
            self.stop()
        m = SPLIT.search(os.path.basename(full))
        d = os.path.dirname(full)
        victims = [os.path.join(d, x) for x in os.listdir(d) if m and x.startswith(os.path.basename(full)[:m.start()])
                   and SPLIT.search(x)] if m else [full]
        for v in victims:
            os.remove(v)
        self.state["per"].pop(path, None)
        self._save()

    def close(self) -> None:
        self.store.close()
        self.stop()

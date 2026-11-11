"""Alpha's own model runner: it finds GGUF models on this computer, runs one of them in the bundled llama-server
(llama.cpp: CUDA, Vulkan or CPU) with the settings the person chose for it, and keeps it healthy. A model
it runs is the "llama-server (local)" cortex, so Alpha can think with it at once.

One model runs at a time: the GPU holds one model, not two. The server is a child of the backend (on Windows it
sits in a job object), so it never outlives Alpha Code. Models can also be found and downloaded from Hugging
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
import uuid

from Core.config import setting
from Core.paths import MODELS_DIR, ROOT

from ..instruments import gguf
from ..organs.store import load_json, save_json

EXE = setting("ALPHA_AC_RUN_EXE", "", "llama-server the model runner uses (empty = the bundled one, then tools/llama.cpp).")
HOST = setting("ALPHA_AC_RUN_HOST", "127.0.0.1", "Address the model runner serves on (keep it local).")
PORT = setting("ALPHA_AC_RUN_PORT", 8080, "Port the model runner serves a model on.")
CONTEXT = setting("ALPHA_AC_RUN_CONTEXT", 8192, "Context window (tokens) a model runs with unless its settings say otherwise.")
GPU_LAYERS = setting("ALPHA_AC_RUN_GPU_LAYERS", "auto", "Layers on the GPU by default: auto (fit to memory), all, or a number.")
BATCH = setting("ALPHA_AC_RUN_BATCH", 2048, "Logical batch size a model runs with by default.")
UBATCH = setting("ALPHA_AC_RUN_UBATCH", 512, "Physical batch size a model runs with by default.")
PARALLEL = setting("ALPHA_AC_RUN_PARALLEL", 1, "Requests a running model serves at once by default.")
LOG_LINES = setting("ALPHA_AC_RUN_LOG_LINES", 2000, "Lines of the model server's log the runner keeps.")
LOAD_TIMEOUT_S = setting("ALPHA_AC_RUN_LOAD_TIMEOUT_S", 600.0, "Seconds a model may take to load before the runner gives up.")
HEALTH_S = setting("ALPHA_AC_RUN_HEALTH_S", 0.5, "Seconds between health checks while a model loads or runs.")
SCAN_DEPTH = setting("ALPHA_AC_RUN_SCAN_DEPTH", 4, "Folder depth the runner searches for GGUF files.")
HF_URL = setting("ALPHA_AC_HF_URL", "https://huggingface.co", "Hugging Face, where the runner finds and downloads models.")
HF_LIMIT = setting("ALPHA_AC_HF_LIMIT", 24, "Models a Hugging Face search returns.")
HTTP_TIMEOUT_S = setting("ALPHA_AC_RUN_HTTP_TIMEOUT_S", 20.0, "Seconds the runner waits on Hugging Face.")
CHUNK = setting("ALPHA_AC_RUN_DOWNLOAD_CHUNK", 1 << 20, "Bytes per read when downloading a model.")

STATE = "runner.json"
SPLIT = re.compile(r"-(\d{5})-of-(\d{5})\.gguf$", re.I)
FLASH = ("auto", "on", "off")
LOAD = ("auto", "mmap", "mlock", "mmap+mlock", "none")
REASONING = ("deepseek", "auto", "none")


def defaults() -> dict:
    return {"context": CONTEXT, "gpuLayers": GPU_LAYERS, "threads": 0, "batch": BATCH, "ubatch": UBATCH,
            "flashAttn": "auto", "cacheK": "f16", "cacheV": "f16", "parallel": PARALLEL, "port": PORT,
            "loadMode": "auto", "fit": True, "temperature": None, "reasoning": "deepseek", "vision": True, "extra": ""}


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
        elif k == "temperature":
            v = None if v in (None, "") else float(v)
        elif k in ("fit", "vision"):
            v = bool(v)
        elif k == "extra":
            v = str(v)
            shlex.split(v)
        out[k] = v
    return out


def command(exe: list[str], model: str, s: dict, host: str = HOST, mmproj: str | None = None, api_key: str = "") -> list[str]:
    s = {**defaults(), **s}
    cmd = [*exe, "-m", model, "--host", host, "--port", str(s["port"]), "-ngl", str(s["gpuLayers"]),
           "-b", str(s["batch"]), "-ub", str(s["ubatch"]), "-np", str(s["parallel"]), "-fa", s["flashAttn"],
           "-ctk", s["cacheK"], "-ctv", s["cacheV"], "--fit", "on" if s["fit"] else "off",
           "--jinja", "--alias", os.path.basename(model)]
    if s["context"]:
        cmd += ["-c", str(s["context"])]
    if s["threads"]:
        cmd += ["-t", str(s["threads"])]
    if s["loadMode"] != "auto":
        cmd += ["--load-mode", s["loadMode"]]
    if s["reasoning"] != "auto":
        cmd += ["--reasoning-format", s["reasoning"]]
    if s["temperature"] is not None:
        cmd += ["--temp", str(s["temperature"])]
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
    if here:   # resources/sidecar/alpha-sidecar/alpha-sidecar.exe -> resources/llama/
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
    def __init__(self, home: str, emit=None, on_running=None, http=None, exe: list[str] | None = None):
        self.home = home
        self.models_dir = os.path.join(home, "models")
        os.makedirs(self.models_dir, exist_ok=True)
        self._emit = emit or (lambda ev: None)
        self._on_running = on_running or (lambda port: None)
        self._http = http
        self._exe = exe
        self.state = load_json(os.path.join(home, STATE), {"folders": [], "per": {}, "last": None, "autostart": False})
        self.proc: subprocess.Popen | None = None
        self.status_ = {"state": "stopped"}
        self.log: collections.deque[str] = collections.deque(maxlen=LOG_LINES)
        self.log_n = 0
        self.downloads: dict[str, dict] = {}
        self._lock = threading.RLock()
        self._job = _Job()
        self._meta: dict[tuple, dict] = {}
        self._version: str | None = None

    # ---- state ---------------------------------------------------------------------------------------------
    def _save(self) -> None:
        save_json(os.path.join(self.home, STATE), self.state)

    def _http_get(self):
        if self._http is None:
            import httpx
            self._http = httpx.Client(timeout=HTTP_TIMEOUT_S, follow_redirects=True,
                                      headers={"User-Agent": "AlphaCode-model-runner"})
        return self._http

    def exe(self) -> list[str] | None:
        if self._exe:      # absolute, so the server can run from its own folder (where its DLLs are)
            return [os.path.abspath(p) if os.path.isfile(p) else p for p in self._exe]
        for p in _bundled_exe():
            if os.path.isfile(p):
                return [p]
        return None

    def engine(self) -> dict:
        exe = self.exe()
        if exe and self._version is None:
            try:
                r = subprocess.run([*exe, "--version"], capture_output=True, text=True, timeout=15,
                                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                m = re.search(r"version:\s*(.+)", (r.stdout or "") + (r.stderr or ""))
                self._version = m.group(1).strip() if m else ""
            except (OSError, subprocess.SubprocessError):
                self._version = ""
        folder = os.path.dirname(exe[-1]) if exe else ""
        gpu = "cuda" if folder and os.path.exists(os.path.join(folder, "ggml-cuda.dll")) else \
              "vulkan" if folder and os.path.exists(os.path.join(folder, "ggml-vulkan.dll")) else "cpu"
        return {"found": bool(exe), "path": exe[-1] if exe else "", "version": self._version or "", "backend": gpu}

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
                if n in seen or "mmproj" in name.lower() or (split and split.group(1) != "00001"):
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
                d = os.path.dirname(p)
                mmproj = next((os.path.join(d, x) for x in os.listdir(d) if "mmproj" in x.lower() and x.lower().endswith(".gguf")), None)
                out.append({"path": p, "file": name, "name": m.get("general.name") or m.get("general.basename") or name[:-5],
                            "folder": f["path"], "sizeMb": size // 2**20, "arch": m.get("general.architecture", ""),
                            "params": m.get("general.size_label", ""), "quant": gguf.quant(name, m),
                            "layers": m.get("block_count", 0), "trainedContext": m.get("context_length", 0),
                            "experts": m.get("expert_count", 0), "vision": bool(mmproj), "own": f["own"],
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

    def start(self, path: str, overrides: dict | None = None, api_key: str = "") -> dict:
        exe = self.exe()
        if not exe:
            raise ValueError("llama-server is not installed with this copy of Alpha Code")
        if not os.path.isfile(path):
            raise ValueError(f"no model file {path}")
        if overrides:
            self.save_settings(path, overrides)
        self.stop()
        s = self.settings(path)
        if self._port_busy(HOST, s["port"]):
            raise ValueError(f"port {s['port']} is already in use by another program; pick another port in this model's settings")
        d = os.path.dirname(path)
        mmproj = next((os.path.join(d, x) for x in os.listdir(d) if "mmproj" in x.lower() and x.lower().endswith(".gguf")), None)
        cmd = command(exe, path, s, HOST, mmproj, api_key)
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
                  url=f"http://127.0.0.1:{s['port']}", settings=s, progress=0.0)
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
                self._set(**{**self.status_, "state": "running", "progress": 1.0, "ready": time.time()})
                self._on_running(port)
            elif st == "loading" and time.time() - t0 > LOAD_TIMEOUT_S:
                self._add_log(f"[runner] the model did not load within {LOAD_TIMEOUT_S:.0f}s")
                self.stop()
                self._set(state="error", model=self.status_.get("model"), error="the model took too long to load")
                return
            time.sleep(HEALTH_S)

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

    # ---- Hugging Face --------------------------------------------------------------------------------------
    def search(self, query: str) -> list[dict]:
        r = self._http_get().get(f"{HF_URL}/api/models", params={"search": query, "filter": "gguf", "sort": "downloads",
                                                                 "direction": "-1", "limit": HF_LIMIT})
        r.raise_for_status()
        return [{"repo": m.get("id") or m.get("modelId"), "downloads": m.get("downloads", 0), "likes": m.get("likes", 0),
                 "updated": m.get("lastModified", "")} for m in r.json()]

    def files(self, repo: str) -> list[dict]:
        if not re.fullmatch(r"[\w.-]+/[\w.-]+", repo):
            raise ValueError("a Hugging Face repo is owner/name")
        r = self._http_get().get(f"{HF_URL}/api/models/{repo}/tree/main", params={"recursive": "true"})
        r.raise_for_status()
        out, parts = [], collections.defaultdict(list)
        for f in r.json():
            p = f.get("path", "")
            if f.get("type") != "file" or not p.lower().endswith(".gguf"):
                continue
            size = (f.get("lfs") or {}).get("size") or f.get("size", 0)
            m = SPLIT.search(p)
            if m:
                parts[p[:m.start()]].append((p, size))
                continue
            out.append({"file": p, "sizeMb": size // 2**20, "parts": [p], "quant": gguf.quant(p, {}),
                        "mmproj": "mmproj" in p.lower()})
        for stem, ps in parts.items():
            ps.sort()
            out.append({"file": ps[0][0], "sizeMb": sum(s for _, s in ps) // 2**20, "parts": [p for p, _ in ps],
                        "quant": gguf.quant(stem + ".gguf", {}), "mmproj": False})
        return sorted(out, key=lambda x: (x["mmproj"], x["sizeMb"]))

    def download(self, repo: str, file: str) -> dict:
        found = next((f for f in self.files(repo) if f["file"] == file), None)
        if found is None:
            raise ValueError(f"{repo} has no file {file}")
        dest = os.path.join(self.models_dir, *repo.split("/"))
        d = {"id": uuid.uuid4().hex[:10], "repo": repo, "file": file, "parts": found["parts"], "dest": dest,
             "totalMb": found["sizeMb"], "doneMb": 0, "state": "running", "error": ""}
        self.downloads[d["id"]] = d
        threading.Thread(target=self._fetch, args=(d,), daemon=True, name="runner-download").start()
        self._emit({"type": "models.download", "download": dict(d)})
        return dict(d)

    def _fetch(self, d: dict) -> None:
        http, done, last = self._http_get(), 0, 0.0
        try:
            for part in d["parts"]:
                target = os.path.join(d["dest"], *part.split("/"))
                os.makedirs(os.path.dirname(target), exist_ok=True)
                tmp = target + ".part"
                with http.stream("GET", f"{HF_URL}/{d['repo']}/resolve/main/{part}") as r:
                    r.raise_for_status()
                    with open(tmp, "wb") as out:
                        for chunk in r.iter_bytes(CHUNK):
                            if d["state"] == "cancelled":
                                raise InterruptedError
                            out.write(chunk)
                            done += len(chunk)
                            d["doneMb"] = done // 2**20
                            if time.time() - last > 0.5:
                                last = time.time()
                                self._emit({"type": "models.download", "download": dict(d)})
                os.replace(tmp, target)
            d["state"] = "done"
            d["path"] = os.path.join(d["dest"], *d["parts"][0].split("/"))
        except InterruptedError:
            d["state"] = "cancelled"
        except Exception as e:
            d["state"], d["error"] = "error", f"{type(e).__name__}: {e}"
        finally:
            for part in d["parts"]:
                tmp = os.path.join(d["dest"], *part.split("/")) + ".part"
                if d["state"] != "done" and os.path.exists(tmp):
                    try:
                        os.remove(tmp)
                    except OSError:
                        pass
            self._emit({"type": "models.download", "download": dict(d)})

    def cancel(self, id: str) -> dict:
        d = self.downloads.get(id)
        if d is None:
            raise ValueError(f"no download {id}")
        if d["state"] == "running":
            d["state"] = "cancelled"
        return dict(d)

    def delete(self, path: str) -> None:
        """Delete a model the runner downloaded (only files inside its own models folder)."""
        full = os.path.abspath(path)
        own = os.path.abspath(self.models_dir)
        if os.path.commonpath([full, own]) != own or not full.lower().endswith(".gguf"):
            raise ValueError("only models Alpha Code downloaded can be deleted here; remove the folder instead")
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
        for d in self.downloads.values():
            if d["state"] == "running":
                d["state"] = "cancelled"
        self.stop()

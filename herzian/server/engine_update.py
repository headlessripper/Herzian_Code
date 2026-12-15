"""The inference engine (llama.cpp's llama-server): which build runs, what it supports, and getting a newer one.

New model families (new architectures, new chat templates, new vision encoders) need a recent llama.cpp; an old
bundled build fails to load them or refuses their images. This module:

- reads the build number of the llama-server in use (`--version`: "version: 6123 (abc1234)");
- learns which flags that build takes (`--help`), so the runner never passes a flag an older build rejects
  (--fit, --load-mode, --n-cpu-moe ...) and a model still starts;
- says when the build is older than HERZIAN_LLAMA_MIN_BUILD;
- knows this computer's hardware (an NVIDIA GPU and the CUDA version its driver supports, AMD and Intel GPUs);
- keeps several engines side by side, one folder per kind (llama/<kind>/<tag>): the NVIDIA build matched to the
  driver's CUDA version and the CPU build are installed by default (HERZIAN_LLAMA_DEFAULT_KINDS); Vulkan (AMD,
  Intel, any GPU) and ROCm (AMD) are installed when the person asks for them;
- checks github.com/ggml-org/llama.cpp for a newer build every HERZIAN_LLAMA_CHECK_S and says per engine whether
  one is out, so the app offers an update only when there is one;
- installs into a staging folder and moves it into place only after its llama-server answers --version, so an
  update never writes over a llama-server that is running (Windows refuses that: PermissionError).
"""
from __future__ import annotations

import os
import re
import time
import shutil
import subprocess
import threading
import zipfile

from Core.config import setting
from . import github

LLAMA_RELEASE = setting("HERZIAN_LLAMA_RELEASE", "latest",
                        "llama.cpp release the engine update installs: latest, or a pinned tag such as b6500.")
LLAMA_MIN_BUILD = setting("HERZIAN_LLAMA_MIN_BUILD", 6000,
                          "Oldest llama.cpp build Herzian runs without warning (newer model families need newer builds).")
LLAMA_REPO = setting("HERZIAN_LLAMA_REPO", "ggml-org/llama.cpp", "GitHub repo the engine update installs llama.cpp from.")
LLAMA_HTTP_TIMEOUT_S = setting("HERZIAN_LLAMA_HTTP_TIMEOUT_S", 600.0, "Seconds one engine download may take.")
LLAMA_DEFAULT_KINDS = setting("HERZIAN_LLAMA_DEFAULT_KINDS", "gpu,cpu",
                              "Engines installed by default: gpu (the CUDA build when there is an NVIDIA GPU) and cpu.")
LLAMA_AUTO_INSTALL = setting("HERZIAN_LLAMA_AUTO_INSTALL", True,
                             "Download the default engines when Herzian Code starts and one is missing.")
LLAMA_CHECK_S = setting("HERZIAN_LLAMA_CHECK_S", 21600.0, "Seconds between checks for a newer llama.cpp build.")
LLAMA_KEEP_OLD = setting("HERZIAN_LLAMA_KEEP_OLD", 1, "Older builds of each engine kept after an update (for rolling back).")

KINDS = ("cuda", "cpu", "vulkan", "rocm")
KIND_LABEL = {"cuda": "NVIDIA (CUDA)", "cpu": "CPU", "vulkan": "Vulkan (AMD, Intel, any GPU)", "rocm": "AMD (ROCm)"}

# Flags the runner may pass that older builds do not know: name -> how many values follow it.
OPTIONAL_FLAGS = {"--fit": 1, "--load-mode": 1, "--n-cpu-moe": 1, "--reasoning-format": 1, "--jinja": 0,
                  "--mmproj": 1, "-fa": 1, "--flash-attn": 1, "--rope-scaling": 1, "--rope-scale": 1, "--no-kv-offload": 0,
                  "--chat-template": 1, "--chat-template-file": 1, "--reasoning-budget": 1, "--pooling": 1, "--embedding": 0}

_FEATURES: dict[tuple, set[str]] = {}


def build_of(version: str) -> int | None:
    m = re.search(r"(?:^|\s|b)(\d{3,6})\b", version or "")
    return int(m.group(1)) if m else None


def version_of(exe: list[str]) -> str:
    try:
        r = subprocess.run([*exe, "--version"], capture_output=True, text=True, timeout=15,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        m = re.search(r"version:\s*(.+)", (r.stdout or "") + (r.stderr or ""))
        return m.group(1).strip() if m else ""
    except (OSError, subprocess.SubprocessError):
        return ""


def features(exe: list[str]) -> set[str]:
    """Every flag this llama-server's --help lists (cached per binary and its modified time). Empty when unknown."""
    try:
        key = (tuple(exe), os.path.getmtime(exe[-1]) if os.path.isfile(exe[-1]) else 0)
    except OSError:
        key = (tuple(exe), 0)
    if key in _FEATURES:
        return _FEATURES[key]
    try:
        r = subprocess.run([*exe, "--help"], capture_output=True, text=True, timeout=20,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        text = (r.stdout or "") + (r.stderr or "")
        flags = set(re.findall(r"(?<![\w-])(--?[a-zA-Z][\w-]*)", text))
    except (OSError, subprocess.SubprocessError):
        flags = set()
    _FEATURES[key] = flags
    return flags


def supported(cmd: list[str], flags: set[str]) -> tuple[list[str], list[str]]:
    """The command without the optional flags this build does not know (and their values), and what was dropped."""
    if not flags:
        return cmd, []
    out, dropped, i = [], [], 0
    while i < len(cmd):
        a = cmd[i]
        if a in OPTIONAL_FLAGS and a not in flags:
            n = OPTIONAL_FLAGS[a]
            dropped.append(" ".join(cmd[i:i + 1 + n]))
            i += 1 + n
            continue
        out.append(a)
        i += 1
    return out, dropped


def status(exe: list[str] | None) -> dict:
    if not exe:
        return {"found": False, "build": None, "old": True, "minBuild": int(LLAMA_MIN_BUILD)}
    v = version_of(exe)
    b = build_of(v)
    return {"found": True, "version": v, "build": b, "minBuild": int(LLAMA_MIN_BUILD),
            "old": b is not None and b < int(LLAMA_MIN_BUILD), "pinned": str(LLAMA_RELEASE)}


def _cuda_of(name: str) -> tuple[int, ...] | None:
    m = re.search(r"cuda-([\d.]+)", name)
    return tuple(int(x) for x in m.group(1).split(".") if x.isdigit()) if m else None


def pick_asset(assets: list[dict], backend: str, windows: bool = os.name == "nt", cuda: str | None = None) -> list[dict]:
    """The release zips for this computer: the server build for `backend` (plus CUDA's runtime DLLs).
    For CUDA, `cuda` is the version the driver supports ("13.5"): the newest build of the same or an older major
    version is taken (CUDA runs a build of an older or equal major on a newer driver); unknown -> CUDA 12."""
    names = [(a.get("name") or "", a) for a in assets]
    main = None
    if windows and backend == "cuda":
        builds = [(v, a) for n, a in names if not n.startswith("cudart") and re.search(r"bin-win-cuda[\w.-]*-x64\.zip$", n)
                  for v in [_cuda_of(n)] if v]
        drv = tuple(int(x) for x in (cuda or "").split(".") if x.isdigit())
        ok = [(v, a) for v, a in builds if (v[0] <= drv[0] if drv else v[0] == 12)] or \
             ([] if drv else [(v, a) for v, a in builds])
        if ok:
            main = max(ok, key=lambda x: x[0])[1]
    if main is None:
        if windows:
            order = {"cuda": [], "vulkan": [r"bin-win-vulkan-x64\.zip$"],
                     "rocm": [r"bin-win-rocm[\w.-]*-x64\.zip$", r"bin-win-hip[\w.-]*-x64\.zip$"],
                     "cpu": [r"bin-win-cpu-x64\.zip$", r"bin-win-avx2-x64\.zip$"]}.get(backend, [r"bin-win-cpu-x64\.zip$"])
        else:
            order = {"vulkan": [r"bin-ubuntu-vulkan-x64\.(zip|tar\.gz)$"], "rocm": [r"bin-ubuntu-rocm[\w.-]*-x64\.(zip|tar\.gz)$"],
                     "cuda": [r"bin-ubuntu-cuda[\w.-]*-x64\.(zip|tar\.gz)$"]}.get(backend, []) + [r"bin-ubuntu-x64\.(zip|tar\.gz)$"]
            if backend == "cuda":
                order = order[:1]
        for pat in order:
            main = next((a for n, a in names if re.search(pat, n) and not n.startswith("cudart")), None)
            if main:
                break
    if main is None:
        return []
    out = [main]
    if windows and "cuda" in main.get("name", ""):
        ver = re.search(r"cuda-([\d.]+)", main["name"])
        # The Windows runtime DLLs only: releases also carry cudart for Ubuntu (.tar.gz) and arm64.
        rt = next((a for n, a in names if n.startswith("cudart") and ver and f"cuda-{ver.group(1)}" in n
                   and re.search(r"-win-[\w.-]*-x64\.zip$", n)), None)
        if rt:
            out.append(rt)
    return out


# ---- this computer's hardware --------------------------------------------------------------------------------
_HW: dict = {}


def _run(*cmd: str, timeout: float = 10) -> str:
    try:
        r = subprocess.run(list(cmd), capture_output=True, text=True, timeout=timeout,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return (r.stdout or "") + (r.stderr or "")
    except (OSError, subprocess.SubprocessError):
        return ""


def hardware(refresh: bool = False) -> dict:
    """{"nvidia": {"name", "cuda"} | None, "amd": [names], "intel": [names]}: cached for the process."""
    if _HW and not refresh:
        return dict(_HW)
    nv = None
    if shutil.which("nvidia-smi"):
        out = _run("nvidia-smi")
        cuda = re.search(r"CUDA (?:UMD )?Version:\s*([\d.]+)", out)
        name = _run("nvidia-smi", "--query-gpu=name", "--format=csv,noheader").strip().splitlines()
        if name or cuda:
            nv = {"name": (name[0].strip() if name else "NVIDIA GPU"), "cuda": cuda.group(1) if cuda else ""}
    gpus: list[str] = []
    if os.name == "nt":
        gpus = [l.strip() for l in _run("powershell", "-NoProfile", "-Command",
                                         "(Get-CimInstance Win32_VideoController).Name", timeout=20).splitlines() if l.strip()]
    else:
        gpus = [l for l in _run("lspci").splitlines() if re.search(r"VGA|3D|Display", l)]
    amd = [g for g in gpus if re.search(r"(?i)\bAMD\b|Radeon", g)]
    intel = [g for g in gpus if re.search(r"(?i)Intel.*(Arc|Iris Xe)", g)]
    _HW.clear()
    _HW.update({"nvidia": nv, "amd": amd, "intel": intel})
    return dict(_HW)


def default_kinds(hw: dict) -> list[str]:
    """The engines this computer gets by default: its NVIDIA build (when it has one) and the CPU build."""
    want = [k.strip() for k in str(LLAMA_DEFAULT_KINDS).split(",") if k.strip()]
    out = []
    for k in want:
        if k == "gpu":
            if hw.get("nvidia"):
                out.append("cuda")
        elif k in KINDS and k not in out:
            out.append(k)
    return out


def offered_kinds(hw: dict) -> list[str]:
    """Every engine worth offering here: the defaults, Vulkan for any GPU, ROCm for AMD."""
    out = default_kinds(hw)
    if "cpu" not in out:
        out.append("cpu")
    if hw.get("nvidia") and "cuda" not in out:
        out.append("cuda")
    out.append("vulkan")
    if hw.get("amd"):
        out.append("rocm")
    return out


def kind_of(folder: str) -> str:
    """Which engine a llama-server folder holds, from the backend DLL beside it (or its llama/<kind>/ parent)."""
    parts = os.path.normpath(folder).split(os.sep)
    for k in KINDS:
        if k in parts:
            return k
    has = lambda n: os.path.exists(os.path.join(folder, n))
    if has("ggml-cuda.dll") or has("libggml-cuda.so"):
        return "cuda"
    if has("ggml-hip.dll") or has("libggml-hip.so"):
        return "rocm"
    if has("ggml-vulkan.dll") or has("libggml-vulkan.so"):
        return "vulkan"
    return "cpu"


class EngineUpdater:
    def __init__(self, home: str, http_get, emit=None):
        self.dir = os.path.join(home, "llama")
        self.http_get = http_get                      # () -> httpx.Client
        self.emit = emit or (lambda ev: None)
        self.progress: dict = {"state": "idle"}
        self._lock = threading.Lock()
        self.latest: dict = {}                        # kind -> {"tag", "build", "checked"}
        self.checked = 0.0
        self.check_error = ""

    # ---- releases ---------------------------------------------------------------------------------------
    def _releases(self) -> list[dict]:
        head = github.headers()
        r = self.http_get().get(f"https://api.github.com/repos/{LLAMA_REPO}/releases?per_page=20", headers=head)
        r.raise_for_status()
        builds = [x for x in r.json() if re.match(r"^b\d+$", str(x.get("tag_name") or "")) and not x.get("draft")]
        builds.sort(key=lambda x: int(x["tag_name"][1:]), reverse=True)
        return builds

    def release(self, tag: str | None = None, backend: str = "cpu", cuda: str | None = None) -> dict:
        """The release to install: a pinned tag, or for "latest" the newest build (bNNNN) that has a binary for this
        computer. llama.cpp publishes its builds as prereleases and keeps an empty "latest" release (only a
        nightly-tag.txt), so releases/latest alone finds nothing to install."""
        tag = (tag or str(LLAMA_RELEASE) or "latest").strip()
        head = github.headers()
        base = f"https://api.github.com/repos/{LLAMA_REPO}/releases"
        if tag != "latest":
            r = self.http_get().get(f"{base}/tags/{tag}", headers=head)
            r.raise_for_status()
            return r.json()
        for x in self._releases():
            if pick_asset(x.get("assets") or [], backend, cuda=cuda):
                return x
        r = self.http_get().get(f"{base}/latest", headers=head)       # an older repo layout: latest is a build
        r.raise_for_status()
        return r.json()

    def check(self, kinds: list[str], cuda: str | None = None, force: bool = False) -> dict:
        """The newest build out for each kind (cached HERZIAN_LLAMA_CHECK_S). Never raises."""
        if not force and self.latest and time.time() - self.checked < float(LLAMA_CHECK_S) \
                and all(k in self.latest for k in kinds):
            return self.latest
        try:
            rels = self._releases() if str(LLAMA_RELEASE).strip() in ("", "latest") else [self.release(None)]
            for k in kinds:
                rel = next((x for x in rels if pick_asset(x.get("assets") or [], k, cuda=cuda)), None)
                if rel:
                    t = str(rel["tag_name"])
                    self.latest[k] = {"tag": t, "build": build_of(t), "checked": time.time()}
            self.checked, self.check_error = time.time(), ""
        except Exception as e:
            self.check_error = github.explain(e)
            self.checked = time.time()
        return self.latest

    # ---- what is installed ------------------------------------------------------------------------------
    def installed_all(self) -> dict[str, dict]:
        """kind -> {"path", "build", "tag"}: the newest installed build of each engine kind."""
        name = "llama-server.exe" if os.name == "nt" else "llama-server"
        out: dict[str, dict] = {}
        if not os.path.isdir(self.dir):
            return out
        for root, dirs, files in os.walk(self.dir):
            dirs[:] = [d for d in dirs if not d.startswith(".")]          # never a staging folder
            if name in files:
                rel = os.path.relpath(root, self.dir).split(os.sep)
                tag = next((p for p in reversed(rel) if re.match(r"^b\d+", p)), "")
                b = build_of(tag) or 0
                k = kind_of(root)
                if b >= (out.get(k, {}).get("build") or -1):
                    out[k] = {"path": os.path.join(root, name), "build": b, "tag": tag}
                dirs[:] = []
        return out

    def installed(self, kind: str | None = None) -> str:
        """The newest installed engine's llama-server (of `kind`, when given), or ""."""
        allk = self.installed_all()
        if kind:
            return allk.get(kind, {}).get("path", "")
        best = max(allk.values(), key=lambda x: x.get("build") or 0, default=None)
        return best["path"] if best else ""

    def _set(self, **kw) -> None:
        self.progress = {**self.progress, **kw}
        self.emit({"type": "models.engine", "progress": dict(self.progress)})

    def install(self, backend: str, tag: str | None = None, cuda: str | None = None) -> dict:
        """Download and unpack a llama.cpp release for `backend` into llama/<backend>/<tag>; returns its path.
        It is unpacked into a staging folder and moved into place once it runs, so a llama-server in use is never
        written over. Already installed: nothing is downloaded."""
        if not self._lock.acquire(blocking=False):
            return {"ok": False, "note": "an engine update is already running"}
        stage = ""
        try:
            self._set(state="checking", error="", kind=backend, file="", doneMb=0, totalMb=0)
            rel = self.release(tag, backend, cuda)
            name = str(rel.get("tag_name") or tag or "latest")
            have = self.installed_all().get(backend)
            if have and have.get("tag") == name and os.path.isfile(have["path"]):
                v = version_of([have["path"]])
                self._set(state="done", path=have["path"], version=v, already=True)
                return {"ok": True, "path": have["path"], "version": v, "tag": name, "already": True}
            assets = pick_asset(rel.get("assets") or [], backend, cuda=cuda)
            if not assets:
                raise ValueError(f"llama.cpp {name} has no {KIND_LABEL.get(backend, backend)} build for this system")
            stage = os.path.join(self.dir, ".staging", f"{backend}-{name}-{os.getpid()}-{int(time.time())}")
            os.makedirs(stage, exist_ok=True)
            http = self.http_get()
            for a in assets:
                zpath = os.path.join(stage, a["name"])
                self._set(state="downloading", file=a["name"], doneMb=0, totalMb=int(a.get("size", 0)) // 2**20)
                url, head = github.asset(a)
                with http.stream("GET", url, headers=head, timeout=float(LLAMA_HTTP_TIMEOUT_S)) as r:
                    r.raise_for_status()
                    n = 0
                    with open(zpath + ".part", "wb") as f:
                        for chunk in r.iter_bytes(1 << 20):
                            f.write(chunk)
                            n += len(chunk)
                            self._set(doneMb=n // 2**20)
                os.replace(zpath + ".part", zpath)
                self._set(state="unpacking")
                with zipfile.ZipFile(zpath) as z:
                    for m in z.namelist():                # never outside its folder
                        target = os.path.realpath(os.path.join(stage, m))
                        if not target.startswith(os.path.realpath(stage) + os.sep) and target != os.path.realpath(stage):
                            raise ValueError(f"{a['name']} holds a path outside its folder: {m}")
                    z.extractall(stage)
                os.remove(zpath)
            found = [os.path.join(r, f) for r, _, fs in os.walk(stage) for f in fs
                     if f in ("llama-server.exe", "llama-server")]
            if not found:
                raise ValueError("the release unpacked without a llama-server")
            v = version_of([found[0]])
            if not v:
                raise ValueError("the new llama-server does not start (missing runtime libraries or an unsupported "
                                 "driver?)")
            final = os.path.join(self.dir, backend, name)
            if os.path.exists(final):                     # a broken earlier try, or one in use: never write over it
                shutil.rmtree(final, ignore_errors=True)
                if os.path.exists(final):
                    final = f"{final}-{int(time.time())}"
            os.makedirs(os.path.dirname(final), exist_ok=True)
            stage_root = stage
            os.replace(stage, final)
            stage = ""
            exe = os.path.join(final, os.path.relpath(found[0], stage_root))
            if not exe or not os.path.isfile(exe):
                exe = next((os.path.join(r, f) for r, _, fs in os.walk(final) for f in fs
                            if f in ("llama-server.exe", "llama-server")), "")
            self._set(state="done", path=exe, version=v, already=False)
            return {"ok": True, "path": exe, "version": v, "tag": name, "kind": backend}
        except Exception as e:
            self._set(state="error", error=f"{type(e).__name__}: {e}")
            return {"ok": False, "note": f"{type(e).__name__}: {e}"}
        finally:
            if stage:
                shutil.rmtree(stage, ignore_errors=True)
            self._lock.release()

    def remove_old(self, kind: str, in_use: set[str]) -> None:
        """Older builds of `kind` beyond HERZIAN_LLAMA_KEEP_OLD, never one in use (Windows would refuse anyway)."""
        root = os.path.join(self.dir, kind)
        if not os.path.isdir(root):
            return
        tags = sorted((d for d in os.listdir(root) if re.match(r"^b\d+", d)), key=lambda d: build_of(d) or 0, reverse=True)
        use = {os.path.normcase(os.path.abspath(p)) for p in in_use if p}
        for d in tags[1 + int(LLAMA_KEEP_OLD):]:
            p = os.path.join(root, d)
            if any(u.startswith(os.path.normcase(os.path.abspath(p)) + os.sep) for u in use):
                continue
            shutil.rmtree(p, ignore_errors=True)

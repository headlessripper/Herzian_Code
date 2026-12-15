"""Herzian Code keeps itself up to date (Settings > Updates).

The app and its backend ship apart: the app (the window, a small installer) and the backend (AlphaVectis, the mind
and harness, a zip) are separate assets of each GitHub release, so the backend can be updated on its own. The app
fetches the first backend itself (desktop/src-tauri/src/backend_get.rs); this keeps it current.

Three ways this backend can run, three ways to update it:

- packaged (a frozen AlphaVectis.exe): the newest GitHub release of HERZIAN_UPDATE_REPO that is newer than this
  version and carries a backend zip (HERZIAN_UPDATE_ASSET) is downloaded into <data>/backend/<version>/, checked
  against its .sha256 when the release has one, started once with --version, and then named in
  <data>/backend/current.json. The app runs the backend named there (sidecar.rs) and falls back to the one before it
  when that does not come up, so a bad update never leaves the app dead. HERZIAN_UPDATE_KEEP versions stay on disk.
- git (a source checkout): git pull --ff-only, then pip install -r requirements.txt.
- source without git: it says how to update by hand.

Every HERZIAN_UPDATE_CHECK_S it looks for a newer release. With updates.auto on it installs it and the app restarts
the backend once nothing is running; otherwise it tells the person once per version (a notification). The same
release's app installer (HERZIAN_UPDATE_APP_ASSET) is offered too: downloaded into <data>/updates/, then the app
runs it and quits.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import zipfile

from Core.config import setting

from .. import __version__
from . import github

UPDATE_REPO = setting("HERZIAN_UPDATE_REPO", "headlessripper/Herzian_Code", "GitHub repo (owner/name) whose releases carry Herzian Code backend updates; '' = no update source.")
UPDATE_ASSET = setting("HERZIAN_UPDATE_ASSET", r"herzian-backend-.*win.*x64\.zip$", "Regex for the backend zip in a release.")
UPDATE_PRERELEASE = setting("HERZIAN_UPDATE_PRERELEASE", False, "Offer pre-release backend updates too.")
UPDATE_CHECK_S = setting("HERZIAN_UPDATE_CHECK_S", 21600.0, "Seconds between checks for a newer backend.")
UPDATE_TIMEOUT_S = setting("HERZIAN_UPDATE_TIMEOUT_S", 900.0, "Seconds a backend download may take.")
UPDATE_APP_ASSET = setting("HERZIAN_UPDATE_APP_ASSET", r"_x64-setup\.exe$", "Regex for the app installer in a release.")
UPDATE_KEEP = setting("HERZIAN_UPDATE_KEEP", 2, "Backend versions kept on disk (the one running and the one before it, to go back to).")
UPDATE_FIRST_CHECK_S = setting("HERZIAN_UPDATE_FIRST_CHECK_S", 90.0, "Seconds after start before the first automatic update check.")

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
EXE_NAME = "AlphaVectis.exe" if os.name == "nt" else "AlphaVectis"


def vtuple(v: str) -> tuple[int, ...]:
    return tuple(int(x) for x in re.findall(r"\d+", str(v or ""))[:4])


def mode() -> str:
    if getattr(sys, "frozen", False):
        return "packaged"
    if os.path.isdir(os.path.join(ROOT, ".git")) and shutil.which("git"):
        return "git"
    return "source"


def _version_of(asset_name: str, tag: str) -> str:
    """'Herzian.Code_0.3.5_x64-setup.exe' -> '0.3.5' (the tag when the name carries none)."""
    m = re.search(r"(\d+\.\d+\.\d+)", asset_name or "")
    return m.group(1) if m else str(tag or "").lstrip("v")


class BackendUpdater:
    def __init__(self, home: str, http_get, emit=None, settings=None, busy=None):
        # <data>/backend: the app names it (HERZIAN_BACKEND_DIR); else beside the home folder (<data>/alpha_code)
        self.dir = os.environ.get("HERZIAN_BACKEND_DIR") or os.path.join(os.path.dirname(os.path.abspath(home)), "backend")
        self.updates_dir = os.path.join(os.path.dirname(self.dir), "updates")
        self.http_get = http_get
        self.emit = emit or (lambda ev: None)
        self.settings = settings or (lambda: {})
        self.busy = busy or (lambda: False)
        self.progress: dict = {"state": "idle"}
        self.app_progress: dict = {"state": "idle"}
        self.latest: dict = {}
        self.latest_app: dict = {}
        self.checked = 0.0
        self.error = ""
        self._told: set[str] = set()
        self._lock = threading.Lock()
        self._app_lock = threading.Lock()

    @property
    def auto(self) -> bool:
        return bool((self.settings() or {}).get("updates.auto"))

    def _set(self, **kw) -> None:
        self.progress = {**self.progress, **kw}
        self.emit({"type": "app.update", "update": self.status()})

    def pending(self) -> dict:
        try:
            with open(os.path.join(self.dir, "current.json"), encoding="utf-8") as f:
                return json.load(f)
        except (OSError, ValueError):
            return {}

    def installed(self) -> list[str]:
        """Backend versions on disk, newest first."""
        try:
            names = [d for d in os.listdir(self.dir) if not d.startswith(".") and os.path.isdir(os.path.join(self.dir, d))]
        except OSError:
            return []
        return sorted((d for d in names if self._exe_in(os.path.join(self.dir, d))), key=vtuple, reverse=True)

    @staticmethod
    def _exe_in(folder: str) -> str:
        for c in (os.path.join(folder, "AlphaVectis", EXE_NAME), os.path.join(folder, EXE_NAME)):
            if os.path.isfile(c):
                return c
        return ""

    def previous(self) -> str:
        """The newest installed version older than the one running: where going back goes."""
        return next((v for v in self.installed() if vtuple(v) < vtuple(__version__)), "")

    def status(self) -> dict:
        lt, la = self.latest, self.latest_app
        newer = bool(lt.get("version") and vtuple(lt["version"]) > vtuple(__version__))
        pend = self.pending()
        return {"version": __version__, "mode": mode(), "repo": str(UPDATE_REPO), "latest": lt.get("version", ""),
                "notes": lt.get("notes", ""), "available": newer and (mode() != "packaged" or bool(lt.get("asset"))),
                "checked": self.checked, "error": self.error, "progress": dict(self.progress),
                "staged": pend.get("version", "") if pend.get("version") != __version__ else "",
                "restartNeeded": self.progress.get("state") == "ready", "auto": self.auto, "busy": bool(self.busy()),
                "installed": self.installed(), "previous": self.previous() if mode() == "packaged" else "",
                "app": {"latest": la.get("version", ""), "file": (la.get("asset") or {}).get("name", ""),
                        "sizeMb": int((la.get("asset") or {}).get("size", 0)) // 2**20, "progress": dict(self.app_progress)}}

    def check(self, force: bool = False) -> dict:
        if not force and time.time() - self.checked < float(UPDATE_CHECK_S):
            return self.status()
        self.checked = time.time()
        if not str(UPDATE_REPO).strip():
            self.error = "no update source is set (HERZIAN_UPDATE_REPO)"
            return self.status()
        try:
            r = self.http_get().get(f"https://api.github.com/repos/{UPDATE_REPO}/releases?per_page=15",
                                    headers=github.headers())
            r.raise_for_status()
            rels = [x for x in r.json() if not x.get("draft") and (UPDATE_PRERELEASE or not x.get("prerelease"))]
            rels.sort(key=lambda x: vtuple(x.get("tag_name", "")), reverse=True)
            self.latest, self.latest_app = {}, {}
            for x in rels:                      # the newest app installer, whatever release carries it
                a = next((a for a in x.get("assets") or [] if re.search(str(UPDATE_APP_ASSET), a.get("name", ""), re.I)), None)
                if a:
                    sha = next((s for s in x.get("assets") or [] if s.get("name") == a["name"] + ".sha256"), None)
                    self.latest_app = {"version": _version_of(a["name"], x.get("tag_name", "")), "asset": a, "sha": sha}
                    break
            for x in rels:
                assets = x.get("assets") or []
                z = next((a for a in assets if re.search(str(UPDATE_ASSET), a.get("name", ""), re.I)), None)
                if mode() == "packaged" and z is None:
                    continue
                sha = next((a for a in assets if z and a.get("name") == z["name"] + ".sha256"), None)
                self.latest = {"version": str(x.get("tag_name", "")).lstrip("v"), "notes": (x.get("body") or "")[:4000],
                               "asset": z, "sha": sha}
                break
            self.error = ""
        except Exception as e:
            self.error = github.explain(e)
        return self.status()

    # ---- watching for releases -----------------------------------------------------------------------------
    def watch(self) -> None:
        """Check now and then; install by itself when updates.auto is on, else tell the person once per version."""
        if os.environ.get("PYTEST_CURRENT_TEST"):
            return

        def loop():
            time.sleep(max(5.0, float(UPDATE_FIRST_CHECK_S)))
            while True:
                try:
                    self.tick()
                except Exception:
                    pass
                time.sleep(max(600.0, float(UPDATE_CHECK_S)))
        threading.Thread(target=loop, daemon=True, name="update-watch").start()

    def tick(self) -> dict:
        st = self.check(force=True)
        if st["available"] and self.progress.get("state") not in ("downloading", "installing", "ready"):
            if self.auto and mode() == "packaged":
                self.install()
            elif st["latest"] not in self._told:
                self._told.add(st["latest"])
                self.emit({"type": "notify", "kind": "update", "sessionId": "", "title": f"Herzian Code {st['latest']} is out",
                           "body": "Open Settings > Updates to install it, or turn on automatic updates."})
        self.emit({"type": "app.update", "update": self.status()})
        return self.status()

    def install(self) -> dict:
        if not self._lock.acquire(blocking=False):
            return {"ok": False, "note": "an update is already running"}
        threading.Thread(target=self._install, daemon=True, name="backend-update").start()
        return {"ok": True, "started": True}

    def _install(self) -> None:
        try:
            self._set(state="checking", error="")
            st = self.check(force=True)
            if not st["available"]:
                self._set(state="idle", note="Herzian Code is up to date")
                return
            m = mode()
            if m == "git":
                self._set(state="downloading", note="git pull")
                out = subprocess.run(["git", "-C", ROOT, "pull", "--ff-only"], capture_output=True, text=True, timeout=600)
                if out.returncode:
                    raise RuntimeError((out.stderr or out.stdout).strip()[-400:] or "git pull failed")
                self._set(state="installing", note="pip install -r requirements.txt")
                pip = subprocess.run([sys.executable, "-m", "pip", "install", "-q", "-r", os.path.join(ROOT, "requirements.txt")],
                                     capture_output=True, text=True, timeout=1800)
                if pip.returncode:
                    raise RuntimeError((pip.stderr or pip.stdout).strip()[-400:] or "pip install failed")
                self._set(state="ready", version=self.latest["version"])
                return
            if m == "source":
                raise RuntimeError("this copy runs from source without git: download the new source and replace this folder, "
                                   "or clone the repository so it can update itself")
            a, ver = self.latest["asset"], self.latest["version"]
            dest = os.path.join(self.dir, ver)
            stage = os.path.join(self.dir, f".staging-{ver}-{int(time.time())}")
            os.makedirs(stage, exist_ok=True)
            zpath = os.path.join(stage, a["name"])
            self._set(state="downloading", file=a["name"], doneMb=0, totalMb=int(a.get("size", 0)) // 2**20)
            h = hashlib.sha256()
            url, head = github.asset(a)
            with self.http_get().stream("GET", url, headers=head, timeout=float(UPDATE_TIMEOUT_S)) as r:
                r.raise_for_status()
                n = 0
                with open(zpath, "wb") as f:
                    for chunk in r.iter_bytes(1 << 20):
                        f.write(chunk)
                        h.update(chunk)
                        n += len(chunk)
                        self._set(doneMb=n // 2**20)
            if self.latest.get("sha"):
                url, head = github.asset(self.latest["sha"])
                want = self.http_get().get(url, headers=head).text.split()[0].lower()
                if want != h.hexdigest():
                    raise RuntimeError("the download does not match its published checksum")
            self._set(state="installing")
            with zipfile.ZipFile(zpath) as z:
                for name in z.namelist():
                    t = os.path.realpath(os.path.join(stage, name))
                    if not t.startswith(os.path.realpath(stage) + os.sep):
                        raise RuntimeError(f"the update holds a path outside its folder: {name}")
                z.extractall(stage)
            os.remove(zpath)
            exe = next((os.path.join(r_, f) for r_, _, fs in os.walk(stage) for f in fs if f == EXE_NAME), "")
            if not exe:
                raise RuntimeError(f"the update has no {EXE_NAME}")
            out = subprocess.run([exe, "--version"], capture_output=True, text=True, timeout=120,
                                 creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            if "herzian" not in (out.stdout or "").lower():
                raise RuntimeError("the new backend does not start: " + ((out.stderr or out.stdout).strip()[-300:] or "no output"))
            if os.path.exists(dest):
                shutil.rmtree(dest, ignore_errors=True)
            os.replace(stage, dest)
            exe = os.path.join(dest, os.path.relpath(exe, stage))
            self._name(ver, exe)
            self.prune(keep={ver, __version__})
            self._set(state="ready", version=ver)
            if self.auto:
                self.emit({"type": "notify", "kind": "update", "sessionId": "", "title": f"Herzian Code {ver} is installed",
                           "body": "It starts the next time nothing is running."})
        except Exception as e:
            self._set(state="error", error=f"{e}")
        finally:
            for d in os.listdir(self.dir) if os.path.isdir(self.dir) else []:
                if d.startswith(".staging-"):
                    shutil.rmtree(os.path.join(self.dir, d), ignore_errors=True)
            self._lock.release()

    def _name(self, ver: str, exe: str) -> None:
        """Make `exe` the backend the app runs next (written whole, then swapped in)."""
        os.makedirs(self.dir, exist_ok=True)
        tmp = os.path.join(self.dir, "current.json.tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"version": ver, "exe": exe, "previous": __version__, "at": time.time(), "by": "backend"}, f)
        os.replace(tmp, os.path.join(self.dir, "current.json"))

    def prune(self, keep: set[str] = frozenset()) -> list[str]:
        """Delete old backend versions past HERZIAN_UPDATE_KEEP, never one in `keep` (the running one, the new one)."""
        gone = []
        for i, v in enumerate(self.installed()):
            if i >= max(1, int(UPDATE_KEEP)) and v not in keep:
                shutil.rmtree(os.path.join(self.dir, v), ignore_errors=True)
                gone.append(v)
        return gone

    def rollback(self) -> dict:
        """Go back to the backend version before this one (the app restarts it)."""
        prev = self.previous() if mode() == "packaged" else ""
        if prev:
            self._name(prev, self._exe_in(os.path.join(self.dir, prev)))
            self._set(state="ready", version=prev, note=f"the next restart runs {prev}")
            return self.status()
        try:
            os.remove(os.path.join(self.dir, "current.json"))
        except OSError:
            pass
        self._set(state="idle", note="no earlier version is on this computer" if mode() == "packaged" else "")
        return self.status()

    # ---- the app itself ------------------------------------------------------------------------------------
    def download_app(self) -> dict:
        """Download the newest app installer into <data>/updates/ (the app runs it and quits). Returns its path."""
        la = self.latest_app
        if not la.get("asset"):
            raise ValueError("no app installer is published yet")
        if not self._app_lock.acquire(blocking=False):
            raise ValueError("the app update is already downloading")
        a = la["asset"]
        path = os.path.join(self.updates_dir, os.path.basename(a["name"]))
        try:
            os.makedirs(self.updates_dir, exist_ok=True)
            for f in os.listdir(self.updates_dir):          # older installers are of no more use
                if f != os.path.basename(path):
                    try:
                        os.remove(os.path.join(self.updates_dir, f))
                    except OSError:
                        pass
            total = int(a.get("size", 0))
            if not (os.path.isfile(path) and total and os.path.getsize(path) == total):
                self.app_progress = {"state": "downloading", "doneMb": 0, "totalMb": total // 2**20}
                h, part = hashlib.sha256(), path + ".part"
                url, head = github.asset(a)
                with self.http_get().stream("GET", url, headers=head, timeout=float(UPDATE_TIMEOUT_S)) as r:
                    r.raise_for_status()
                    n, last = 0, 0.0
                    with open(part, "wb") as f:
                        for chunk in r.iter_bytes(1 << 20):
                            f.write(chunk)
                            h.update(chunk)
                            n += len(chunk)
                            if time.time() - last > 0.3:
                                last = time.time()
                                self.app_progress["doneMb"] = n // 2**20
                                self.emit({"type": "app.update", "update": self.status()})
                if la.get("sha"):
                    url, head = github.asset(la["sha"])
                    want = self.http_get().get(url, headers=head).text.split()[0].lower()
                    if want != h.hexdigest():
                        os.remove(part)
                        raise RuntimeError("the installer does not match its published checksum")
                os.replace(part, path)
            self.app_progress = {"state": "ready", "path": path, "version": la.get("version", "")}
            return {"path": path, "version": la.get("version", "")}
        except Exception as e:
            self.app_progress = {"state": "error", "error": str(e)[:300]}
            raise
        finally:
            self._app_lock.release()
            self.emit({"type": "app.update", "update": self.status()})

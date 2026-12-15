"""Herzian Code updates its own backend (Settings > About > Update).

Three ways this copy can run, three ways to update it:

- packaged (the installed app, a frozen AlphaVectis.exe): the newest GitHub release of HERZIAN_UPDATE_REPO that is
  newer than this version and carries a backend zip (HERZIAN_UPDATE_ASSET) is downloaded into
  <data>/backend/<version>/, checked against its .sha256 when the release has one, started once with --version, and
  then named in <data>/backend/current.json. The desktop app runs the backend named there (sidecar.rs) and falls
  back to the one it was installed with when that does not come up, so a bad update never leaves the app dead.
- git (a source checkout): git pull --ff-only, then pip install -r requirements.txt.
- source without git: it says how to update by hand.

Nothing is installed unless the person asks; checking happens every HERZIAN_UPDATE_CHECK_S.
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

UPDATE_REPO = setting("HERZIAN_UPDATE_REPO", "headlessripper/Herzian_Code", "GitHub repo (owner/name) whose releases carry Herzian Code backend updates; '' = no update source.")
UPDATE_ASSET = setting("HERZIAN_UPDATE_ASSET", r"herzian-backend-.*win.*x64\.zip$", "Regex for the backend zip in a release.")
UPDATE_PRERELEASE = setting("HERZIAN_UPDATE_PRERELEASE", False, "Offer pre-release backend updates too.")
UPDATE_CHECK_S = setting("HERZIAN_UPDATE_CHECK_S", 21600.0, "Seconds between checks for a newer backend.")
UPDATE_TIMEOUT_S = setting("HERZIAN_UPDATE_TIMEOUT_S", 900.0, "Seconds a backend download may take.")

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


class BackendUpdater:
    def __init__(self, home: str, http_get, emit=None):
        self.dir = os.path.join(os.path.dirname(os.path.abspath(home)), "backend")
        self.http_get = http_get
        self.emit = emit or (lambda ev: None)
        self.progress: dict = {"state": "idle"}
        self.latest: dict = {}
        self.checked = 0.0
        self.error = ""
        self._lock = threading.Lock()

    def _set(self, **kw) -> None:
        self.progress = {**self.progress, **kw}
        self.emit({"type": "app.update", "update": self.status()})

    def pending(self) -> dict:
        try:
            with open(os.path.join(self.dir, "current.json"), encoding="utf-8") as f:
                return json.load(f)
        except (OSError, ValueError):
            return {}

    def status(self) -> dict:
        lt = self.latest
        newer = bool(lt.get("version") and vtuple(lt["version"]) > vtuple(__version__))
        pend = self.pending()
        return {"version": __version__, "mode": mode(), "repo": str(UPDATE_REPO), "latest": lt.get("version", ""),
                "notes": lt.get("notes", ""), "available": newer and (mode() != "packaged" or bool(lt.get("asset"))),
                "checked": self.checked, "error": self.error, "progress": dict(self.progress),
                "staged": pend.get("version", "") if pend.get("version") != __version__ else "",
                "restartNeeded": self.progress.get("state") == "ready"}

    def check(self, force: bool = False) -> dict:
        if not force and time.time() - self.checked < float(UPDATE_CHECK_S):
            return self.status()
        self.checked = time.time()
        if not str(UPDATE_REPO).strip():
            self.error = "no update source is set (HERZIAN_UPDATE_REPO)"
            return self.status()
        try:
            r = self.http_get().get(f"https://api.github.com/repos/{UPDATE_REPO}/releases?per_page=15",
                                    headers={"Accept": "application/vnd.github+json"})
            r.raise_for_status()
            rels = [x for x in r.json() if not x.get("draft") and (UPDATE_PRERELEASE or not x.get("prerelease"))]
            rels.sort(key=lambda x: vtuple(x.get("tag_name", "")), reverse=True)
            self.latest = {}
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
            self.error = f"{type(e).__name__}: {e}"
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
            with self.http_get().stream("GET", a["browser_download_url"], timeout=float(UPDATE_TIMEOUT_S)) as r:
                r.raise_for_status()
                n = 0
                with open(zpath, "wb") as f:
                    for chunk in r.iter_bytes(1 << 20):
                        f.write(chunk)
                        h.update(chunk)
                        n += len(chunk)
                        self._set(doneMb=n // 2**20)
            if self.latest.get("sha"):
                want = self.http_get().get(self.latest["sha"]["browser_download_url"]).text.split()[0].lower()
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
            with open(os.path.join(self.dir, "current.json"), "w", encoding="utf-8") as f:
                json.dump({"version": ver, "exe": exe, "previous": __version__, "at": time.time()}, f)
            self._set(state="ready", version=ver)
        except Exception as e:
            self._set(state="error", error=f"{e}")
        finally:
            for d in os.listdir(self.dir) if os.path.isdir(self.dir) else []:
                if d.startswith(".staging-"):
                    shutil.rmtree(os.path.join(self.dir, d), ignore_errors=True)
            self._lock.release()

    def rollback(self) -> dict:
        """Run the backend the app was installed with again (the app restarts it)."""
        try:
            os.remove(os.path.join(self.dir, "current.json"))
        except OSError:
            pass
        self._set(state="idle", note="the next restart runs the installed backend")
        return self.status()

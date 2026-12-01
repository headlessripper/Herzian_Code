"""Alpha's model store: finds GGUF models on Hugging Face and brings them onto this computer.

Beyond a search box: trending, most downloaded, most liked and newest lists; a vision filter; each model's card
(licence, gated access, architecture, trained context, the model card text); every quantization with the one that
best fits this GPU marked; downloads that resume after a pause or a dropped connection, show speed and time left,
and are checked against Hugging Face's SHA-256 before they count. A Hugging Face token (kept in the OS credential
store, never in a file) opens gated models and lifts rate limits."""
from __future__ import annotations

import collections
import hashlib
import json
import os
import re
import threading
import time
import uuid

from Core.config import setting

from ..instruments import gguf

HF_URL = setting("ALPHA_AC_HF_URL", "https://huggingface.co", "Hugging Face, where the runner finds and downloads models.")
HF_LIMIT = setting("ALPHA_AC_HF_LIMIT", 24, "Models a Hugging Face search returns.")
HTTP_TIMEOUT_S = setting("ALPHA_AC_RUN_HTTP_TIMEOUT_S", 20.0, "Seconds the runner waits on Hugging Face.")
CHUNK = setting("ALPHA_AC_RUN_DOWNLOAD_CHUNK", 1 << 20, "Bytes per read when downloading a model.")
CARD_CHARS = setting("ALPHA_AC_HF_CARD_CHARS", 20000, "Characters of a model card the store shows.")
FIT_HEADROOM_MB = setting("ALPHA_AC_HF_FIT_HEADROOM_MB", 1500, "GPU memory left for the KV cache and runtime when the store picks the quant that fits.")
VERIFY = setting("ALPHA_AC_HF_VERIFY", True, "Check each downloaded model against Hugging Face's SHA-256 before using it.")
RETRIES = setting("ALPHA_AC_HF_RETRIES", 50, "Times a model download picks up again from where it stopped after the connection drops.")
RETRY_MAX_WAIT_S = setting("ALPHA_AC_HF_RETRY_MAX_WAIT_S", 30.0, "Longest wait between a dropped connection and picking the download up again.")

SPLIT = re.compile(r"-(\d{5})-of-(\d{5})\.gguf$", re.I)
SORTS = {"trending": "trendingScore", "downloads": "downloads", "likes": "likes", "newest": "lastModified"}


class GatedError(ValueError):
    pass


class ModelStore:
    def __init__(self, models_dir: str, emit=None, token=None, http=None, client=None):
        self.models_dir = models_dir
        self._emit = emit or (lambda ev: None)
        self._token = token or (lambda: "")
        self._http = http
        self._client = client              # the runner hands its own client (and tests their fake)
        self.downloads: dict[str, dict] = {}
        self._load()

    # ---- the downloads list survives a restart: what was running comes back paused, its bytes kept ------------
    def _list_path(self) -> str:
        return os.path.join(self.models_dir, ".downloads.json")

    def _load(self) -> None:
        try:
            with open(self._list_path(), encoding="utf-8") as f:
                for d in json.load(f):
                    if d.get("state") in ("running", "verifying"):
                        d["state"], d["speedMbS"], d["etaS"] = "paused", 0.0, None
                    self.downloads[d["id"]] = d
        except (OSError, ValueError, KeyError, TypeError):
            pass

    def _persist(self) -> None:
        try:
            os.makedirs(self.models_dir, exist_ok=True)
            tmp = self._list_path() + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump([d for d in self.downloads.values() if d["state"] != "cancelled"][-50:], f)
            os.replace(tmp, self._list_path())
        except OSError:
            pass

    # ---- http ----------------------------------------------------------------------------------------------
    def http(self):
        if self._client is not None:
            return self._client()
        if self._http is None:
            import httpx
            self._http = httpx.Client(timeout=HTTP_TIMEOUT_S, follow_redirects=True,
                                      headers={"User-Agent": "AlphaCode-model-store"})
        return self._http

    def _auth(self) -> dict:
        t = self._token()
        return {"Authorization": f"Bearer {t}"} if t else {}

    def _get(self, url: str, params=None):
        try:
            r = self.http().get(url, params=params, headers=self._auth())
        except TypeError:                       # a test double without headers
            r = self.http().get(url, params=params)
        code = getattr(r, "status_code", 200)
        if code in (401, 403):
            raise GatedError("this model is gated: accept its terms on Hugging Face and add your Hugging Face token"
                             if self._token() else "this model needs a Hugging Face token (Models > Discover > token)")
        r.raise_for_status()
        return r

    # ---- browse --------------------------------------------------------------------------------------------
    def search(self, query: str = "", sort: str = "downloads", vision: bool = False, author: str = "") -> list[dict]:
        params = {"filter": "gguf", "sort": SORTS.get(sort, "downloads"), "direction": "-1", "limit": HF_LIMIT}
        if query.strip():
            params["search"] = query.strip()
        if author.strip():
            params["author"] = author.strip()
        if vision:
            params["pipeline_tag"] = "image-text-to-text"
        out = []
        for m in self._get(f"{HF_URL}/api/models", params).json():
            repo = m.get("id") or m.get("modelId") or ""
            tags = m.get("tags") or []
            out.append({"repo": repo, "downloads": m.get("downloads", 0), "likes": m.get("likes", 0),
                        "updated": m.get("lastModified", "") or m.get("createdAt", ""), "task": m.get("pipeline_tag") or "",
                        "vision": m.get("pipeline_tag") == "image-text-to-text" or "vision" in tags,
                        "gated": bool(m.get("gated")), "params": _size_label(repo, tags)})
        return out

    def card(self, repo: str) -> dict:
        _check(repo)
        m = self._get(f"{HF_URL}/api/models/{repo}").json()
        g = m.get("gguf") or {}
        cd = m.get("cardData") or {}
        try:
            text = self._get(f"{HF_URL}/{repo}/raw/main/README.md").text
        except Exception:
            text = ""
        text = re.sub(r"^---\n.*?\n---\n", "", text, flags=re.S)[:CARD_CHARS]
        base = cd.get("base_model")
        return {"repo": repo, "author": repo.split("/")[0], "license": cd.get("license") or "", "gated": bool(m.get("gated")),
                "downloads": m.get("downloads", 0), "likes": m.get("likes", 0), "updated": m.get("lastModified", ""),
                "task": m.get("pipeline_tag") or "", "tags": (m.get("tags") or [])[:24],
                "arch": g.get("architecture", ""), "context": g.get("context_length", 0),
                "paramsB": round(g["total"] / 1e9, 1) if g.get("total") else None,
                "base": base if isinstance(base, str) else (base[0] if base else ""), "readme": text,
                "url": f"{HF_URL}/{repo}"}

    def files(self, repo: str, vram_mb: int = 0) -> list[dict]:
        _check(repo)
        out, parts = [], collections.defaultdict(list)
        for f in self._get(f"{HF_URL}/api/models/{repo}/tree/main", {"recursive": "true"}).json():
            p = f.get("path", "")
            if f.get("type") != "file" or not p.lower().endswith(".gguf"):
                continue
            lfs = f.get("lfs") or {}
            size = lfs.get("size") or f.get("size", 0)
            m = SPLIT.search(p)
            if m:
                parts[p[:m.start()]].append((p, size, lfs.get("oid", "")))
                continue
            out.append({"file": p, "sizeMb": size // 2**20, "parts": [p], "sha256": [lfs.get("oid", "")],
                        "quant": gguf.quant(p, {}), "mmproj": "mmproj" in p.lower()})
        for stem, ps in parts.items():
            ps.sort()
            out.append({"file": ps[0][0], "sizeMb": sum(s for _, s, _ in ps) // 2**20, "parts": [p for p, _, _ in ps],
                        "sha256": [o for _, _, o in ps], "quant": gguf.quant(stem + ".gguf", {}), "mmproj": False})
        out.sort(key=lambda x: (x["mmproj"], x["sizeMb"]))
        best = best_fit(out, vram_mb)
        for f in out:
            f["best"] = f["file"] == best
            f["local"] = os.path.exists(self.target(repo, f["parts"][0]))
        return out

    # ---- downloads -----------------------------------------------------------------------------------------
    def target(self, repo: str, part: str) -> str:
        return os.path.join(self.models_dir, *repo.split("/"), *part.split("/"))

    def download(self, repo: str, file: str) -> dict:
        found = next((f for f in self.files(repo) if f["file"] == file), None)
        if found is None:
            raise ValueError(f"{repo} has no file {file}")
        live = next((d for d in self.downloads.values() if d["repo"] == repo and d["file"] == file
                     and d["state"] in ("running", "verifying")), None)
        if live:
            return dict(live)
        d = {"id": uuid.uuid4().hex[:10], "repo": repo, "file": file, "parts": found["parts"], "sha256": found["sha256"],
             "dest": os.path.join(self.models_dir, *repo.split("/")), "totalMb": found["sizeMb"], "doneMb": 0,
             "state": "running", "error": "", "speedMbS": 0.0, "etaS": None, "note": "", "started": time.time()}
        self.downloads[d["id"]] = d
        self._start(d)
        return self._view(d)

    def _start(self, d: dict) -> None:
        d["state"], d["error"] = "running", ""
        self._persist()
        threading.Thread(target=self._fetch, args=(d,), daemon=True, name="store-download").start()
        self._emit({"type": "models.download", "download": self._view(d)})

    def _part(self, d: dict, part: str, tmp: str, http, prog: dict) -> None:
        """One file (or split part) into its .part file, from the byte it holds (an HTTP Range request)."""
        have = os.path.getsize(tmp) if os.path.exists(tmp) else 0
        headers = {**self._auth(), **({"Range": f"bytes={have}-"} if have else {})}
        with http.stream("GET", f"{HF_URL}/{d['repo']}/resolve/main/{part}", headers=headers) as r:
            if r.status_code in (401, 403):
                raise GatedError("this model is gated: accept its terms on Hugging Face and add your token")
            if r.status_code == 416 and have:                 # the part is already whole
                return
            r.raise_for_status()
            if have and r.status_code != 206:                 # the server would not resume: start the part over
                prog["done"] -= have
                have = 0
            d["note"] = ""
            with open(tmp, "ab" if have else "wb") as out:
                for chunk in r.iter_bytes(CHUNK):
                    if d["state"] in ("cancelled", "paused"):
                        raise InterruptedError
                    out.write(chunk)
                    prog["done"] += len(chunk)
                    now = time.time()
                    prog["window"].append((now, prog["done"]))
                    d["doneMb"] = prog["done"] // 2**20
                    if now - prog["last"] > 0.5:
                        prog["last"] = now
                        (t0, b0) = prog["window"][0]
                        rate = (prog["done"] - b0) / max(1e-6, now - t0)
                        d["speedMbS"] = round(rate / 2**20, 1)
                        d["etaS"] = int((d["totalMb"] * 2**20 - prog["done"]) / rate) if rate > 0 else None
                        self._emit({"type": "models.download", "download": self._view(d)})

    @staticmethod
    def _view(d: dict) -> dict:
        return {k: v for k, v in d.items() if k != "sha256"}

    def _fetch(self, d: dict) -> None:
        http = self.http()
        prog = {"done": sum(os.path.getsize(p + ".part") if os.path.exists(p + ".part") else os.path.getsize(p) if os.path.exists(p) else 0
                            for p in (self.target(d["repo"], x) for x in d["parts"])),
                "last": 0.0, "window": collections.deque(maxlen=20)}
        try:
            for part in d["parts"]:
                target = self.target(d["repo"], part)
                if os.path.exists(target):
                    continue
                os.makedirs(os.path.dirname(target), exist_ok=True)
                tries = 0
                while True:
                    try:
                        self._part(d, part, target + ".part", http, prog)
                        break
                    except (GatedError, InterruptedError, ValueError):
                        raise
                    except Exception as e:
                        # the line dropped (the peer closed, a timeout, a reset, a 5xx): keep the bytes and go on from there
                        if not _transient(e) or tries >= RETRIES:
                            raise
                        tries += 1
                        wait = min(RETRY_MAX_WAIT_S, 2.0 ** min(tries, 6) / 2)
                        d["note"] = f"Connection dropped; picking up from {prog['done'] // 2**20} MB (try {tries})"
                        d["speedMbS"], d["etaS"] = 0.0, None
                        self._emit({"type": "models.download", "download": self._view(d)})
                        end = time.time() + wait
                        while time.time() < end:
                            if d["state"] in ("cancelled", "paused"):
                                raise InterruptedError
                            time.sleep(0.1)
                d["note"] = ""
                os.replace(target + ".part", target)
            if VERIFY and any(d.get("sha256") or []):
                d["state"], d["speedMbS"], d["etaS"] = "verifying", 0.0, None
                self._emit({"type": "models.download", "download": self._view(d)})
                for part, want in zip(d["parts"], d["sha256"]):
                    if want and _sha256(self.target(d["repo"], part)) != want:
                        os.remove(self.target(d["repo"], part))
                        raise ValueError(f"{part} did not match Hugging Face's checksum; it was removed, download it again")
            d["state"], d["etaS"], d["speedMbS"] = "done", 0, 0.0
            d["path"] = self.target(d["repo"], d["parts"][0])
        except InterruptedError:
            if d["state"] == "cancelled":
                for part in d["parts"]:
                    tmp = self.target(d["repo"], part) + ".part"
                    if os.path.exists(tmp):
                        try:
                            os.remove(tmp)
                        except OSError:
                            pass
        except Exception as e:
            d["state"], d["error"] = "error", str(e) if isinstance(e, ValueError) else f"{type(e).__name__}: {e}"
        finally:
            self._persist()
            self._emit({"type": "models.download", "download": self._view(d)})

    def pause(self, id: str) -> dict:
        d = self._d(id)
        if d["state"] == "running":
            d["state"] = "paused"
        return self._view(d)

    def resume(self, id: str) -> dict:
        d = self._d(id)
        if d["state"] in ("paused", "error"):
            self._start(d)
        return self._view(d)

    def cancel(self, id: str) -> dict:
        d = self._d(id)
        if d["state"] in ("running", "paused", "error"):
            was = d["state"]
            d["state"] = "cancelled"
            if was != "running":                 # no thread to clean up after itself
                for part in d["parts"]:
                    tmp = self.target(d["repo"], part) + ".part"
                    if os.path.exists(tmp):
                        os.remove(tmp)
            self._persist()
            self._emit({"type": "models.download", "download": self._view(d)})
        return self._view(d)

    def _d(self, id: str) -> dict:
        d = self.downloads.get(id)
        if d is None:
            raise ValueError(f"no download {id}")
        return d

    def list(self) -> list[dict]:
        return [self._view(d) for d in self.downloads.values()]

    def close(self) -> None:
        for d in self.downloads.values():
            if d["state"] == "running":
                d["state"] = "paused"


def _check(repo: str) -> None:
    if not re.fullmatch(r"[\w.-]+/[\w.-]+", repo or ""):
        raise ValueError("a Hugging Face repo is owner/name")


def _size_label(repo: str, tags: list[str]) -> str:
    m = re.search(r"(?i)(?:^|[-_/])(\d+(?:\.\d+)?)\s*([BM])(?=[-_]|$)", repo.split("/")[-1])
    return f"{m.group(1)}{m.group(2).upper()}" if m else ""


def best_fit(files: list[dict], vram_mb: int) -> str | None:
    """The largest model file that leaves FIT_HEADROOM_MB of the GPU free (else the smallest file)."""
    models = [f for f in files if not f["mmproj"]]
    if not models:
        return None
    if not vram_mb:
        return min(models, key=lambda f: abs(f["sizeMb"] - 4500))["file"]     # no GPU: a mid-size quant
    fits = [f for f in models if f["sizeMb"] + FIT_HEADROOM_MB <= vram_mb]
    return (max(fits, key=lambda f: f["sizeMb"]) if fits else min(models, key=lambda f: f["sizeMb"]))["file"]


def _sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 22), b""):
            h.update(b)
    return h.hexdigest()


def _transient(e: Exception) -> bool:
    """A dropped connection worth picking up again, not a refusal."""
    if isinstance(e, (ConnectionError, TimeoutError)):
        return True
    mod, name = type(e).__module__, type(e).__name__
    if mod.startswith("httpx") or mod.startswith("httpcore"):
        if name == "HTTPStatusError":
            code = getattr(getattr(e, "response", None), "status_code", 0)
            return code >= 500 or code in (408, 429)
        return True                       # RemoteProtocolError, ReadTimeout, ConnectError, ReadError…
    return isinstance(e, OSError) and not isinstance(e, (FileNotFoundError, PermissionError))

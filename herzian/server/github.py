"""Reading GitHub releases (backend and app updates, the llama.cpp runtime).

Without a token GitHub allows 60 API calls an hour per network, shared by every computer behind it, and a private
repository's releases cannot be read at all. A token (HERZIAN_GITHUB_TOKEN: the app passes the one it was built with,
or put one in .env.local or Settings > Environment) lifts that to 5000 an hour and reads private releases. Assets are
then fetched through the API, the only way a private one can be downloaded."""
from __future__ import annotations

import os
import time

from Core.config import setting

GITHUB_TOKEN = setting("HERZIAN_GITHUB_TOKEN", "", "GitHub token for reading releases (raises the hourly limit, reads a private repo); keep it in .env.local, never in .env.")
API_VERSION = "2022-11-28"


def token() -> str:
    return (os.environ.get("HERZIAN_GITHUB_TOKEN") or str(GITHUB_TOKEN or "")).strip()


def headers(accept: str = "application/vnd.github+json") -> dict:
    h = {"Accept": accept, "X-GitHub-Api-Version": API_VERSION}
    if token():
        h["Authorization"] = f"Bearer {token()}"
    return h


def asset(a: dict) -> tuple[str, dict]:
    """Where to download a release asset from, and with which headers. With a token: the API (works for a private
    repository; the redirect to storage drops the token, as httpx does across hosts). Without: the public link."""
    if token() and a.get("url"):
        return a["url"], headers("application/octet-stream")
    return a["browser_download_url"], {}


def explain(e: Exception) -> str:
    """A GitHub failure in words a person can act on."""
    r = getattr(e, "response", None)
    code = getattr(r, "status_code", 0)
    if code in (403, 429) and r is not None and r.headers.get("x-ratelimit-remaining") == "0":
        reset = r.headers.get("x-ratelimit-reset", "")
        when = time.strftime("%H:%M", time.localtime(int(reset))) if reset.isdigit() else "within the hour"
        tip = "" if token() else "; a GitHub token (HERZIAN_GITHUB_TOKEN) lifts the limit"
        return f"GitHub's hourly limit for this network is used up; it resets at {when}{tip}"
    if code == 401:
        return "GitHub refused the token (HERZIAN_GITHUB_TOKEN): it is wrong or has expired"
    if code == 404:
        return ("the release could not be found" if token()
                else "the release could not be found; a private repository needs a GitHub token (HERZIAN_GITHUB_TOKEN)")
    if code:
        return f"GitHub refused the request ({code})"
    return f"{type(e).__name__}: {e}"

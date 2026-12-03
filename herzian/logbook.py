"""Logs the Models page shows beside llama-server's own: every network request the backend makes, the specialist
servers' output, and everything else (Python logging, stdout and stderr).

Each channel is a ring of recent lines with a running count, read with `read(channel, since)` like the runner's log.
`install()` hooks the sources once, when the sidecar serves; tests never call it. Secrets never reach a log line:
request URLs lose their query strings, and headers and bodies are not recorded.
"""
from __future__ import annotations

import logging
import sys
import threading
import time
from collections import deque
from urllib.parse import urlsplit

from Core.config import setting

LOG_LINES = setting("HERZIAN_LOG_LINES", 2000, "Lines each log on the Models page keeps (network, specialists, everything else).")

CHANNELS = ("network", "specialists", "app")


class Channel:
    def __init__(self, size: int):
        self.lines: deque[str] = deque(maxlen=size)
        self.n = 0
        self.lock = threading.Lock()

    def add(self, line: str) -> None:
        stamp = time.strftime("%H:%M:%S")
        with self.lock:
            for part in str(line).rstrip("\r\n").splitlines() or [""]:
                self.lines.append(f"{stamp} {part}")
                self.n += 1

    def read(self, since: int = 0) -> dict:
        with self.lock:
            lines = list(self.lines)
            first = self.n - len(lines)
        return {"lines": lines[max(0, int(since) - first):], "next": self.n}


BOOK = {c: Channel(int(LOG_LINES)) for c in CHANNELS}


def add(channel: str, line: str) -> None:
    ch = BOOK.get(channel)
    if ch is not None:
        ch.add(line)


def read(channel: str, since: int = 0) -> dict:
    if channel not in BOOK:
        raise ValueError(f"no log {channel!r}")
    return BOOK[channel].read(since)


def safe_url(url) -> str:
    """scheme://host/path, never the query (keys sometimes travel there)."""
    try:
        u = urlsplit(str(url))
        return f"{u.scheme}://{u.hostname or ''}{':' + str(u.port) if u.port else ''}{u.path or '/'}" + ("?…" if u.query else "")
    except Exception:
        return "?"


def net(method: str, url, status, ms: float, err: str = "") -> None:
    add("network", f"{method:<6} {status if status is not None else '---'} {ms:7.0f} ms  {safe_url(url)}" + (f"  ({err})" if err else ""))


# ---- sources ---------------------------------------------------------------------------------------------------
class _Handler(logging.Handler):
    def emit(self, record: logging.LogRecord) -> None:
        try:
            add("app", f"{record.levelname:<7} {record.name}: {record.getMessage()}")
        except Exception:
            pass


class _Tee:
    """stdout or stderr: still printed, and kept in "everything else" line by line."""

    def __init__(self, stream, tag: str):
        self.stream, self.tag, self.buf = stream, tag, ""

    def write(self, s) -> int:
        try:
            n = self.stream.write(s) if self.stream is not None else len(s)
        except Exception:
            n = len(s)
        self.buf += str(s)
        while "\n" in self.buf:
            line, self.buf = self.buf.split("\n", 1)
            if line.strip():
                add("app", f"[{self.tag}] {line}")
        return n

    def flush(self) -> None:
        try:
            if self.stream is not None:
                self.stream.flush()
        except Exception:
            pass

    def __getattr__(self, k):
        return getattr(self.stream, k)


def _hook_httpx() -> None:
    try:
        import httpx
    except Exception:
        return
    for cls in (httpx.Client, httpx.AsyncClient):
        orig = cls.send
        if getattr(orig, "_logbook", False):
            continue
        if cls is httpx.Client:
            def send(self, request, *a, _orig=orig, **k):
                t = time.monotonic()
                try:
                    r = _orig(self, request, *a, **k)
                except Exception as e:
                    net(request.method, request.url, None, (time.monotonic() - t) * 1000, type(e).__name__)
                    raise
                net(request.method, request.url, r.status_code, (time.monotonic() - t) * 1000)
                return r
        else:
            async def send(self, request, *a, _orig=orig, **k):
                t = time.monotonic()
                try:
                    r = await _orig(self, request, *a, **k)
                except Exception as e:
                    net(request.method, request.url, None, (time.monotonic() - t) * 1000, type(e).__name__)
                    raise
                net(request.method, request.url, r.status_code, (time.monotonic() - t) * 1000)
                return r
        send._logbook = True
        cls.send = send


def _hook_http_client() -> None:
    """urllib and anything else on http.client (model downloads, Hugging Face, plugins)."""
    import http.client as hc
    if getattr(hc.HTTPConnection.getresponse, "_logbook", False):
        return
    put, get = hc.HTTPConnection.putrequest, hc.HTTPConnection.getresponse

    def putrequest(self, method, url, *a, **k):
        self._lb = (method, url, time.monotonic())
        return put(self, method, url, *a, **k)

    def getresponse(self, *a, **k):
        method, url, t = getattr(self, "_lb", ("?", "", time.monotonic()))
        scheme = "https" if isinstance(self, hc.HTTPSConnection) else "http"
        full = url if "://" in str(url) else f"{scheme}://{self.host}:{self.port}{url}"
        try:
            r = get(self, *a, **k)
        except Exception as e:
            net(method, full, None, (time.monotonic() - t) * 1000, type(e).__name__)
            raise
        net(method, full, r.status, (time.monotonic() - t) * 1000)
        return r
    getresponse._logbook = True
    hc.HTTPConnection.putrequest, hc.HTTPConnection.getresponse = putrequest, getresponse


_installed = False


def install() -> None:
    """Hook every source once (the sidecar calls this when it starts serving)."""
    global _installed
    if _installed:
        return
    _installed = True
    root = logging.getLogger()
    was = root.getEffectiveLevel()
    for h in root.handlers:                           # the console keeps showing only what it showed before
        if h.level == logging.NOTSET:
            h.setLevel(was)
    root.addHandler(_Handler(level=logging.INFO))
    root.setLevel(min(was, logging.INFO))
    sys.stdout = _Tee(sys.stdout, "stdout")
    sys.stderr = _Tee(sys.stderr, "stderr")
    _hook_httpx()
    _hook_http_client()

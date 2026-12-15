"""The sidecar: JSON-RPC 2.0 over a local WebSocket (ws://127.0.0.1:7841 by default).

Requests are {"jsonrpc":"2.0","id":n,"method":..,"params":..}; replies carry `result`
or `error`. Server -> client notifications are {"jsonrpc":"2.0","method":"event",
"params":AppEvent}, sent to connections that subscribed (`events.subscribe`): `{}` for
app-wide events, `{sessionId}` for one session's. Blocking methods run in a thread so
one slow call never stalls the socket."""
from __future__ import annotations

import asyncio
import json
import logging
import threading
import time

from Core.config import setting

from .backend import Backend, RpcError

HOST = setting("HERZIAN_HOST", "127.0.0.1", "Address the Herzian Code sidecar listens on (keep it local).")
PORT = setting("HERZIAN_PORT", 7841, "Port the Herzian Code sidecar listens on.")
WORKERS = setting("HERZIAN_RPC_WORKERS", 64, "Threads the sidecar answers calls on at once (each call gets its own).")
FIRST_RUN_NOTICE_S = setting("HERZIAN_FIRST_RUN_NOTICE_S", 5.0, "Seconds the boot screen shows why a first-run model download failed before booting on.")
MAX_MESSAGE_MB = setting("HERZIAN_RPC_MAX_MB", 300, "Largest message the sidecar takes, in MB (a pasted or dropped file travels as one).")
RPC_ORIGINS = setting("HERZIAN_RPC_ORIGINS", "tauri://localhost,http://tauri.localhost,https://tauri.localhost,http://localhost:1430,http://127.0.0.1:1430",
                      "Comma-separated browser origins allowed to open the sidecar socket (the desktop app's webview and its dev server). "
                      "Connections without an Origin header (native clients) are allowed; any other web page is refused.")
RPC_TOKEN = setting("HERZIAN_RPC_TOKEN", "", "Shared secret a client must send as ?token=... (required when HERZIAN_HOST is not a loopback address).")

LOOPBACK_HOSTS = ("127.0.0.1", "localhost", "::1")


def origin_ok(origin: str | None) -> bool:
    """A browser page may open the socket only from the desktop app's own origins: a site the person happens to
    visit must never reach a local process that can edit files and start programs."""
    if not origin:
        return True
    allowed = {o.strip().rstrip("/").lower() for o in str(RPC_ORIGINS).split(",") if o.strip()}
    return origin.strip().rstrip("/").lower() in allowed


def token_ok(path: str, need: str) -> bool:
    if not need:
        return True
    import hmac
    from urllib.parse import parse_qs, urlparse
    got = (parse_qs(urlparse(path or "").query).get("token") or [""])[0]
    return hmac.compare_digest(got.encode(), need.encode())


def _request_of(ws):
    """(path, Origin header) across websockets versions."""
    req = getattr(ws, "request", None)
    if req is not None:
        return getattr(req, "path", "") or "", req.headers.get("Origin")
    return getattr(ws, "path", "") or "", (getattr(ws, "request_headers", None) or {}).get("Origin")

log = logging.getLogger("alpha.code.server")


class ProbeFilter(logging.Filter):
    """A bare TCP connect or HEAD request (the desktop app checking the port) is not an error."""

    def filter(self, record: logging.LogRecord) -> bool:
        return record.getMessage() != "opening handshake failed"


logging.getLogger("websockets.server").addFilter(ProbeFilter())
APP_WIDE = ("session.summary", "task", "download", "settings.changed", "notify", "app.ready", "app.boot",
            "connectors.changed", "alpha.mind", "models.status", "models.download", "dev.status")
BOOTING = -32001


class Hub:
    def __init__(self):
        self.loop: asyncio.AbstractEventLoop | None = None
        self.conns: dict = {}                 # websocket -> {"app": bool, "sessions": set}
        self.backend: Backend | None = None   # None while the mind is still loading
        self.stage = "starting"
        self.progress: dict | None = None       # a first-run download: {message, file, done, total, error}

    def emit(self, event: dict, session_id: str | None = None) -> None:
        """Called from any thread."""
        if self.loop is None:
            return
        text = json.dumps({"jsonrpc": "2.0", "method": "event", "params": event})
        self.loop.call_soon_threadsafe(self._send_all, text, event.get("type", ""), session_id or event.get("sessionId"))

    def _send_all(self, text: str, kind: str, sid: str | None) -> None:
        for ws, sub in list(self.conns.items()):
            if (sid and sid in sub["sessions"]) or (sub["app"] and (kind in APP_WIDE or not sid)):
                asyncio.ensure_future(self._send(ws, text))

    @staticmethod
    async def _send(ws, text: str) -> None:
        try:
            await ws.send(text)
        except Exception:
            pass


async def _handle(ws, hub: Hub, token: str = "") -> None:
    from .. import logbook
    peer = ":".join(str(x) for x in (getattr(ws, "remote_address", None) or ("?",))[:2])
    path, origin = _request_of(ws)
    if not origin_ok(origin) or not token_ok(path, token):
        logbook.add("network", f"WS     refused app connection from {peer} (origin {origin or '-'})")
        log.warning("refused a connection from %s (origin %s)", peer, origin)
        await ws.close(code=1008, reason="not allowed")
        return
    hub.conns[ws] = {"app": False, "sessions": set()}
    pending: set[asyncio.Task] = set()
    logbook.add("network", f"WS     open    app connection from {peer}")
    try:
        async for raw in ws:
            try:
                req = json.loads(raw)
            except ValueError:
                await ws.send(json.dumps({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "parse error"}}))
                continue
            rid, method, params = req.get("id"), req.get("method", ""), req.get("params") or {}
            if method == "events.subscribe":
                sub = hub.conns[ws]
                if params.get("sessionId"):
                    sub["sessions"].add(params["sessionId"])
                else:
                    sub["app"] = True
                await ws.send(json.dumps({"jsonrpc": "2.0", "id": rid, "result": {}}))
                continue
            if method == "app.status":
                await ws.send(json.dumps({"jsonrpc": "2.0", "id": rid,
                                          "result": {"ready": hub.backend is not None, "stage": hub.stage,
                                                     "progress": hub.progress}}))
                continue
            backend = hub.backend
            if backend is None:
                await ws.send(json.dumps({"jsonrpc": "2.0", "id": rid,
                                          "error": {"code": BOOTING, "message": f"Alpha is booting: {hub.stage}"}}))
                continue
            # Each call runs on its own worker thread and answers when it is done: a slow one (a Hugging Face
            # search, a cortex probe, a big file) never holds up the calls behind it, so the window never waits.
            t = asyncio.create_task(_answer(ws, backend, rid, method, params))
            pending.add(t)
            t.add_done_callback(pending.discard)
    finally:
        hub.conns.pop(ws, None)
        logbook.add("network", f"WS     closed  app connection from {peer}")


async def _answer(ws, backend, rid, method: str, params: dict) -> None:
    try:
        result = await asyncio.to_thread(backend.call, method, params)
        reply = {"jsonrpc": "2.0", "id": rid, "result": result}
    except RpcError as e:
        log.warning("method %s refused: %s", method, e)
        reply = {"jsonrpc": "2.0", "id": rid, "error": {"code": e.code, "message": str(e)}}
    except Exception as e:                      # a bug in one method never kills the sidecar
        log.exception("method %s failed", method)
        reply = {"jsonrpc": "2.0", "id": rid, "error": {"code": -32603, "message": f"{type(e).__name__}: {e}"}}
    try:
        await ws.send(json.dumps(reply, default=str))
    except Exception:                           # the window closed while the call ran
        pass


async def serve_async(host: str = HOST, port: int = PORT, backend=None, ready=None) -> None:
    """Listen at once; load the mind (`backend`, or a factory for one) in a thread. Until it is
    loaded, `app.status` says what is booting and every other method answers BOOTING."""
    import websockets
    from concurrent.futures import ThreadPoolExecutor
    from .. import logbook
    logbook.install()                                 # the Models page's network, specialist and app logs
    hub = Hub()
    hub.loop = asyncio.get_running_loop()
    hub.loop.set_default_executor(ThreadPoolExecutor(max_workers=WORKERS, thread_name_prefix="rpc"))
    make = backend if callable(backend) and not isinstance(backend, Backend) else (lambda: backend or Backend())

    def boot() -> Backend:
        from ..models.bundled import ensure_first_run, first_run_due
        if first_run_due():                           # the first launch: the specialist models, once, with progress
            def progress(p: dict) -> None:
                hub.stage, hub.progress = p["message"], p
                hub.emit({"type": "app.boot", "stage": hub.stage, "progress": p})
            got = ensure_first_run(progress)
            if got["failed"]:
                time.sleep(float(FIRST_RUN_NOTICE_S))  # long enough to read why, then boot without it
            hub.progress = None
        hub.stage = "loading Alpha's memory"
        hub.emit({"type": "app.boot", "stage": hub.stage})
        b = make()
        b._emit = hub.emit
        return b

    token = str(RPC_TOKEN or "")
    if str(host).strip().lower() not in LOOPBACK_HOSTS and not token:
        raise SystemExit(f"refusing to listen on {host}: the sidecar can edit files and run programs; set HERZIAN_RPC_TOKEN "
                         "to a long random secret to listen beyond this computer")
    async with websockets.serve(lambda ws, *_: _handle(ws, hub, token), host, port, max_size=MAX_MESSAGE_MB * 2 ** 20):
        log.info("Herzian Code listening on ws://%s:%s", host, port)
        print(f"Herzian Code listening on ws://{host}:{port}", flush=True)
        if ready is not None:
            ready.set()
        try:
            hub.backend = await asyncio.to_thread(boot)
            hub.stage = "ready"
            hub.emit({"type": "app.ready"})
            print("Herzian Code ready", flush=True)
            threading.Thread(target=getattr(hub.backend, "warm", lambda: None), name="warm-embedder", daemon=True).start()
            await asyncio.Future()
        finally:
            if hub.backend is not None:
                hub.backend.shutdown()


def serve(host: str = HOST, port: int = PORT) -> None:
    try:
        asyncio.run(serve_async(host, port))
    except KeyboardInterrupt:
        pass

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

from Core.config import setting

from .backend import Backend, RpcError

HOST = setting("ALPHA_AC_HOST", "127.0.0.1", "Address the Alpha Code sidecar listens on (keep it local).")
PORT = setting("ALPHA_AC_PORT", 7841, "Port the Alpha Code sidecar listens on.")

log = logging.getLogger("alpha.code.server")


class ProbeFilter(logging.Filter):
    """A bare TCP connect or HEAD request (the desktop app checking the port) is not an error."""

    def filter(self, record: logging.LogRecord) -> bool:
        return record.getMessage() != "opening handshake failed"


logging.getLogger("websockets.server").addFilter(ProbeFilter())
APP_WIDE = ("session.summary", "task", "download", "settings.changed", "notify")


class Hub:
    def __init__(self):
        self.loop: asyncio.AbstractEventLoop | None = None
        self.conns: dict = {}                 # websocket -> {"app": bool, "sessions": set}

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


async def _handle(ws, backend: Backend, hub: Hub) -> None:
    hub.conns[ws] = {"app": False, "sessions": set()}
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
            try:
                result = await asyncio.to_thread(backend.call, method, params)
                reply = {"jsonrpc": "2.0", "id": rid, "result": result}
            except RpcError as e:
                log.warning("method %s refused: %s", method, e)
                reply = {"jsonrpc": "2.0", "id": rid, "error": {"code": e.code, "message": str(e)}}
            except Exception as e:                      # a bug in one method never kills the sidecar
                log.exception("method %s failed", method)
                reply = {"jsonrpc": "2.0", "id": rid, "error": {"code": -32603, "message": f"{type(e).__name__}: {e}"}}
            await ws.send(json.dumps(reply, default=str))
    finally:
        hub.conns.pop(ws, None)


async def serve_async(host: str = HOST, port: int = PORT, backend: Backend | None = None, ready=None) -> None:
    import websockets
    hub = Hub()
    hub.loop = asyncio.get_running_loop()
    backend = backend or Backend()
    backend._emit = hub.emit
    async with websockets.serve(lambda ws: _handle(ws, backend, hub), host, port, max_size=2 ** 24):
        log.info("Alpha Code listening on ws://%s:%s", host, port)
        print(f"Alpha Code listening on ws://{host}:{port}", flush=True)
        if ready is not None:
            ready.set()
        try:
            await asyncio.Future()
        finally:
            backend.shutdown()


def serve(host: str = HOST, port: int = PORT) -> None:
    try:
        asyncio.run(serve_async(host, port))
    except KeyboardInterrupt:
        pass

"""An MCP client: stdio servers (a process Alpha starts) and remote servers (Streamable HTTP, with SSE replies).

Each MCP tool becomes a Tool named mcp__<server>__<tool> that passes through the same permission gate as every
other tool (permission 'run' by default: the server can do anything its process can).

One reader thread per stdio server routes every reply to the request that is waiting for it, so a slow or timed-out
request never steals the next one's answer. The server's stderr is kept (its last lines), so a failed start says why."""
from __future__ import annotations

import collections
import json
import logging
import os
import subprocess
import threading
from concurrent.futures import Future
from dataclasses import dataclass, field

from Core.config import setting

from .procs import Missing, group_kwargs, kill_tree, resolve_argv
from .tools import Tool

TIMEOUT_S = setting("HERZIAN_MCP_TIMEOUT_S", 60.0, "Seconds to wait for an MCP server's answer.")
START_TIMEOUT_S = setting("HERZIAN_MCP_START_TIMEOUT_S", 120.0,
                          "Seconds an MCP server may take to start (npx and uvx download the server the first time).")
PROTOCOL = setting("HERZIAN_MCP_PROTOCOL", "2025-06-18", "MCP protocol version Herzian Code asks for.")
STDERR_LINES = setting("HERZIAN_MCP_STDERR_LINES", 40, "Lines of an MCP server's error output kept to explain a failure.")
RESULT_MAX_CHARS = setting("HERZIAN_MCP_RESULT_MAX_CHARS", 12000, "Characters of one MCP tool result the cortex gets.")
ENV_PASS = setting("HERZIAN_MCP_ENV_PASS",
                   "PATH,PATHEXT,SYSTEMROOT,SYSTEMDRIVE,WINDIR,COMSPEC,TEMP,TMP,TMPDIR,HOME,USERPROFILE,HOMEDRIVE,HOMEPATH,"
                   "APPDATA,LOCALAPPDATA,PROGRAMDATA,PROGRAMFILES,PROGRAMFILES(X86),PROGRAMW6432,COMMONPROGRAMFILES,USERNAME,"
                   "USER,LOGNAME,SHELL,LANG,LANGUAGE,LC_ALL,LC_CTYPE,TERM,TZ,OS,PROCESSOR_ARCHITECTURE,NUMBER_OF_PROCESSORS,"
                   "XDG_CONFIG_HOME,XDG_DATA_HOME,XDG_CACHE_HOME,XDG_RUNTIME_DIR,NODE_EXTRA_CA_CERTS,SSL_CERT_FILE,"
                   "HTTP_PROXY,HTTPS_PROXY,NO_PROXY,http_proxy,https_proxy,no_proxy,NVM_HOME,NVM_SYMLINK,UV_CACHE_DIR",
                   "Environment variables an MCP server process inherits (comma-separated); everything else, API keys "
                   "included, stays out unless the connector's own env sets it.")

log = logging.getLogger("alpha.code.mcp")


class MCPError(RuntimeError):
    pass


@dataclass
class MCPServerConfig:
    id: str
    name: str
    command: str = ""
    args: list[str] = field(default_factory=list)
    env: dict = field(default_factory=dict)
    enabled: bool = True
    perm: str = "run"
    url: str = ""                       # a remote server (Streamable HTTP) instead of a command
    headers: dict = field(default_factory=dict)


def server_env(extra: dict | None = None) -> dict:
    """The environment an MCP server starts with: the allowlisted basics from ours, plus its connector's own values.
    An MCP server is third-party code; it never sees the sidecar's secrets by accident."""
    allow = {k.strip().upper() for k in str(ENV_PASS).split(",") if k.strip()}
    env = {k: v for k, v in os.environ.items() if k.upper() in allow}
    env.update({str(k): str(v) for k, v in (extra or {}).items()})
    return env


def _text_of(res: dict) -> str:
    parts = []
    for c in res.get("content", []) or []:
        t = c.get("type")
        if t == "text":
            parts.append(c.get("text", ""))
        elif t == "resource":
            r = c.get("resource") or {}
            parts.append(r.get("text") or f"[resource {r.get('uri', '')}]")
        elif t == "image":
            parts.append(f"[image {c.get('mimeType', '')}]")
        elif t == "resource_link":
            parts.append(f"[{c.get('name', 'link')}: {c.get('uri', '')}]")
    if not parts and res.get("structuredContent") is not None:
        parts.append(json.dumps(res["structuredContent"], indent=1)[:RESULT_MAX_CHARS])
    text = "\n".join(p for p in parts if p)
    return text if len(text) <= RESULT_MAX_CHARS else text[:RESULT_MAX_CHARS] + "\n[... cut]"


class MCPClient:
    def __init__(self, cfg: MCPServerConfig):
        self.cfg = cfg
        self.proc: subprocess.Popen | None = None
        self._id = 0
        self._lock = threading.Lock()
        self._write = threading.Lock()
        self._pending: dict[int, Future] = {}
        self._stderr: collections.deque = collections.deque(maxlen=int(STDERR_LINES))
        self._http = None
        self._session = ""
        self.tools: list[dict] = []
        self.server_info: dict = {}

    # ---- lifecycle --------------------------------------------------------------------
    def start(self) -> "MCPClient":
        if self.cfg.url:
            import httpx
            self._http = httpx.Client(timeout=TIMEOUT_S, headers={"Accept": "application/json, text/event-stream",
                                                                  **self.cfg.headers})
        else:
            if not self.cfg.command:
                raise MCPError(f"{self.cfg.name} has no command or URL")
            try:
                argv = resolve_argv([self.cfg.command, *self.cfg.args])
            except Missing as e:
                raise MCPError(str(e)) from e
            try:
                self.proc = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                             text=True, encoding="utf-8", errors="replace", env=server_env(self.cfg.env),
                                             bufsize=1, **group_kwargs())
            except OSError as e:
                raise MCPError(f"could not start {argv[0]}: {e}") from e
            threading.Thread(target=self._read_out, daemon=True, name=f"mcp-{self.cfg.id}-out").start()
            threading.Thread(target=self._read_err, daemon=True, name=f"mcp-{self.cfg.id}-err").start()
        try:
            init = self.request("initialize", {"protocolVersion": PROTOCOL, "capabilities": {},
                                               "clientInfo": {"name": "alpha-code", "version": "0.2"}},
                                timeout=START_TIMEOUT_S)
            self.server_info = (init or {}).get("serverInfo", {})
            self.notify("notifications/initialized")
            self.tools = self._all_tools()
        except MCPError:
            self.stop()
            raise
        return self

    def _all_tools(self) -> list[dict]:
        out, cursor = [], None
        for _ in range(20):
            res = self.request("tools/list", {"cursor": cursor} if cursor else {}) or {}
            out += res.get("tools", [])
            cursor = res.get("nextCursor")
            if not cursor:
                break
        return out

    def alive(self) -> bool:
        return self._http is not None or (self.proc is not None and self.proc.poll() is None)

    def stop(self) -> None:
        if self.proc is not None:
            kill_tree(self.proc)                 # npx/uvx servers run as a child of a shim: take the tree down
            self.proc = None
        if self._http is not None:
            self._http.close()
            self._http = None
        for f in self._pending.values():
            if not f.done():
                f.set_exception(MCPError(f"{self.cfg.name} stopped"))
        self._pending.clear()

    # ---- stdio ------------------------------------------------------------------------
    def _read_out(self) -> None:
        proc = self.proc
        assert proc is not None and proc.stdout is not None
        for line in proc.stdout:
            line = line.strip()
            if not line:
                continue
            try:
                msg = json.loads(line)
            except ValueError:
                self._stderr.append(line[:300])          # some servers log to stdout
                continue
            self._dispatch(msg)
        why = self.why()
        for f in list(self._pending.values()):
            if not f.done():
                f.set_exception(MCPError(f"{self.cfg.name} exited" + (f": {why}" if why else "")))

    def _read_err(self) -> None:
        proc = self.proc
        assert proc is not None and proc.stderr is not None
        for line in proc.stderr:
            if line.strip():
                self._stderr.append(line.rstrip()[:300])

    def why(self) -> str:
        """The server's last error lines (what it printed before failing)."""
        return " | ".join(list(self._stderr)[-6:])

    def _dispatch(self, msg: dict) -> None:
        if "method" in msg and "id" in msg:              # the server asks us something (ping, roots/list, ...)
            result = {"roots": []} if msg["method"] == "roots/list" else {}
            try:
                self._send({"jsonrpc": "2.0", "id": msg["id"], "result": result})
            except MCPError:
                pass
            return
        f = self._pending.pop(msg.get("id"), None) if "id" in msg else None
        if f is not None and not f.done():
            f.set_result(msg)

    def _send(self, msg: dict) -> None:
        if self.proc is None or self.proc.stdin is None:
            raise MCPError("server not started")
        with self._write:
            try:
                self.proc.stdin.write(json.dumps(msg) + "\n")
                self.proc.stdin.flush()
            except (OSError, ValueError) as e:
                raise MCPError(f"{self.cfg.name} is not running ({self.why() or e})") from e

    # ---- http -------------------------------------------------------------------------
    def _post(self, msg: dict) -> dict | None:
        assert self._http is not None
        headers = {"Mcp-Session-Id": self._session} if self._session else {}
        if self._session:
            headers["MCP-Protocol-Version"] = PROTOCOL
        try:
            r = self._http.post(self.cfg.url, json=msg, headers=headers)
        except Exception as e:
            raise MCPError(f"{self.cfg.name} unreachable: {e}") from e
        if r.headers.get("mcp-session-id"):
            self._session = r.headers["mcp-session-id"]
        if r.status_code in (202, 204) or "id" not in msg:
            return None
        if r.status_code >= 400:
            raise MCPError(f"{self.cfg.name} answered {r.status_code}: {r.text[:200]}")
        if "text/event-stream" in r.headers.get("content-type", ""):
            for line in r.text.splitlines():
                if line.startswith("data:"):
                    try:
                        d = json.loads(line[5:].strip())
                    except ValueError:
                        continue
                    if d.get("id") == msg.get("id"):
                        return d
            raise MCPError(f"{self.cfg.name} sent no answer to {msg.get('method')}")
        return r.json()

    # ---- requests ---------------------------------------------------------------------
    def notify(self, method: str, params: dict | None = None) -> None:
        msg = {"jsonrpc": "2.0", "method": method, **({"params": params} if params else {})}
        if self._http is not None:
            self._post(msg)
        else:
            self._send(msg)

    def request(self, method: str, params: dict, timeout: float | None = None):
        with self._lock:
            self._id += 1
            rid = self._id
        msg = {"jsonrpc": "2.0", "id": rid, "method": method, "params": params}
        if self._http is not None:
            reply = self._post(msg) or {}
        else:
            f: Future = Future()
            self._pending[rid] = f
            self._send(msg)
            try:
                reply = f.result(timeout or TIMEOUT_S)
            except MCPError:
                raise
            except Exception:
                self._pending.pop(rid, None)
                why = self.why()
                raise MCPError(f"{self.cfg.name} did not answer {method} in {timeout or TIMEOUT_S:.0f}s"
                               + (f": {why}" if why else ""))
        if "error" in reply:
            raise MCPError(f"{self.cfg.name}: {reply['error'].get('message')}")
        return reply.get("result")

    def call(self, name: str, arguments: dict) -> str:
        res = self.request("tools/call", {"name": name, "arguments": arguments}) or {}
        text = _text_of(res)
        return ("error: " + text) if res.get("isError") else (text or "(no output)")

    def as_tools(self) -> list[Tool]:
        out = []
        for t in self.tools:
            schema = t.get("inputSchema") or {"type": "object", "properties": {}}
            name = t["name"]

            def fn(ctx, _n=name, **a):
                try:
                    if not self.alive():
                        self.start()
                    return self.call(_n, a)
                except MCPError as e:
                    return f"error: {e}"
            out.append(Tool(f"mcp__{self.cfg.id}__{name}", (t.get("description") or "")[:1024], schema.get("properties", {}),
                            schema.get("required", []), self.cfg.perm, fn, "mcp"))
        return out

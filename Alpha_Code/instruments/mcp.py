"""A minimal MCP client over stdio: start a server process, list its tools, call them.

Each MCP tool becomes a Tool named mcp__<server>__<tool> that passes through the
same permission gate as every other tool (permission 'run' by default: the server
can do anything its process can)."""
from __future__ import annotations

import json
import logging
import os
import subprocess
import threading
from dataclasses import dataclass, field

from Core.config import setting

from .tools import Tool

TIMEOUT_S = setting("ALPHA_AC_MCP_TIMEOUT_S", 60.0, "Seconds to wait for an MCP server's answer.")
PROTOCOL = setting("ALPHA_AC_MCP_PROTOCOL", "2025-06-18", "MCP protocol version Alpha Code asks for.")

log = logging.getLogger("alpha.code.mcp")


class MCPError(RuntimeError):
    pass


@dataclass
class MCPServerConfig:
    id: str
    name: str
    command: str
    args: list[str] = field(default_factory=list)
    env: dict = field(default_factory=dict)
    enabled: bool = True
    perm: str = "run"


class MCPClient:
    def __init__(self, cfg: MCPServerConfig):
        self.cfg = cfg
        self.proc: subprocess.Popen | None = None
        self._id = 0
        self._lock = threading.Lock()
        self.tools: list[dict] = []

    def start(self) -> "MCPClient":
        self.proc = subprocess.Popen([self.cfg.command, *self.cfg.args], stdin=subprocess.PIPE,
                                     stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
                                     encoding="utf-8", env=dict(os.environ, **self.cfg.env), bufsize=1)
        self.request("initialize", {"protocolVersion": PROTOCOL, "capabilities": {},
                                    "clientInfo": {"name": "alpha-code", "version": "0.1"}})
        self._send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        self.tools = (self.request("tools/list", {}) or {}).get("tools", [])
        return self

    def _send(self, msg: dict) -> None:
        if self.proc is None or self.proc.stdin is None:
            raise MCPError("server not started")
        self.proc.stdin.write(json.dumps(msg) + "\n")
        self.proc.stdin.flush()

    def request(self, method: str, params: dict):
        with self._lock:
            self._id += 1
            rid = self._id
            self._send({"jsonrpc": "2.0", "id": rid, "method": method, "params": params})
            result: dict = {}

            def read():
                assert self.proc and self.proc.stdout
                for line in self.proc.stdout:
                    try:
                        msg = json.loads(line)
                    except ValueError:
                        continue
                    if msg.get("id") == rid:
                        result["msg"] = msg
                        return

            t = threading.Thread(target=read, daemon=True)
            t.start()
            t.join(TIMEOUT_S)
            msg = result.get("msg")
            if msg is None:
                raise MCPError(f"{self.cfg.name} did not answer {method}")
            if "error" in msg:
                raise MCPError(f"{self.cfg.name}: {msg['error'].get('message')}")
            return msg.get("result")

    def call(self, name: str, arguments: dict) -> str:
        res = self.request("tools/call", {"name": name, "arguments": arguments}) or {}
        text = "\n".join(c.get("text", "") for c in res.get("content", []) if c.get("type") == "text")
        return ("error: " + text) if res.get("isError") else (text or "(no output)")

    def as_tools(self) -> list[Tool]:
        out = []
        for t in self.tools:
            schema = t.get("inputSchema") or {"type": "object", "properties": {}}
            name = t["name"]

            def fn(ctx, _n=name, **a):
                return self.call(_n, a)
            out.append(Tool(f"mcp__{self.cfg.id}__{name}", t.get("description", ""), schema.get("properties", {}),
                            schema.get("required", []), self.cfg.perm, fn, "mcp"))
        return out

    def stop(self) -> None:
        if self.proc is not None:
            self.proc.kill()
            self.proc = None

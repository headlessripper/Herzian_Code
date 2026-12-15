"""The developer server: Alpha and the model it runs, served to other apps and devices.

- An OpenAI-compatible API (/v1/models, /v1/chat/completions, /v1/completions, /v1/embeddings) that any chat app,
  SDK or tool that speaks OpenAI can use. The model "alpha" is Alpha itself: its memory is recalled for every
  message and what people tell it is remembered. Any other model id goes straight to the model Alpha's runner has
  loaded (llama-server), streaming included.
- API keys the person creates and revokes; only a hash is kept. A request from another device always needs one.
- On this computer only, on the local network, or on the internet through the person's own domain (a reverse proxy
  or port forward they point at it) or a Cloudflare quick tunnel when cloudflared is installed.
- "Expose Web UI": a chat page at / where people on the network (or the domain) talk with Alpha, with an optional
  passcode.
- CORS origins, a per-key rate limit, a request log, and usage counts per key."""
from __future__ import annotations

import collections
import hashlib
import http.server
import json
import os
import re
import secrets
import shutil
import socket
import socketserver
import subprocess
import threading
import time
import uuid
from ipaddress import ip_address

from Core.config import setting
from Core.system_msg import render

from ..organs.self import PRINCIPLES
from .webui import PAGE

PORT = setting("HERZIAN_DEV_PORT", 7850, "Port of the developer server (OpenAI-compatible API and web chat).")
LOG_LINES = setting("HERZIAN_DEV_LOG", 300, "Requests the developer server keeps in its log.")
RATE_PER_MIN = setting("HERZIAN_DEV_RATE_PER_MIN", 120, "Requests a minute one API key (or one device) may make.")
MAX_BODY = setting("HERZIAN_DEV_MAX_BODY", 64 << 20, "Largest request body the developer server reads, in bytes (web UI attachments ride in it).")
WEB_ATTACH_MAX = setting("HERZIAN_WEB_ATTACH_MAX", 8, "Files one web UI message may carry.")
HISTORY = setting("HERZIAN_DEV_HISTORY", 24, "Messages of a conversation sent to the cortex when someone chats with Alpha.")
PROXY_TIMEOUT_S = setting("HERZIAN_DEV_PROXY_TIMEOUT_S", 600.0, "Seconds the developer server waits on the loaded model.")
TUNNEL_WAIT_S = setting("HERZIAN_DEV_TUNNEL_WAIT_S", 30.0, "Seconds to wait for a Cloudflare quick tunnel's address.")
MAX_INFLIGHT = setting("HERZIAN_DEV_MAX_INFLIGHT", 8, "Model requests the developer server handles at once; more get 503 (busy) instead of piling up threads.")

STATE = "devserver.json"
DEFAULTS = {"enabled": False, "lan": True, "port": PORT, "requireKey": True, "webui": False, "domain": "",
            "cors": "*", "remember": True, "rate": RATE_PER_MIN}
ALPHA_MODEL = "alpha"


def _hash(s: str) -> str:
    return hashlib.sha256(s.encode()).hexdigest()


def primary_ip() -> str:
    """The address the router gave this computer (the one its default route goes out on, e.g. 192.168.0.168):
    what other devices on the network reach it at. Nothing is sent; a UDP connect only picks the route."""
    for probe in ("8.8.8.8", "10.255.255.255"):
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                s.connect((probe, 80))
                ip = s.getsockname()[0]
                if ip and not ip.startswith(("127.", "0.", "169.254.")):
                    return ip
        except OSError:
            continue
    return ""


def lan_addresses() -> list[str]:
    """This computer's network addresses, the router-given one first (virtual adapters such as WSL or
    Hyper-V come after it, so they are never the one shown)."""
    out = set()
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            out.add(info[4][0])
    except OSError:
        pass
    first = primary_ip()
    rest = sorted(a for a in out if a != first and not a.startswith(("127.", "169.254.")))
    return ([first] if first else []) + rest


def _loopback(addr: str) -> bool:
    try:
        return ip_address(addr.split("%")[0]).is_loopback
    except ValueError:
        return False


class _Server(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    allow_reuse_address = False


class DevServer:
    def __init__(self, backend, home: str):
        self.b = backend
        self.home = home
        self.path = os.path.join(home, STATE)
        st = _load(self.path)
        self.config = {**DEFAULTS, **(st.get("config") or {})}
        if st.get("v", 1) < 2:                  # saved before the network became the default: serve on it now
            self.config["lan"] = True
        self.keys: list[dict] = st.get("keys") or []
        self.passcode: str = st.get("passcode") or ""            # a hash; "" = the web chat is open
        self.log: collections.deque[dict] = collections.deque(maxlen=LOG_LINES)
        self.log_n = 0
        self.httpd: _Server | None = None
        self.error = ""
        self.started = 0.0
        self.tunnel: subprocess.Popen | None = None
        self.tunnel_url = ""
        self.tunnel_error = ""
        self._hits: dict[str, collections.deque] = collections.defaultdict(collections.deque)
        self._lock = threading.RLock()
        self._convos: dict[str, list[dict]] = {}
        self._inflight = threading.BoundedSemaphore(max(1, int(MAX_INFLIGHT)))

    # ---- state ---------------------------------------------------------------------------------------------
    def _save(self) -> None:
        _dump(self.path, {"v": 2, "config": self.config, "keys": self.keys, "passcode": self.passcode})

    def _emit(self) -> None:
        try:
            self.b.emit({"type": "dev.status", "status": self.status()})
        except Exception:
            pass

    def boot(self) -> None:
        if self.config.get("enabled"):
            try:
                self.start()
            except ValueError:
                pass

    def status(self) -> dict:
        port = int(self.config["port"])
        running = self.httpd is not None
        lan = [f"http://{a}:{port}" for a in lan_addresses()] if self.config["lan"] else []
        dom = self.config.get("domain", "").strip().rstrip("/")
        if dom and not re.match(r"^https?://", dom):
            dom = "https://" + dom
        return {"running": running, "error": self.error, "since": self.started if running else None, "config": dict(self.config),
                "local": f"http://127.0.0.1:{port}", "lan": lan, "domain": dom, "tunnel": self.tunnel_url,
                "tunnelError": self.tunnel_error, "tunnelAvailable": bool(shutil.which("cloudflared")),
                "passcode": bool(self.passcode), "keys": [self._key_view(k) for k in self.keys],
                "model": self._local_model() or "", "requests": self.log_n}

    # ---- lifecycle -----------------------------------------------------------------------------------------
    def configure(self, patch: dict) -> dict:
        allowed = set(DEFAULTS)
        bad = set(patch) - allowed
        if bad:
            raise ValueError(f"unknown developer server setting: {', '.join(sorted(bad))}")
        new = {**self.config, **patch}
        try:
            new["port"] = int(new["port"])
            new["rate"] = int(new["rate"])
        except (TypeError, ValueError):
            raise ValueError("port and rate are numbers") from None
        if not 1 <= new["port"] <= 65535:
            raise ValueError("a port is 1 to 65535")
        if new["port"] == 7841:
            raise ValueError("7841 is Herzian Code's own backend; pick another port")
        rebind = self.httpd is not None and (new["port"] != self.config["port"] or new["lan"] != self.config["lan"])
        self.config = new
        self._save()
        if "enabled" in patch:
            self.start() if new["enabled"] else self.stop()
        elif rebind:
            self.stop(keep=True)
            self.start()
        self._emit()
        return self.status()

    def start(self) -> dict:
        with self._lock:
            if self.httpd is not None:
                return self.status()
            host = "0.0.0.0" if self.config["lan"] else "127.0.0.1"
            try:
                self.httpd = _Server((host, int(self.config["port"])), _handler(self))
            except OSError as e:
                self.httpd, self.error = None, f"port {self.config['port']} is busy or not allowed ({e.strerror or e})"
                self._emit()
                raise ValueError(self.error) from None
            self.error, self.started = "", time.time()
            self.config["enabled"] = True
            self._save()
            threading.Thread(target=self.httpd.serve_forever, name="dev-server", daemon=True).start()
        self._emit()
        return self.status()

    def stop(self, keep: bool = False) -> dict:
        with self._lock:
            h, self.httpd = self.httpd, None
            if h is not None:
                h.shutdown()
                h.server_close()
            if not keep:
                self.config["enabled"] = False
                self._save()
                self.set_tunnel(False)
        self._emit()
        return self.status()

    def close(self) -> None:
        h, self.httpd = self.httpd, None
        if h is not None:
            h.shutdown()
            h.server_close()
        if self.tunnel is not None:
            self.tunnel.terminate()

    # ---- the internet: a Cloudflare quick tunnel -------------------------------------------------------------
    def set_tunnel(self, on: bool) -> dict:
        if not on:
            if self.tunnel is not None:
                self.tunnel.terminate()
            self.tunnel, self.tunnel_url, self.tunnel_error = None, "", ""
            self._emit()
            return self.status()
        exe = shutil.which("cloudflared")
        if not exe:
            raise ValueError("install cloudflared (Cloudflare's tunnel client) to get a public address, or use your own domain")
        if self.httpd is None:
            raise ValueError("start the server first")
        if self.tunnel is not None:
            return self.status()
        self.tunnel_error = ""
        self.tunnel = subprocess.Popen([exe, "tunnel", "--no-autoupdate", "--url", f"http://127.0.0.1:{self.config['port']}"],
                                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1,
                                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        threading.Thread(target=self._read_tunnel, args=(self.tunnel,), daemon=True, name="dev-tunnel").start()
        return self.status()

    def _read_tunnel(self, proc: subprocess.Popen) -> None:
        t0 = time.time()
        for line in proc.stdout:            # type: ignore[union-attr]
            m = re.search(r"https://[a-z0-9-]+\.trycloudflare\.com", line)
            if m and not self.tunnel_url:
                self.tunnel_url = m.group(0)
                self._emit()
            if not self.tunnel_url and time.time() - t0 > TUNNEL_WAIT_S:
                self.tunnel_error = "the tunnel did not give an address; check your connection"
                self._emit()
        if self.tunnel is proc:
            self.tunnel, self.tunnel_url = None, ""
            self.tunnel_error = self.tunnel_error or "the tunnel closed"
            self._emit()

    # ---- keys ----------------------------------------------------------------------------------------------
    @staticmethod
    def _key_view(k: dict) -> dict:
        return {x: k.get(x) for x in ("id", "name", "prefix", "created", "lastUsed", "requests", "tokens")}

    def key_create(self, name: str) -> dict:
        name = (name or "").strip()[:60] or "key"
        plain = "sk-alpha-" + secrets.token_urlsafe(24)
        k = {"id": uuid.uuid4().hex[:10], "name": name, "hash": _hash(plain), "prefix": plain[:13] + "…",
             "created": time.time(), "lastUsed": None, "requests": 0, "tokens": 0}
        self.keys.append(k)
        self._save()
        self._emit()
        return {**self._key_view(k), "key": plain}           # the only time the key itself is shown

    def key_revoke(self, id: str) -> dict:
        before = len(self.keys)
        self.keys = [k for k in self.keys if k["id"] != id]
        if len(self.keys) == before:
            raise ValueError(f"no key {id}")
        self._save()
        self._emit()
        return self.status()

    def set_passcode(self, value: str) -> dict:
        self.passcode = _hash(value) if value else ""
        self._save()
        self._emit()
        return self.status()

    def _key_for(self, token: str) -> dict | None:
        h = _hash(token)
        return next((k for k in self.keys if secrets.compare_digest(k["hash"], h)), None)

    def logs(self, since: int = 0) -> dict:
        items = list(self.log)
        first = self.log_n - len(items)
        return {"items": items[max(0, since - first):], "next": self.log_n}

    def _record(self, rec: dict) -> None:
        with self._lock:
            self.log.append(rec)
            self.log_n += 1

    def _rate_ok(self, who: str) -> bool:
        limit = int(self.config.get("rate") or 0)
        if limit <= 0:
            return True
        with self._lock:                         # request threads share the counters
            now, q = time.time(), self._hits[who]
            while q and now - q[0] > 60:
                q.popleft()
            if len(q) >= limit:
                return False
            q.append(now)
            return True

    def _count(self, k: dict, requests: int = 0, tokens: int = 0) -> None:
        with self._lock:
            k["requests"] = int(k.get("requests") or 0) + requests
            k["tokens"] = int(k.get("tokens") or 0) + tokens
            if requests:
                k["lastUsed"] = time.time()

    # ---- the models ----------------------------------------------------------------------------------------
    def _local_port(self) -> int | None:
        st = self.b.runner.status()
        return int(st["port"]) if st.get("state") == "running" and st.get("port") else None

    def _local_model(self) -> str | None:
        st = self.b.runner.status()
        if st.get("state") != "running":
            return None
        name = re.split(r"[\\/]", str(st.get("model") or st.get("name") or "local"))[-1]   # a Windows or POSIX path
        return re.sub(r"\.gguf$", "", name or "local", flags=re.I)

    def models(self) -> list[dict]:
        out = [{"id": ALPHA_MODEL, "object": "model", "created": int(self.started or time.time()), "owned_by": "alpha",
                "description": "Alpha: a synthetic mind with its own memory"}]
        m = self._local_model()
        if m:
            out.append({"id": m, "object": "model", "created": int(time.time()), "owned_by": "local"})
        return out

    def attach(self, files: list, cortex, question: str = "") -> tuple[str, list]:
        """Web UI attachments, read the way the app reads them: (text to add to the message, image parts)."""
        from ..core.artifacts import ArtifactStore, inline_budget
        from ..instruments.attachments import digest, save_upload
        from ..models.specialists import see
        paths = []
        for f in (files or [])[:int(WEB_ATTACH_MAX)]:
            if isinstance(f, dict) and isinstance(f.get("data"), str):
                paths.append(save_upload(os.path.join(self.home, "web"), str(f.get("name") or ""), f["data"]))
        if not paths:
            return "", []
        try:
            window = int(cortex.context_window())
        except Exception:
            window = 0
        blind = bool(getattr(cortex, "blind", False))
        store = ArtifactStore(os.path.join(self.home, "web", "artifacts"))
        d = digest(paths, vision=not blind, store=store, budget_chars=inline_budget(window or 32768),
                   see=(lambda u: see(self.b.models, u)) if blind else None)
        text = d.text
        for it in d.items:            # the web chat has no tools: a big document's parts that answer the question, inline
            a = it.get("artifact") if isinstance(it, dict) else None
            if a and question.strip():
                text += "\n\nThe parts of it that match the question:\n" + store.search(a, question)
        return text, list(d.images)

    def alpha_reply(self, messages: list[dict], who: str, temperature=None, max_tokens=None, sink=None,
                    attachments=None) -> tuple[str, dict]:
        """Alpha answers: its memory recalled for the last message, the conversation sent to its cortex."""
        msgs = [m for m in messages if m.get("role") in ("user", "assistant", "system")]
        last = next((_text(m.get("content")) for m in reversed(msgs) if m.get("role") == "user"), "")
        memory = ""
        try:
            from ..core.memory_runtime import MemoryRuntime
            memory = MemoryRuntime(self.b.mind, self.b.engine, "", who).guide(last) if last else ""
            if memory:
                memory = "What this brings to mind from Alpha's own memory (check before relying on it):\n" + memory
        except Exception:
            try:
                r = self.b.engine.recall(last) if last else {"concepts": [], "memories": []}
                if r["concepts"] or r["memories"]:
                    memory = "What this brings to mind from Alpha's own memory (check before relying on it):\n" + \
                        ("Related: " + ", ".join(r["concepts"]) + "\n" if r["concepts"] else "") + "\n".join(f"- {x}" for x in r["memories"])
            except Exception:
                pass
        sys = render("alpha_code/api_chat", principles="\n".join(f"- {p}" for p in PRINCIPLES), memory=memory)
        extra = [m for m in msgs if m["role"] == "system"]
        convo = [{"role": m["role"], "content": _text(m.get("content"))} for m in msgs if m["role"] != "system"][-HISTORY:]
        if extra:
            sys += "\n\nThe app talking with Alpha adds:\n" + "\n".join(_text(m.get("content")) for m in extra)
        cortex = self.b.cortex(self.b.default_cortex())
        if attachments and convo and convo[-1]["role"] == "user":
            extra_text, images = self.attach(attachments, cortex, last)
            body = convo[-1]["content"] + ("\n\n" + extra_text if extra_text else "")
            convo[-1] = {"role": "user", "content": [{"type": "text", "text": body}, *images] if images else body}
        kw = {}
        if temperature is not None:
            kw["temperature"] = float(temperature)
        if max_tokens:
            kw["max_tokens"] = int(max_tokens)
        from ..instruments.cortex import streaming
        with streaming(sink):                    # sink(kind, piece): the reply as the model writes it
            r = cortex.chat([{"role": "system", "content": sys}] + convo, **kw)
        if self.config.get("remember") and last and self.b.settings.get("alpha.remember") is not False:
            try:
                self.b.engine.told(last, "developer server", who, "api")
            except Exception:
                pass
        u = getattr(r, "usage", None)
        usage = {"prompt_tokens": getattr(u, "prompt_tokens", 0), "completion_tokens": getattr(u, "completion_tokens", 0)}
        usage["total_tokens"] = usage["prompt_tokens"] + usage["completion_tokens"]
        return r.content or "", usage


def _text(c) -> str:
    if isinstance(c, str):
        return c
    if isinstance(c, list):           # OpenAI content parts
        return "\n".join(p.get("text", "") for p in c if isinstance(p, dict) and p.get("type") in ("text", "input_text"))
    return "" if c is None else str(c)


def _load(path: str) -> dict:
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def _dump(path: str, data: dict) -> None:
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        json.dump(data, f, indent=1)
    os.replace(tmp, path)


def _handler(dev: DevServer):
    class H(http.server.BaseHTTPRequestHandler):
        server_version = "AlphaDevServer/1"
        protocol_version = "HTTP/1.1"

        def log_message(self, *a):        # the request log is ours
            pass

        # ---- plumbing ----
        def _cors(self) -> None:
            allow = (dev.config.get("cors") or "").strip()
            origin = self.headers.get("Origin")
            if not origin or not allow:
                return
            ok = allow == "*" or origin in [x.strip() for x in allow.split(",")]
            if ok:
                self.send_header("Access-Control-Allow-Origin", "*" if allow == "*" else origin)
                self.send_header("Access-Control-Allow-Headers", "Authorization, Content-Type, X-Alpha-Passcode")
                self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")

        def _send(self, code: int, body, ctype="application/json") -> None:
            data = body if isinstance(body, bytes) else (json.dumps(body) if not isinstance(body, str) else body).encode()
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self._cors()
            self.end_headers()
            self.wfile.write(data)
            self._code = code

        def _err(self, code: int, msg: str, kind="invalid_request_error") -> None:
            self._send(code, {"error": {"message": msg, "type": kind, "code": code}})

        def _body(self) -> dict | None:
            n = int(self.headers.get("Content-Length") or 0)
            if n > MAX_BODY:
                self._err(413, "the request is too large")
                return None
            try:
                return json.loads(self.rfile.read(n) or b"{}")
            except ValueError:
                self._err(400, "the body is not JSON")
                return None

        def _auth(self, web: bool = False) -> str | None:
            """Who is asking (a key's name, the web chat, or this computer); None after refusing."""
            ip = self.client_address[0]
            if web:
                if not dev.config.get("webui"):
                    self._err(404, "the web chat is off")
                    return None
                code = self.headers.get("X-Alpha-Passcode", "")
                if not dev.passcode and not _loopback(ip):
                    self._err(403, "set a passcode in Herzian Code > Settings > Developer to use the web chat from "
                              "another device", "authentication_error")
                    return None
                if dev.passcode and not secrets.compare_digest(_hash(code), dev.passcode):
                    self._err(401, "wrong passcode", "authentication_error")
                    return None
                who = f"web:{ip}"
            else:
                auth = self.headers.get("Authorization", "")
                token = auth[7:].strip() if auth.lower().startswith("bearer ") else ""
                k = dev._key_for(token) if token else None
                if k is not None:
                    dev._count(k, requests=1)
                    self._key = k
                    who = f"key:{k['name']}"
                elif dev.config.get("requireKey") or not _loopback(ip):
                    self._err(401, "an API key is needed: create one in Herzian Code > Settings > Developer", "authentication_error")
                    return None
                else:
                    who = "local"
            if not dev._rate_ok(who):
                self._err(429, "too many requests; slow down", "rate_limit_error")
                return None
            return who

        def _done(self, t0: float, who: str = "", model: str = "", tokens: int = 0) -> None:
            k = getattr(self, "_key", None)
            if k is not None and tokens:
                dev._count(k, tokens=tokens)
            if k is not None:
                try:
                    dev._save()
                except OSError:
                    pass
            dev._record({"at": time.time(), "ip": self.client_address[0], "who": who, "method": self.command,
                         "path": self.path.split("?")[0], "model": model, "status": getattr(self, "_code", 0),
                         "ms": int((time.time() - t0) * 1000), "tokens": tokens})

        # ---- routes ----
        def do_OPTIONS(self):
            self.send_response(204)
            self._cors()
            self.send_header("Content-Length", "0")
            self.end_headers()

        def do_GET(self):
            t0, path = time.time(), self.path.split("?")[0]
            if path in ("/", "/chat", "/index.html"):
                if not dev.config.get("webui"):
                    self._send(200, {"name": "Alpha developer server", "api": "/v1", "webui": False})
                else:
                    self._send(200, PAGE, "text/html; charset=utf-8")
                return self._done(t0, "web")
            if path == "/health":
                return self._send(200, {"ok": True, "model": dev._local_model() or "", "alpha": True})
            if path == "/ui/info":
                return self._send(200, {"webui": bool(dev.config.get("webui")), "passcode": bool(dev.passcode), "model": dev._local_model() or ""})
            if path == "/v1/models":
                who = self._auth()
                if who is None:
                    return self._done(t0)
                self._send(200, {"object": "list", "data": dev.models()})
                return self._done(t0, who)
            self._err(404, f"no route {path}")
            self._done(t0)

        def do_POST(self):
            t0, path = time.time(), self.path.split("?")[0]
            web = path == "/ui/chat"
            if path not in ("/v1/chat/completions", "/v1/completions", "/v1/embeddings", "/ui/chat"):
                self._err(404, f"no route {path}")
                return self._done(t0)
            who = self._auth(web=web)
            if who is None:
                return self._done(t0)
            body = self._body()
            if body is None:
                return self._done(t0, who)
            model = str(body.get("model") or ALPHA_MODEL) if not web else ALPHA_MODEL
            if not dev._inflight.acquire(blocking=False):       # bounded: a burst gets "busy", not a thread pile-up
                self._err(503, "the server is busy; try again shortly", "server_error")
                return self._done(t0, who, model)
            try:
                if path.endswith("chat/completions") or web:
                    if model.lower() in (ALPHA_MODEL, "alpha-mind", "default") or web:
                        return self._alpha(body, who, t0)
                    return self._proxy(path, body, who, t0, model)
                return self._proxy(path, body, who, t0, model)
            finally:
                dev._inflight.release()

        def _alpha(self, body: dict, who: str, t0: float) -> None:
            msgs = body.get("messages")
            if not isinstance(msgs, list) or not msgs:
                self._err(400, "messages is a list of {role, content}")
                return self._done(t0, who, ALPHA_MODEL)
            if body.get("stream"):
                return self._alpha_stream(body, msgs, who, t0)
            try:
                text, usage = dev.alpha_reply(msgs, who, body.get("temperature"), body.get("max_tokens") or body.get("max_completion_tokens"),
                                              attachments=body.get("attachments") if self.path.startswith("/ui/") else None)
            except Exception as e:
                self._err(503, f"Alpha's cortex is not answering: {e}", "server_error")
                return self._done(t0, who, ALPHA_MODEL)
            cid, created = "chatcmpl-" + uuid.uuid4().hex[:24], int(time.time())
            self._send(200, {"id": cid, "object": "chat.completion", "created": created, "model": ALPHA_MODEL,
                             "choices": [{"index": 0, "message": {"role": "assistant", "content": text}, "finish_reason": "stop"}],
                             "usage": usage})
            self._done(t0, who, ALPHA_MODEL, usage.get("total_tokens", 0))

        def _alpha_stream(self, body: dict, msgs: list, who: str, t0: float) -> None:
            """Real streaming: each piece is sent as the model writes it (the cortex's live sink), not after."""
            import queue as _q
            cid, created = "chatcmpl-" + uuid.uuid4().hex[:24], int(time.time())
            web_ui = self.path.startswith("/ui/")
            pieces: _q.Queue = _q.Queue()
            box: dict = {}

            def sink(kind, piece):
                if kind == "text" and piece:
                    pieces.put(piece)

            def work():
                try:
                    box["text"], box["usage"] = dev.alpha_reply(msgs, who, body.get("temperature"),
                                                                body.get("max_tokens") or body.get("max_completion_tokens"), sink,
                                                                body.get("attachments") if web_ui else None)
                except Exception as e:
                    box["error"] = str(e)
                pieces.put(None)
            threading.Thread(target=work, name="dev-alpha-stream", daemon=True).start()
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Connection", "close")
            self._cors()
            self.end_headers()
            self._code = 200
            self.close_connection = True

            def chunk(delta, finish=None):
                d = {"id": cid, "object": "chat.completion.chunk", "created": created, "model": ALPHA_MODEL,
                     "choices": [{"index": 0, "delta": delta, "finish_reason": finish}]}
                self.wfile.write(f"data: {json.dumps(d)}\n\n".encode())
                self.wfile.flush()
            sent = ""
            try:
                chunk({"role": "assistant", "content": ""})
                while True:
                    p = pieces.get()
                    if p is None:
                        break
                    sent += p
                    chunk({"content": p})
                if "error" in box:
                    err = {"error": {"message": f"Alpha's cortex is not answering: {box['error']}", "type": "server_error"}}
                    self.wfile.write(f"data: {json.dumps(err)}\n\n".encode())
                else:
                    final = box.get("text") or ""
                    if final.startswith(sent) and len(final) > len(sent):   # the backend did not stream (all of it) live
                        chunk({"content": final[len(sent):]})
                    chunk({}, "stop")
                self.wfile.write(b"data: [DONE]\n\n")
                self.wfile.flush()
            except OSError:
                pass
            self._done(t0, who, ALPHA_MODEL, (box.get("usage") or {}).get("total_tokens", 0))

        def _proxy(self, path: str, body: dict, who: str, t0: float, model: str) -> None:
            port = dev._local_port()
            if port is None:
                self._err(503, "no model is loaded: load one in Herzian Code > Models, or use the model \"alpha\"", "server_error")
                return self._done(t0, who, model)
            import httpx
            try:
                with httpx.Client(timeout=PROXY_TIMEOUT_S) as cl, cl.stream("POST", f"http://127.0.0.1:{port}{path}", json=body) as r:
                    self.send_response(r.status_code)
                    self.send_header("Content-Type", r.headers.get("content-type", "application/json"))
                    self.send_header("Connection", "close")
                    self._cors()
                    self.end_headers()
                    self._code = r.status_code
                    self.close_connection = True
                    for b in r.iter_raw():
                        self.wfile.write(b)
                        self.wfile.flush()
            except OSError:
                pass
            except Exception as e:
                if not getattr(self, "_code", 0):
                    self._err(502, f"the loaded model did not answer: {e}", "server_error")
            self._done(t0, who, model)

    return H

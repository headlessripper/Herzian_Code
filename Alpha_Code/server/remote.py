"""Remote Control: steer sessions from a phone on the same network.

A small HTTP page on the LAN (Settings > Code > Remote Control). Each device in Settings >
Your Alpha > Session tokens gets its own link (a random token); without a valid token
nothing answers. The page lists sessions, answers permission asks and sends messages."""
from __future__ import annotations

import json
import secrets
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from Core.config import setting

REMOTE_PORT = setting("ALPHA_AC_REMOTE_PORT", 7843, "Port of the Remote Control page on this network.")
REMOTE_HOST = setting("ALPHA_AC_REMOTE_HOST", "0.0.0.0", "Address the Remote Control page listens on.")

PAGE = """<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Alpha - Remote</title><style>
body{font:15px system-ui,sans-serif;margin:0;background:#0b0b0e;color:#ececf1}header{padding:16px;font-weight:700;font-size:18px}
.s{margin:0 12px 12px;padding:14px;border-radius:14px;background:#17171c;border:1px solid #2a2a31}.t{font-weight:600}
.m{color:#9a9aa6;font-size:13px;margin-top:4px}.ask{margin-top:10px;padding:10px;border-radius:10px;background:#2a2112}
button{font:inherit;border:0;border-radius:10px;padding:8px 12px;margin:6px 6px 0 0;background:#2a2a31;color:#fff}
button.p{background:#f5b544;color:#111}form{display:flex;gap:6px;margin-top:10px}
input{flex:1;font:inherit;padding:8px;border-radius:10px;border:1px solid #2a2a31;background:#0b0b0e;color:#fff}
</style></head><body><header>Alpha</header><main id="m">Loading...</main><script>
const T = new URLSearchParams(location.search).get("t");
const api = (p, b) => fetch(p + "?t=" + encodeURIComponent(T), b ? {method: "POST", headers: {"content-type": "application/json"}, body: JSON.stringify(b)} : {}).then(r => r.json());
const esc = s => String(s == null ? "" : s).replace(/[&<>"]/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;"}[c]));
async function load() {
  const d = await api("/api/sessions"); const m = document.getElementById("m");
  if (d.error) { m.textContent = d.error; return; }
  m.innerHTML = d.sessions.map(s => `<div class="s"><div class="t">${esc(s.title)}</div><div class="m">${esc(s.status)} - ${esc(s.detail)}</div>` +
    s.asks.map(a => `<div class="ask">${esc(a.title)}<div class="m">${esc(a.command)}</div><button class="p" data-s="${esc(s.id)}" data-a="${esc(a.askId)}" data-c="once">Allow once</button><button data-s="${esc(s.id)}" data-a="${esc(a.askId)}" data-c="deny">Deny</button></div>`).join("") +
    `<form data-s="${esc(s.id)}"><input placeholder="Message Alpha"><button class="p">Send</button></form></div>`).join("") || "No sessions.";
}
document.addEventListener("click", async e => { const b = e.target.closest("button[data-a]"); if (!b) return;
  await api("/api/answer", {sessionId: b.dataset.s, askId: b.dataset.a, choice: b.dataset.c}); load(); });
document.addEventListener("submit", async e => { e.preventDefault(); const i = e.target.querySelector("input"); if (!i.value) return;
  await api("/api/send", {sessionId: e.target.dataset.s, text: i.value}); i.value = ""; load(); });
load(); setInterval(load, 4000);
</script></body></html>"""


def lan_ip() -> str:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("192.0.2.1", 9))          # no packet is sent; this picks the LAN interface
            return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"


class Remote:
    def __init__(self, backend, port: int = REMOTE_PORT, host: str = REMOTE_HOST):
        self.b, self.port, self.host = backend, port, host
        self.httpd: ThreadingHTTPServer | None = None

    # tokens: device name -> secret, kept in the backend's home (never in settings)
    def tokens(self) -> dict[str, str]:
        devices = [str(d).strip() for d in (self.b.settings.get("alpha.tokens") or []) if str(d).strip()] or ["This phone"]
        known = self.b.load("remote_tokens.json", {})
        out = {d: known.get(d) or secrets.token_urlsafe(18) for d in devices}
        if out != known:
            self.b.store("remote_tokens.json", out)
        return out

    def links(self) -> list[dict]:
        if self.httpd is None:
            return []
        base = f"http://{lan_ip()}:{self.port}/"
        return [{"device": d, "url": f"{base}?t={t}"} for d, t in self.tokens().items()]

    def running(self) -> bool:
        return self.httpd is not None

    def start(self) -> None:
        if self.httpd is not None:
            return
        remote = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):          # quiet
                pass

            def _ok(self) -> bool:
                t = parse_qs(urlparse(self.path).query).get("t", [""])[0]
                return bool(t) and any(secrets.compare_digest(t, v) for v in remote.tokens().values())

            def _device(self) -> str:
                t = parse_qs(urlparse(self.path).query).get("t", [""])[0]
                return next((d for d, v in remote.tokens().items() if t and secrets.compare_digest(t, v)), "")

            def _send(self, code: int, data: bytes, kind: str) -> None:
                self.send_response(code)
                self.send_header("content-type", kind)
                self.send_header("content-length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def _json(self, code: int, body) -> None:
                self._send(code, json.dumps(body).encode(), "application/json")

            def do_GET(self):
                path = urlparse(self.path).path
                if not self._ok():
                    return self._json(403, {"error": "This link is not valid. Open the link from Alpha's Settings."})
                if path == "/":
                    return self._send(200, PAGE.encode(), "text/html; charset=utf-8")
                if path == "/api/sessions":
                    return self._json(200, {"sessions": remote.sessions()})
                self._json(404, {"error": "not found"})

            def do_POST(self):
                if not self._ok():
                    return self._json(403, {"error": "forbidden"})
                n = int(self.headers.get("content-length") or 0)
                try:
                    body = json.loads(self.rfile.read(n) or b"{}")
                    path = urlparse(self.path).path
                    if path == "/api/answer":
                        remote.b.m_permission_answer(body["sessionId"], body["askId"], body["choice"])
                    elif path == "/api/send":
                        remote.b.m_session_send(body["sessionId"], body["text"], person=self._device())
                    else:
                        return self._json(404, {"error": "not found"})
                    self._json(200, {"ok": True})
                except Exception as e:           # a bad request is answered, never crashes the page
                    self._json(400, {"error": str(e)})

        self.httpd = ThreadingHTTPServer((self.host, self.port), H)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def stop(self) -> None:
        if self.httpd is not None:
            self.httpd.shutdown()
            self.httpd.server_close()
            self.httpd = None

    def sessions(self) -> list[dict]:
        out = []
        for s in sorted(self.b.sessions.values(), key=lambda s: -s.updated):
            if s.archived:
                continue
            asks = [{"askId": t["askId"], "title": t.get("title", ""), "command": t.get("command", "")}
                    for t in s.turns if t.get("kind") == "ask" and "answered" not in t]
            out.append({"id": s.id, "title": s.title, "status": s.status, "detail": s.detail, "asks": asks})
        return out[:30]

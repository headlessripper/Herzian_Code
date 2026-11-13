"""Alpha's own browser: a real Edge or Chrome window Alpha drives over the DevTools protocol (CDP).

Alpha opens pages, reads them as text, clicks, types, scrolls, runs a line of JavaScript, takes a screenshot and
searches the web the way a person does. It uses its own browser profile (never the person's sign-ins), so what it
does stays separate. The window is visible by default so the person can watch; ALPHA_AC_PILOT_HEADLESS hides it.

No extra install: Edge ships with Windows. Chrome, Brave or Chromium work too."""
from __future__ import annotations

import base64
import itertools
import json
import os
import shutil
import socket
import subprocess
import threading
import time
import urllib.parse

from Core.config import setting

HEADLESS = setting("ALPHA_AC_PILOT_HEADLESS", False, "Alpha's browser runs without a window (you cannot watch it).")
BROWSER_PATH = setting("ALPHA_AC_PILOT_BROWSER", "", "Path to the browser Alpha drives (empty: find Edge or Chrome).")
PAGE_CHARS = setting("ALPHA_AC_PILOT_PAGE_CHARS", 9000, "Characters of a page's text Alpha's browser returns.")
LOAD_TIMEOUT_S = setting("ALPHA_AC_PILOT_LOAD_TIMEOUT_S", 30.0, "Seconds to wait for a page to load.")
WINDOW = setting("ALPHA_AC_PILOT_WINDOW", "1280,860", "Size of Alpha's browser window (width,height).")
SEARCH_URL = setting("ALPHA_AC_PILOT_SEARCH", "https://www.bing.com/search?q=", "Where Alpha's browser searches.")


def find_browser() -> str:
    if BROWSER_PATH and os.path.isfile(str(BROWSER_PATH)):
        return str(BROWSER_PATH)
    pf, pf86, local = os.environ.get("ProgramFiles", r"C:\Program Files"), os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"), os.environ.get("LOCALAPPDATA", "")
    for p in (rf"{pf86}\Microsoft\Edge\Application\msedge.exe", rf"{pf}\Microsoft\Edge\Application\msedge.exe",
              rf"{pf}\Google\Chrome\Application\chrome.exe", rf"{pf86}\Google\Chrome\Application\chrome.exe",
              rf"{local}\Google\Chrome\Application\chrome.exe",
              rf"{pf}\BraveSoftware\Brave-Browser\Application\brave.exe",
              "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
              "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge"):
        if p and os.path.isfile(p):
            return p
    for n in ("msedge", "google-chrome", "chromium", "chromium-browser", "chrome"):
        w = shutil.which(n)
        if w:
            return w
    return ""


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class PilotError(RuntimeError):
    pass


# Reads the page as a person sees it: headings, text, links (numbered, so Alpha can click by number) and fields.
_READ_JS = r"""
(() => {
  const vis = e => { const r = e.getBoundingClientRect(); const s = getComputedStyle(e);
    return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none'; };
  window.__alpha = [];
  const out = [];
  const walk = (n) => {
    if (n.nodeType === 3) { const t = n.textContent.replace(/\s+/g, ' ').trim(); if (t) out.push(t); return; }
    if (n.nodeType !== 1) return;
    const tag = n.tagName;
    if (['SCRIPT','STYLE','NOSCRIPT','SVG','TEMPLATE'].includes(tag) || !vis(n)) return;
    if (tag === 'A' || tag === 'BUTTON' || n.getAttribute('role') === 'button' || tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') {
      const i = window.__alpha.push(n) - 1;
      if (tag === 'A') { out.push(`[${i}: link "${(n.innerText||n.title||'').trim().slice(0,80)}" -> ${n.href.slice(0,120)}]`); return; }
      if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') {
        out.push(`[${i}: ${tag.toLowerCase()} ${n.type||''} "${n.name||n.placeholder||n.getAttribute('aria-label')||''}"${n.value ? ' = ' + String(n.value).slice(0,60) : ''}]`); return; }
      out.push(`[${i}: button "${(n.innerText||n.value||n.getAttribute('aria-label')||'').trim().slice(0,60)}"]`); return;
    }
    if (/^H[1-6]$/.test(tag)) { out.push('\n' + '#'.repeat(+tag[1]) + ' ' + n.innerText.trim() + '\n'); return; }
    for (const c of n.childNodes) walk(c);
    if (['P','DIV','LI','TR','SECTION','ARTICLE','BR'].includes(tag)) out.push('\n');
  };
  walk(document.body || document.documentElement);
  return {title: document.title, url: location.href, text: out.join(' ').replace(/ *\n */g, '\n').replace(/\n{3,}/g, '\n\n')};
})()
"""


UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36"


def http_search(query: str, n: int = 10) -> list[dict]:
    """Web results from DuckDuckGo's HTML page, over plain HTTP."""
    import html as _html
    import re
    try:
        import httpx
        r = httpx.post("https://html.duckduckgo.com/html/", data={"q": query}, headers={"User-Agent": UA},
                       timeout=20, follow_redirects=True)
    except Exception:
        return []
    rows = []
    for m in re.finditer(r'<a rel="nofollow" class="result__a" href="([^"]+)">(.*?)</a>.*?<a class="result__snippet"[^>]*>(.*?)</a>',
                         r.text, re.S):
        clean = lambda t: _html.unescape(re.sub(r"<.*?>", "", t)).strip()   # noqa: E731
        rows.append({"url": _html.unescape(m.group(1)), "title": clean(m.group(2)), "snippet": clean(m.group(3))})
        if len(rows) >= n:
            break
    return rows


class Pilot:
    """One browser Alpha drives; started on first use, shared by every session."""
    _inst: "Pilot | None" = None
    _guard = threading.Lock()

    @classmethod
    def get(cls, home: str) -> "Pilot":
        with cls._guard:
            if cls._inst is None or not cls._inst.alive():
                cls._inst = Pilot(home)
            return cls._inst

    def __init__(self, home: str):
        self.profile = os.path.join(home, "browser-profile")
        self.proc: subprocess.Popen | None = None
        self.ws = None
        self.port = 0
        self._ids = itertools.count(1)
        self._lock = threading.Lock()
        self.target = ""

    # ---- lifecycle ------------------------------------------------------------------------------
    def alive(self) -> bool:
        return self.proc is not None and self.proc.poll() is None and self.ws is not None

    def start(self) -> None:
        exe = find_browser()
        if not exe:
            raise PilotError("no Edge or Chrome found; install one, or set ALPHA_AC_PILOT_BROWSER to a browser's path")
        self.port = _free_port()
        os.makedirs(self.profile, exist_ok=True)
        w, _, h = str(WINDOW).partition(",")
        args = [exe, f"--remote-debugging-port={self.port}", f"--user-data-dir={self.profile}", "--no-first-run",
                "--no-default-browser-check", "--disable-features=Translate", f"--window-size={w},{h or 860}",
                "--remote-allow-origins=*", "about:blank"]
        if HEADLESS:
            args.insert(1, "--headless=new")
        self.proc = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        import httpx
        deadline = time.time() + 20
        page = None
        while time.time() < deadline:
            try:
                tabs = httpx.get(f"http://127.0.0.1:{self.port}/json", timeout=2).json()
                page = next((t for t in tabs if t.get("type") == "page"), None)
                if page:
                    break
            except Exception:
                pass
            time.sleep(0.3)
        if not page:
            self.stop()
            raise PilotError("the browser started but did not open its control port")
        from websockets.sync.client import connect
        self.ws = connect(page["webSocketDebuggerUrl"], max_size=64 * 2**20, open_timeout=10)
        self.target = page.get("id", "")
        self.send("Page.enable")
        self.send("Runtime.enable")

    def stop(self) -> None:
        try:
            if self.ws is not None:
                self.ws.close()
        except Exception:
            pass
        self.ws = None
        if self.proc is not None:
            try:
                self.proc.terminate()
            except OSError:
                pass
            self.proc = None

    # ---- CDP --------------------------------------------------------------------------------------
    def send(self, method: str, params: dict | None = None, timeout: float = 30.0) -> dict:
        if self.ws is None:
            self.start()
        with self._lock:
            mid = next(self._ids)
            self.ws.send(json.dumps({"id": mid, "method": method, "params": params or {}}))
            end = time.time() + timeout
            while time.time() < end:
                try:
                    raw = self.ws.recv(timeout=max(0.1, end - time.time()))
                except TimeoutError:
                    break
                msg = json.loads(raw)
                if msg.get("id") == mid:
                    if "error" in msg:
                        raise PilotError(f"{method}: {msg['error'].get('message')}")
                    return msg.get("result", {})
            raise PilotError(f"the browser did not answer {method}")

    def js(self, expr: str, timeout: float = 20.0):
        r = self.send("Runtime.evaluate", {"expression": expr, "returnByValue": True, "awaitPromise": True}, timeout)
        if r.get("exceptionDetails"):
            raise PilotError("script error: " + str(r["exceptionDetails"].get("exception", {}).get("description") or r["exceptionDetails"].get("text"))[:300])
        return (r.get("result") or {}).get("value")

    def _wait_loaded(self) -> None:
        end = time.time() + float(LOAD_TIMEOUT_S)
        while time.time() < end:
            try:
                if self.js("document.readyState", 5) == "complete":
                    time.sleep(0.4)
                    return
            except PilotError:
                pass
            time.sleep(0.3)

    # ---- what Alpha does ------------------------------------------------------------------------
    def open(self, url: str) -> str:
        url = url.strip()
        if not url:
            raise PilotError("a URL is needed")
        if not urllib.parse.urlparse(url).scheme:
            url = ("https://" + url) if "." in url and " " not in url else str(SEARCH_URL) + urllib.parse.quote(url)
        self.send("Page.navigate", {"url": url})
        self._wait_loaded()
        return self.read()

    def read(self) -> str:
        d = self.js(_READ_JS) or {}
        text = d.get("text", "")
        if len(text) > int(PAGE_CHARS):
            text = text[:int(PAGE_CHARS)] + "\n[... more on the page: scroll or read again after acting]"
        return f"{d.get('title', '')}\n{d.get('url', '')}\n\n{text}".strip()

    def click(self, target: str) -> str:
        t = str(target).strip()
        if t.isdigit():
            ok = self.js(f"(() => {{ const e = (window.__alpha||[])[{int(t)}]; if (!e) return false; e.scrollIntoView({{block:'center'}}); e.click(); return true; }})()")
        else:
            q = json.dumps(t)
            ok = self.js(f"""(() => {{ let e = null; try {{ e = document.querySelector({q}); }} catch (_) {{}}
              if (!e) e = [...document.querySelectorAll('a,button,[role=button],input[type=submit],summary,label')]
                .find(x => (x.innerText||x.value||x.getAttribute('aria-label')||'').trim().toLowerCase().includes({q}.toLowerCase()));
              if (!e) return false; e.scrollIntoView({{block:'center'}}); e.click(); return true; }})()""")
        if not ok:
            return f"error: nothing to click matches {t}; read the page and use a [number]"
        time.sleep(0.8)
        self._wait_loaded()
        return self.read()

    def type(self, target: str, text: str, submit: bool = False) -> str:
        t = str(target).strip()
        sel = f"(window.__alpha||[])[{int(t)}]" if t.isdigit() else f"document.querySelector({json.dumps(t)})"
        ok = self.js(f"""(() => {{ const e = {sel}; if (!e) return false; e.focus();
            const set = Object.getOwnPropertyDescriptor(Object.getPrototypeOf(e), 'value')?.set;
            set ? set.call(e, {json.dumps(text)}) : (e.value = {json.dumps(text)});
            e.dispatchEvent(new Event('input', {{bubbles:true}})); e.dispatchEvent(new Event('change', {{bubbles:true}}));
            if ({'true' if submit else 'false'}) {{ if (e.form) e.form.requestSubmit ? e.form.requestSubmit() : e.form.submit();
              else e.dispatchEvent(new KeyboardEvent('keydown', {{key:'Enter', code:'Enter', keyCode:13, bubbles:true}})); }}
            return true; }})()""")
        if not ok:
            return f"error: no field {t}; read the page and use a [number]"
        if submit:
            time.sleep(1.0)
            self._wait_loaded()
            return self.read()
        return f"typed into {t}"

    def scroll(self, down: bool = True) -> str:
        self.js(f"window.scrollBy(0, {'' if down else '-'}window.innerHeight * 0.85)")
        time.sleep(0.4)
        return self.read()

    def back(self) -> str:
        self.js("history.back()")
        time.sleep(0.8)
        self._wait_loaded()
        return self.read()

    def screenshot(self, path: str) -> str:
        r = self.send("Page.captureScreenshot", {"format": "png"})
        with open(path, "wb") as f:
            f.write(base64.b64decode(r.get("data", "")))
        return path

    def search(self, query: str) -> str:
        rows = http_search(query)                 # quick and never blocked as a robot; the browser is the fallback
        if rows:
            return self._render(query, rows)
        rows = []
        for base in dict.fromkeys([str(SEARCH_URL), "https://www.bing.com/search?q=", "https://duckduckgo.com/html/?q="]):
            self.send("Page.navigate", {"url": base + urllib.parse.quote(query)})
            self._wait_loaded()
            rows = self._results()
            if rows:
                break
        if not rows:
            return self.read()
        return self._render(query, rows)

    def _results(self) -> list:
        return self.js(r"""(() => [...document.querySelectorAll('.result, .web-result, [data-testid=result], li.b_algo, div.g')]
          .slice(0, 10).map(r => { const a = r.querySelector('a.result__a, a[data-testid=result-title-a], h2 a, h3 a, a');
            const s = r.querySelector('.result__snippet, [data-result=snippet], .b_caption p, .VwiC3b');
            return a ? {title: a.innerText.trim(), url: a.href, snippet: s ? s.innerText.trim() : ''} : null; }).filter(Boolean))()""") or []

    @staticmethod
    def _render(query: str, rows: list) -> str:
        out = []
        for i, r in enumerate(rows, 1):
            u = r["url"]
            if "duckduckgo.com/l/?" in u:                         # unwrap DuckDuckGo's redirect
                q = urllib.parse.parse_qs(urllib.parse.urlparse(u).query).get("uddg")
                u = q[0] if q else u
            out.append(f"{i}. {r['title']}\n   {u}\n   {r['snippet'][:240]}")
        return f"Results for {query}:\n\n" + "\n".join(out) + "\n\nOpen one with browse(url)."

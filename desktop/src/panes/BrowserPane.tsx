import { useCallback, useEffect, useRef, useState } from "react";
import { useSettings } from "@/store/settings";
import { Icon } from "@/lib/icons";
import {
  browserAvailable, browserBounds, browserHide, browserHistory, browserNavigate, browserOpen, onBrowserBlocked, onBrowserUrl, type Rect,
} from "@/native/browser";
import { useBackend } from "@/rpc/BackendProvider";
import { useSessions } from "@/store/sessions";
import { useUi } from "@/store/ui";
import { openUrl } from "@/native/tauri";

const LOCAL = /^(localhost|127\.0\.0\.1|\[::1\])(:\d+)?$/i;
const SEARCH = "https://duckduckgo.com/?q=";

/** What the address bar typed means: a URL (http for this machine, https elsewhere), or a web search. */
export function toUrl(typed: string) {
  const t = typed.trim();
  if (!t) return "";
  if (/^[a-z][a-z0-9+.-]*:\/\//i.test(t) || /^(about|data):/i.test(t)) return t;
  const host = t.split("/")[0];
  if (LOCAL.test(host)) return `http://${t}`;
  if (/\s/.test(t) || !/^[^\s/]+\.[a-z]{2,}(:\d+)?(\/.*)?$/i.test(t)) return SEARCH + encodeURIComponent(t);
  return `https://${t}`;
}
const isLocal = (url: string) => { try { return LOCAL.test(new URL(url).host); } catch { return false; } };
const QUICK: [string, string][] = [["DuckDuckGo", "https://duckduckgo.com/"], ["GitHub", "https://github.com/"], ["MDN", "https://developer.mozilla.org/"], ["Hugging Face", "https://huggingface.co/"]];

/** Browser.dc.html: address bar, history and the page (a child webview in the app). Every site opens. */
export function BrowserPane({ sessionId }: { sessionId: string }) {
  const session = useSessions(s => s.open[sessionId]);
  const covered = useUi(s => s.modals > 0 || s.overlay != null || s.settingsTab != null || s.panel != null || s.bubbleOpen);
  const desktop = browserAvailable();
  const c = useBackend();
  const [shared, setShared] = useState(false);
  const [loaded, setLoaded] = useState(false);
  const start = session?.browsing?.url ?? "";
  const [url, setUrl] = useState(start);
  const [typed, setTyped] = useState(start);
  const [err, setErr] = useState<string | null>(null);
  const host = useRef<HTMLDivElement>(null);
  const opened = useRef(false);

  useEffect(() => {
    const sync = () => {
      const s = useSettings.getState();
      setShared(s.values["code.keepCookies"] === "shared");
      if (s.loaded) setLoaded(true);
    };
    void useSettings.getState().load(c).finally(() => { sync(); setLoaded(true); });
    sync();
    return useSettings.subscribe(sync);
  }, [c]);

  // The pane's rect, less any part the bubble sits over: the webview is a native layer above the page and
  // would otherwise take the bubble's clicks.
  const rect = useCallback((): Rect | null => {
    const r = host.current?.getBoundingClientRect();
    if (!r) return null;
    let { left, right } = r;
    const b = document.querySelector(".bubble-root")?.getBoundingClientRect();
    if (b && b.width && b.bottom > r.top && b.top < r.bottom && b.right > left && b.left < right) {
      if (b.left + b.width / 2 > r.left + r.width / 2) right = Math.min(right, b.left - 6);
      else left = Math.max(left, b.right + 6);
    }
    return { x: Math.round(left), y: Math.round(r.top), w: Math.max(0, Math.round(right - left)), h: Math.round(r.height) };
  }, []);
  const fail = (e: unknown) => setErr(e instanceof Error ? e.message : String(e));

  // Open the webview once there is a page and the settings are in; keep it on the pane's rect; hide it under modals.
  useEffect(() => {
    if (!desktop || !loaded || !url) return;
    const r = rect();
    if (!r) return;
    if (covered) { void browserHide(sessionId).catch(() => {}); return; }
    void browserOpen(sessionId, url, r, ["*"], shared).then(() => { opened.current = true; setErr(null); }).catch(fail);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [desktop, loaded, covered, sessionId, shared, !url]);

  useEffect(() => {
    if (!desktop) return;
    const place = () => { const r = rect(); if (r) void browserBounds(sessionId, r).catch(() => {}); };
    const ro = new ResizeObserver(place);
    if (host.current) ro.observe(host.current);
    window.addEventListener("alpha:bubble", place);
    const offBlocked = onBrowserBlocked(sessionId, u => setErr(`Could not open ${u}`));
    const offUrl = onBrowserUrl(sessionId, u => { setUrl(u); setTyped(u); setErr(null); });
    return () => { ro.disconnect(); window.removeEventListener("alpha:bubble", place); offBlocked(); offUrl(); void browserHide(sessionId).catch(() => {}); };
  }, [desktop, sessionId, rect]);

  const go = (target: string) => {
    const u = toUrl(target);
    if (!u) return;
    setUrl(u); setTyped(u); setErr(null);
    if (!desktop) return;
    const r = rect();
    if (opened.current) void browserNavigate(sessionId, u).catch(() => (r ? browserOpen(sessionId, u, r, ["*"], shared) : undefined)).catch(fail);
    else if (r && !covered) void browserOpen(sessionId, u, r, ["*"], shared).then(() => { opened.current = true; }).catch(fail);
  };

  return (
    <>
      <div className="dock-sub" style={{ gap: 6 }}>
        <button className="ib sm" type="button" aria-label="Back" disabled={!desktop || !url} onClick={() => void browserHistory(sessionId, -1).catch(fail)}><Icon name="left" size={15} /></button>
        <button className="ib sm" type="button" aria-label="Forward" disabled={!desktop || !url} onClick={() => void browserHistory(sessionId, 1).catch(fail)}><Icon name="right" size={15} /></button>
        <button className="ib sm" type="button" aria-label="Reload" disabled={!desktop || !url} onClick={() => void browserHistory(sessionId, 0).catch(fail)}><Icon name="refresh" size={14} /></button>
        <label className="field row" style={{ flex: 1, height: 30, font: "12px var(--mono)", color: "var(--text-2)", gap: 6 }}>
          <Icon name={url.startsWith("https:") ? "lock" : "globe"} size={12} />
          <input aria-label="Address" value={typed} placeholder="Search the web or type an address" onChange={e => setTyped(e.target.value)}
            onKeyDown={e => { if (e.key === "Enter") go(typed); }} onFocus={e => e.currentTarget.select()}
            style={{ flex: 1, minWidth: 0, border: 0, outline: "none", background: "none", color: "inherit", font: "inherit" }} />
        </label>
        <button className="ib sm" type="button" aria-label="Open in your browser" disabled={!url} onClick={() => void openUrl(url)}><Icon name="external" size={14} /></button>
        <button className="ib sm" type="button" aria-label="Screenshot" onClick={() => useUi.getState().set({ overlay: "screenshot" })}><Icon name="camera" size={15} /></button>
      </div>
      {session?.browsing && (
        <div className="dock-sub" role="status" style={{ gap: 8, color: "var(--text-2)" }}>
          <span className="tag v">Alpha is reading</span>
          <span style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{session.browsing.reading}</span>
        </div>
      )}
      {err && <div className="dock-sub" role="alert" style={{ gap: 8 }}><span className="tag r" style={{ whiteSpace: "normal" }}>{err}</span></div>}
      <div style={{ flex: 1, minHeight: 0, padding: 14, background: "var(--well)", overflow: "hidden", position: "relative" }}>
        <div ref={host} data-testid="browser-host" style={{ height: "100%", borderRadius: 12, overflow: "hidden", background: "var(--card)" }}>
          {!url ? (
            <div className="placeholder col browser-start" style={{ gap: 14, height: "100%" }}>
              <Icon name="globe" size={26} />
              <b>Search the web or open any site</b>
              <span className="row wrap" style={{ gap: 8, justifyContent: "center" }}>
                {QUICK.map(([label, u]) => <button key={u} type="button" className="chip sm" onClick={() => go(u)}>{label}</button>)}
              </span>
            </div>
          ) : !desktop ? (
            isLocal(url)
              ? <iframe title="Page" src={url} style={{ width: "100%", height: "100%", border: 0, background: "#fff" }} />
              : <div className="placeholder col" style={{ height: "100%", gap: 10 }}>Other sites open in the desktop app.
                  <button type="button" className="btn sm" onClick={() => void openUrl(url)}><Icon name="external" size={13} /> Open in your browser</button></div>
          ) : null}
        </div>
      </div>
      <div className="dock-foot" style={{ gap: 8 }}>
        <div className="muted" style={{ fontSize: 12 }}>Every site opens here. Alpha clicks, types and takes screenshots in this browser; sign-ins stay yours.</div>
      </div>
    </>
  );
}

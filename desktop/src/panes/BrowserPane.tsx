import { useCallback, useEffect, useRef, useState } from "react";
import { useSettings } from "@/store/settings";
import { Icon } from "@/lib/icons";
import {
  browserAvailable, browserBounds, browserHide, browserHistory, browserNavigate, browserOpen, onBrowserBlocked, onBrowserUrl, type Rect,
} from "@/native/browser";
import { Confirm } from "@/overlays/Confirm";
import { useBackend } from "@/rpc/BackendProvider";
import { useSessions } from "@/store/sessions";
import { useUi } from "@/store/ui";

const LOCAL = /^(localhost|127\.0\.0\.1|\[::1\])(:\d+)?$/i;

/** What the address bar typed means: a URL (http for this machine, https elsewhere). */
export function toUrl(typed: string) {
  const t = typed.trim();
  if (/^[a-z][a-z0-9+.-]*:/i.test(t)) return t;
  const host = t.split("/")[0];
  return `${LOCAL.test(host) ? "http" : "https"}://${t}`;
}
const hostOf = (url: string) => { try { return new URL(url).hostname; } catch { return ""; } };
const isLocal = (url: string) => { try { return LOCAL.test(new URL(url).host); } catch { return false; } };

/** Browser.dc.html: address bar, history, the page (a child webview in the app), and the allowed sites. */
export function BrowserPane({ sessionId }: { sessionId: string }) {
  const c = useBackend();
  const session = useSessions(s => s.open[sessionId]);
  const covered = useUi(s => s.modals > 0 || s.overlay != null || s.settingsTab != null || s.panel != null);
  const desktop = browserAvailable();
  const [allowed, setAllowed] = useState<string[]>([]);
  const [shared, setShared] = useState(false);
  const [loaded, setLoaded] = useState(false);
  const start = session?.browsing?.url ?? "http://localhost:1430/";
  const [url, setUrl] = useState(start);
  const [typed, setTyped] = useState(start);
  const [blocked, setBlocked] = useState<string | null>(null);
  const [asking, setAsking] = useState<string | null>(null);
  const [adding, setAdding] = useState(false);
  const [newSite, setNewSite] = useState("");
  const host = useRef<HTMLDivElement>(null);
  const opened = useRef(false);

  useEffect(() => {
    // The settings store guards these: the backend can narrow the allowed sites, never add to them.
    const sync = () => {
      const s = useSettings.getState();
      setAllowed((s.values["code.allowedSites"] as string[] | undefined) ?? []);
      setShared(s.values["code.keepCookies"] === "shared");
      if (s.loaded) setLoaded(true);
    };
    void useSettings.getState().load(c).finally(() => { sync(); setLoaded(true); });
    sync();
    return useSettings.subscribe(sync);
  }, [c]);

  const rect = useCallback((): Rect | null => {
    const r = host.current?.getBoundingClientRect();
    return r ? { x: Math.round(r.left), y: Math.round(r.top), w: Math.round(r.width), h: Math.round(r.height) } : null;
  }, []);

  // Open the webview once settings are in, keep it on the pane's rect, hide it when the pane goes or a modal is up.
  useEffect(() => {
    if (!desktop || !loaded) return;
    const r = rect();
    if (!r) return;
    if (covered) { void browserHide(sessionId).catch(() => {}); return; }
    void browserOpen(sessionId, url, r, allowed, shared).then(() => { opened.current = true; }).catch(() => {});
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [desktop, loaded, covered, sessionId, allowed, shared]);

  useEffect(() => {
    if (!desktop) return;
    const ro = new ResizeObserver(() => { const r = rect(); if (r) void browserBounds(sessionId, r).catch(() => {}); });
    if (host.current) ro.observe(host.current);
    const offBlocked = onBrowserBlocked(sessionId, u => setBlocked(u));
    const offUrl = onBrowserUrl(sessionId, u => { setUrl(u); setTyped(u); setBlocked(null); });
    return () => { ro.disconnect(); offBlocked(); offUrl(); void browserHide(sessionId).catch(() => {}); };
  }, [desktop, sessionId, rect]);

  const go = (target: string) => {
    const u = toUrl(target);
    setUrl(u); setTyped(u); setBlocked(null);
    if (desktop) void browserNavigate(sessionId, u).catch(() => {});
  };

  const allow = async (site: string) => {
    setAsking(null); setAdding(false); setNewSite("");
    const next = allowed.includes(site) ? allowed : [...allowed, site];
    // Nate allowed it in the pane's own ask, so this widening is confirmed.
    await useSettings.getState().set(c, "code.allowedSites", next, true);
    setAllowed(next);
    if (blocked && hostOf(blocked) === site) go(blocked);
  };

  return (
    <>
      <div className="dock-sub" style={{ gap: 6 }}>
        <button className="ib sm" type="button" aria-label="Back" disabled={!desktop} onClick={() => void browserHistory(sessionId, -1)}><Icon name="left" size={15} /></button>
        <button className="ib sm" type="button" aria-label="Forward" disabled={!desktop} onClick={() => void browserHistory(sessionId, 1)}><Icon name="right" size={15} /></button>
        <button className="ib sm" type="button" aria-label="Reload" disabled={!desktop} onClick={() => void browserHistory(sessionId, 0)}><Icon name="refresh" size={14} /></button>
        <label className="field row" style={{ flex: 1, height: 30, font: "12px var(--mono)", color: "var(--text-2)", gap: 6 }}>
          <Icon name="lock" size={12} />
          <input aria-label="Address" value={typed} onChange={e => setTyped(e.target.value)} onKeyDown={e => { if (e.key === "Enter") go(typed); }}
            style={{ flex: 1, minWidth: 0, border: 0, outline: "none", background: "none", color: "inherit", font: "inherit" }} />
        </label>
        <button className="ib sm" type="button" aria-label="Screenshot" onClick={() => useUi.getState().set({ overlay: "screenshot" })}><Icon name="camera" size={15} /></button>
      </div>
      {session?.browsing && (
        <div className="dock-sub" role="status" style={{ gap: 8, color: "var(--text-2)" }}>
          <span className="tag v">Alpha is reading</span>
          <span style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{session.browsing.reading}</span>
        </div>
      )}
      <div style={{ flex: 1, minHeight: 0, padding: 14, background: "var(--well)", overflow: "hidden", position: "relative" }}>
        <div ref={host} data-testid="browser-host" style={{ height: "100%", borderRadius: 12, overflow: "hidden", background: "var(--card)" }}>
          {blocked ? (
            <div className="placeholder col" style={{ gap: 10, height: "100%" }}>
              <b>Not on the allowed sites list</b>
              <span className="mono muted" style={{ fontSize: 12 }}>{hostOf(blocked) || blocked}</span>
              <button type="button" className="btn sm" onClick={() => setAsking(hostOf(blocked))}>Allow this site</button>
            </div>
          ) : !desktop ? (
            isLocal(url)
              ? <iframe title="Page" src={url} style={{ width: "100%", height: "100%", border: 0, background: "#fff" }} />
              : <div className="placeholder" style={{ height: "100%" }}>Other sites open in the desktop app only.</div>
          ) : null}
        </div>
      </div>
      <div className="dock-foot" style={{ gap: 8 }}>
        <div className="row wrap">
          <span className="label">Allowed here</span>
          {["localhost", ...allowed.filter(a => a !== "localhost")].map(a => <span key={a} className="chip sm">{a}</span>)}
          {adding ? (
            <input className="field" style={{ height: 26, width: 150, fontSize: 12 }} aria-label="Site to allow" placeholder="example.com" autoFocus value={newSite}
              onChange={e => setNewSite(e.target.value)}
              onKeyDown={e => { if (e.key === "Enter" && newSite.trim()) setAsking(newSite.trim().toLowerCase()); if (e.key === "Escape") setAdding(false); }} />
          ) : (
            <button type="button" className="chip sm dash" onClick={() => setAdding(true)}><Icon name="plus" size={12} /> site</button>
          )}
        </div>
        <div className="muted" style={{ fontSize: 12 }}>Alpha clicks, types and takes screenshots in this browser. A new site asks you first; sign-ins stay yours.</div>
      </div>
      {asking && (
        <Confirm title="Allow this site?" confirmLabel="Allow" onCancel={() => setAsking(null)} onConfirm={() => void allow(asking)}
          body={<>Alpha may open and use <span className="mono">{asking}</span> in this browser, in every session.</>} />
      )}
    </>
  );
}

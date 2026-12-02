import { HerzianMark } from "@/lib/mark";
import { useCallback, useEffect, useRef, useState, type PointerEvent as RPE } from "react";
import { Icon, type IconName } from "@/lib/icons";
import { useBackend } from "@/rpc/BackendProvider";
import { shotCapture, shotSave, shotSrc, shotTargets, type Target } from "@/native/shot";
import { DesktopOnly } from "@/native/tauri";
import { useUi } from "@/store/ui";

/* Screenshot.dc.html: Region / Window / Full screen, marks (arrow, box, text, pen) drawn over a frozen capture,
 * and "Send to Alpha", which puts the picture in the composer's attachments. Only the chosen area is kept. */

type Mode = "region" | "window" | "full";
type Tool = "arrow" | "box" | "text" | "pen";
type Pt = { x: number; y: number };
type Mark = { tool: Tool; pts: Pt[]; text?: string };
type Rect = { x: number; y: number; w: number; h: number };

const TOOLS: [Tool, string, IconName][] = [["arrow", "Arrow", "arrow"], ["box", "Box", "square"], ["text", "Text", "type"], ["pen", "Pen", "pen"]];
const MODES: [Mode, string, IconName | null][] = [["region", "Region", "scan"], ["window", "Window", "monitor"], ["full", "Full screen", null]];

const color = () => getComputedStyle(document.documentElement).getPropertyValue("--bad").trim() || "#f05d5d";
const norm = (a: Pt, b: Pt): Rect => ({ x: Math.min(a.x, b.x), y: Math.min(a.y, b.y), w: Math.abs(a.x - b.x), h: Math.abs(a.y - b.y) });

/** Draws the marks; `k` scales from on-screen pixels to the picture's. */
export function drawMarks(ctx: CanvasRenderingContext2D, marks: Mark[], k: number, stroke: string) {
  ctx.strokeStyle = stroke; ctx.fillStyle = stroke; ctx.lineWidth = 3 * k; ctx.lineCap = "round"; ctx.lineJoin = "round";
  ctx.font = `600 ${15 * k}px Instrument Sans, sans-serif`;
  for (const m of marks) {
    const p = m.pts.map(q => ({ x: q.x * k, y: q.y * k }));
    if (m.tool === "text" && m.text) { ctx.fillText(m.text, p[0].x, p[0].y); continue; }
    if (p.length < 2) continue;
    const [a, b] = [p[0], p[p.length - 1]];
    ctx.beginPath();
    if (m.tool === "box") ctx.strokeRect(a.x, a.y, b.x - a.x, b.y - a.y);
    else if (m.tool === "pen") { ctx.moveTo(a.x, a.y); for (const q of p) ctx.lineTo(q.x, q.y); ctx.stroke(); }
    else {
      const ang = Math.atan2(b.y - a.y, b.x - a.x), head = 14 * k;
      ctx.moveTo(a.x, a.y); ctx.lineTo(b.x, b.y);
      ctx.moveTo(b.x, b.y); ctx.lineTo(b.x - head * Math.cos(ang - 0.45), b.y - head * Math.sin(ang - 0.45));
      ctx.moveTo(b.x, b.y); ctx.lineTo(b.x - head * Math.cos(ang + 0.45), b.y - head * Math.sin(ang + 0.45));
      ctx.stroke();
    }
  }
}

export function ScreenshotOverlay() {
  const setUi = useUi(s => s.set);
  const ask = useUi(s => s.shotAsk);
  const attachments = useUi(s => s.attachments);
  const [targets, setTargets] = useState<Target[]>([]);
  const [mode, setMode] = useState<Mode>("region");
  const [path, setPath] = useState<string | null>(null);
  const [img, setImg] = useState<HTMLImageElement | null>(null);
  const [sel, setSel] = useState<Rect | null>(null);
  const [tool, setTool] = useState<Tool>("arrow");
  const [marks, setMarks] = useState<Mark[]>([]);
  const [draft, setDraft] = useState<Mark | null>(null);
  const [typing, setTyping] = useState<Pt | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [picking, setPicking] = useState(false);
  const [aside, setAside] = useState(false);     // stepped out of the way while Herzian Code's own window is captured
  const drag = useRef<Pt | null>(null);
  const [src, setSrc] = useState<string | null>(null);
  useEffect(() => {
    if (!path) { setSrc(null); return; }
    let live = true, made = "";
    Promise.resolve(shotSrc(path)).then(u => { made = u; if (live) setSrc(u); else if (u.startsWith("blob:")) URL.revokeObjectURL?.(u); })
      .catch(e => { if (live) setNote(`Could not open the capture: ${String(e)}`); });
    return () => { live = false; if (made.startsWith("blob:")) URL.revokeObjectURL?.(made); };
  }, [path]);
  const canvas = useRef<HTMLCanvasElement>(null);

  const c = useBackend();
  // Closing without sending tells Alpha's ask (if any) that nothing is coming, so it does not wait out the timeout.
  const close = useCallback((answered = false) => {
    if (ask?.pictureId && !answered) void c.call("picture.give", { sessionId: ask.sessionId, id: ask.pictureId, path: "" }).catch(() => {});
    setUi({ overlay: null, shotAsk: null });
  }, [ask, c, setUi]);
  useEffect(() => {
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") close(); };
    window.addEventListener("keydown", esc);
    return () => window.removeEventListener("keydown", esc);
  }, [close]);

  const capture = useCallback(async (t: Target | undefined) => {
    if (!t) return;
    setBusy(true); setMarks([]); setSel(null); setImg(null); setNote(null);
    const own = t.kind === "window" && t.title.endsWith("(this app)");
    if (own) {      // the app is not hidden for its own window: get the overlay out of the picture first
      setAside(true);
      await new Promise(r => requestAnimationFrame(() => requestAnimationFrame(() => setTimeout(r, 120))));
    }
    try { setPath(await shotCapture(t.kind, t.id)); } catch (e) { setNote(e instanceof DesktopOnly ? "Screenshots work in the desktop app." : `Could not capture ${t.title}: ${String(e)}`); }
    setAside(false);
    setBusy(false);
  }, []);
  const screen = (ts: Target[]) => ts.find(t => t.kind === "screen" && t.title.endsWith("(main)")) ?? ts.find(t => t.kind === "screen");

  useEffect(() => {
    shotTargets().then(ts => { setTargets(ts); void capture(screen(ts)); })
      .catch(e => setNote(e instanceof DesktopOnly ? "Screenshots work in the desktop app." : String(e)));
  }, [capture]);

  const pickMode = (m: Mode) => {
    setMode(m); setPicking(m === "window");
    if (m !== "window") void capture(screen(targets));
  };

  // Where the frozen picture sits on screen: fitted to the viewport, centred.
  const fit = (() => {
    if (!img) return null;
    const W = window.innerWidth, H = window.innerHeight, k = Math.min(W / img.naturalWidth, H / img.naturalHeight, 1);
    const w = img.naturalWidth * k, h = img.naturalHeight * k;
    return { left: (W - w) / 2, top: (H - h) / 2, w, h, k };
  })();
  const area: Rect | null = mode === "region" ? sel : fit ? { x: 0, y: 0, w: fit.w, h: fit.h } : null;

  useEffect(() => {
    const cv = canvas.current, ctx = cv?.getContext?.("2d");
    if (!cv || !ctx || !area) return;
    cv.width = area.w; cv.height = area.h;
    ctx.clearRect(0, 0, area.w, area.h);
    drawMarks(ctx, draft ? [...marks, draft] : marks, 1, color());
  });

  const local = (e: RPE): Pt => {
    const r = (e.currentTarget as HTMLElement).getBoundingClientRect();
    return { x: e.clientX - r.left, y: e.clientY - r.top };
  };
  // On the picture with no area yet (Region): drag out the area.
  const onStageDown = (e: RPE) => { if (mode !== "region" || sel) return; drag.current = local(e); setSel({ ...drag.current, w: 0, h: 0 }); };
  const onStageMove = (e: RPE) => { if (mode === "region" && drag.current && !marks.length) setSel(norm(drag.current, local(e))); };
  const onStageUp = () => { drag.current = null; setSel(s => (s && s.w > 4 && s.h > 4 ? s : null)); };
  // Inside the area: draw with the current tool.
  const onDrawDown = (e: RPE) => {
    e.stopPropagation();
    const p = local(e);
    if (tool === "text") { setTyping(p); return; }
    setDraft({ tool, pts: [p] });
  };
  const onDrawMove = (e: RPE) => {
    if (!draft) return;
    const p = local(e);
    setDraft(d => d && { ...d, pts: d.tool === "pen" ? [...d.pts, p] : [d.pts[0], p] });
  };
  const onDrawUp = () => { if (draft && draft.pts.length > 1) setMarks(m => [...m, draft]); setDraft(null); };

  const send = async () => {
    if (!path) return;
    setBusy(true);
    try {
      let out = path; // a whole screen or window with no marks goes as captured
      if (marks.length || mode === "region") {
        if (!fit || !area) throw new Error("The picture is still loading.");
        const k = 1 / fit.k, cv = document.createElement("canvas");
        cv.width = Math.round(area.w * k); cv.height = Math.round(area.h * k);
        const ctx = cv.getContext("2d")!;
        ctx.drawImage(img!, area.x * k, area.y * k, cv.width, cv.height, 0, 0, cv.width, cv.height);
        drawMarks(ctx, marks, k, color());
        const blob = await new Promise<Blob | null>(r => cv.toBlob(r, "image/png"));
        out = await shotSave(new Uint8Array(await blob!.arrayBuffer()));
      }
      if (ask?.pictureId) {     // Alpha asked for it: it goes straight back to that ask
        await c.call("picture.give", { sessionId: ask.sessionId, id: ask.pictureId, path: out });
        close(true);
        return;
      }
      setUi({ attachments: [...attachments, out], overlay: null, shotAsk: null });
      (document.querySelector("textarea[aria-label='Message Alpha']") as HTMLTextAreaElement | null)?.focus();
    } catch (e) {
      setNote(String(e)); setBusy(false);
    }
  };

  return (
    <div className="shot-overlay" role="dialog" aria-label="Screenshot" aria-modal="true" style={aside ? { visibility: "hidden" } : undefined}>
      {src && (
        <img src={src} alt="" className="shot-frozen" onLoad={e => setImg(e.currentTarget)}
          style={fit ? { left: fit.left, top: fit.top, width: fit.w, height: fit.h } : { visibility: "hidden" }} draggable={false} />
      )}
      {fit && (
        <div className="shot-stage" style={{ left: fit.left, top: fit.top, width: fit.w, height: fit.h, cursor: mode === "region" && !sel ? "crosshair" : "default" }}
          onPointerDown={onStageDown} onPointerMove={onStageMove} onPointerUp={onStageUp}>
          {area && (
            <div className="shot-sel" style={{ left: area.x, top: area.y, width: area.w, height: area.h }}>
              {(["tl", "tr", "bl", "br"] as const).map(h => <span key={h} className={`h ${h}`} />)}
              <span className="mono size">{Math.round(area.w / fit.k)} &times; {Math.round(area.h / fit.k)}</span>
              <canvas ref={canvas} aria-label="Marks" onPointerDown={onDrawDown} onPointerMove={onDrawMove} onPointerUp={onDrawUp} />
              {typing && (
                <input className="shot-text" autoFocus aria-label="Mark text" style={{ left: typing.x, top: typing.y - 14 }}
                  onKeyDown={e => {
                    if (e.key === "Enter") { const t = e.currentTarget.value.trim(); if (t) setMarks(m => [...m, { tool: "text", pts: [typing], text: t }]); setTyping(null); }
                    if (e.key === "Escape") { e.stopPropagation(); setTyping(null); }
                  }} />
              )}
            </div>
          )}
        </div>
      )}
      <div className="shot-bar" role="toolbar" aria-label="Screenshot">
        <nav className="seg" aria-label="Capture">
          {MODES.map(([m, label, icon]) => (
            <button key={m} type="button" className={mode === m ? "on" : ""} aria-pressed={mode === m} onClick={() => pickMode(m)}>
              {icon && <Icon name={icon} size={14} />} {label}
            </button>
          ))}
        </nav>
        <span className="shot-div" />
        {TOOLS.map(([t, label, icon]) => (
          <button key={t} type="button" className={tool === t ? "ib sm on" : "ib sm"} aria-label={label} aria-pressed={tool === t} onClick={() => setTool(t)}>
            <Icon name={icon} size={15} />
          </button>
        ))}
        {marks.length > 0 && <button type="button" className="btn sm ghost" onClick={() => setMarks(m => m.slice(0, -1))}>Undo</button>}
        <span className="shot-div" />
        <button type="button" className="btn sm ghost" onClick={() => close()}>Cancel</button>
        <button type="button" className="btn pri sm" disabled={!path || busy || (mode === "region" && !area)} onClick={() => void send()}><Icon name="send" size={14} /> Send to Alpha</button>
        {picking && (
          <div className="menu shot-windows" role="menu" aria-label="Windows">
            {targets.filter(t => t.kind === "window").map(t => (
              <button key={t.id} type="button" role="menuitem" onClick={() => { setPicking(false); void capture(t); }}>{t.title}</button>
            ))}
            {!targets.some(t => t.kind === "window") && <div className="muted" style={{ padding: 8, fontSize: 12.5 }}>No windows to show.</div>}
          </div>
        )}
      </div>
      <div className="shot-hint" role="status">
        <span className="logo" style={{ width: 24, height: 24, fontSize: 16, borderRadius: 7 }}><HerzianMark /></span>
        {note ?? <>{ask ? <>Alpha asked for a screenshot: &ldquo;{ask.text}&rdquo; </> : null}Only the area you choose is sent, and it stays in this session.{busy && " Capturing…"}</>}
      </div>
    </div>
  );
}

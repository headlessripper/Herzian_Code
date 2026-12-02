import { HerzianMark } from "@/lib/mark";
import { useCallback, useEffect, useRef, useState, type PointerEvent as ReactPointerEvent } from "react";
import { useAppearance, useSettings } from "@/store/settings";
import { AnimatePresence, motion } from "framer-motion";
import { Icon, type IconName } from "@/lib/icons";
import { keepAwake, onAwakeReleased } from "@/native/awake";
import { isTauri } from "@/native/tauri";
import { useBackend } from "@/rpc/BackendProvider";
import { useSessions } from "@/store/sessions";
import { useLiveTasks, useTasks } from "@/store/tasks";
import { useUi, type BubblePanel } from "@/store/ui";
import { WindowControls } from "@/shell/WindowControls";
import { BridgePanel } from "./BridgePanel";
import { DownloadsPanel } from "./DownloadsPanel";
import { ringState, type Ring } from "./ring";
import { TasksPanel } from "./TasksPanel";
import { ThisPcPanel } from "./ThisPcPanel";
import { TopLayer } from "./TopLayer";
import { useSetting } from "./useSetting";

/**
 * The window's only chrome (the OS frame is off), from Reclip's WindowBubble. Drag it anywhere and it settles on the
 * nearest side edge; click it and the four panels (This PC, Downloads, Bridge, Tasks) fan out, with move, minimise,
 * maximise and close in the desktop app. The ring says what the open sessions are doing (ring.ts). The rail's This PC
 * and Bridge tiles open the same panels through useUi.panel.
 */

const EDGE = 12;
const DRAG_SLOP = 4;
const STORE = "alpha-code-window-bubble";
const PANEL_H = 572;

type Spot = { side: "left" | "right"; top: number };

async function currentWindow() {
  const { getCurrentWindow } = await import("@tauri-apps/api/window");
  return getCurrentWindow();
}

function loadSpot(): Spot | null {
  try {
    const saved = JSON.parse(localStorage.getItem(STORE) ?? "null") as Spot | null;
    if (saved && (saved.side === "left" || saved.side === "right") && Number.isFinite(saved.top)) return saved;
  } catch { /* storage blocked: use Appearance */ }
  return null;
}
function saveSpot(spot: Spot) {
  try { localStorage.setItem(STORE, JSON.stringify(spot)); } catch { /* not worth failing over */ }
}

const RING_FILL: Record<Ring["kind"], string> = { waiting: "var(--wait)", error: "var(--bad)", done: "var(--ok)", idle: "var(--seg-on)", working: "" };

/** Hold the PC awake while work runs: any session or background task when the Bridge switch is on, and always for a
 *  task someone marked "keep awake". */
function useKeepAwake() {
  const c = useBackend();
  useLiveTasks(c);
  const [setting] = useSetting<boolean>("bridge.keepAwake", true);
  const [onBattery] = useSetting<boolean>("bridge.awakeOnBattery", false);
  const busy = useSessions(s => s.list.some(x => !x.archived && x.status === "running"));
  const running = useTasks(s => Object.values(s.byId).some(t => t.status === "running"));
  const marked = useTasks(s => Object.values(s.byId).some(t => t.status === "running" && t.keepAwake));
  const working = busy || running;
  const [released, setReleased] = useState(false);
  useEffect(() => onAwakeReleased(() => setReleased(true)), []);
  useEffect(() => {
    if (!isTauri()) return;
    setReleased(false);
    void keepAwake((setting && working) || marked, onBattery).catch(() => {});
  }, [setting, marked, working, onBattery]);
  return released;
}

export function WindowBubble() {
  const size = useAppearance(s => s.a.bubbleSize);
  const edge = useAppearance(s => s.a.bubbleEdge);
  const [saved, setSaved] = useState<Spot | null>(loadSpot);
  const spot: Spot = saved ?? { side: edge === "left" ? "left" : "right", top: Math.round(window.innerHeight * 0.4) };
  const [drag, setDrag] = useState<{ x: number; y: number } | null>(null);
  const [open, setOpen] = useState(false);
  const [sub, setSub] = useState(false);       // the Window sub-bubble's own fan (move, minimize, maximize, close)
  const [maximized, setMaximized] = useState(false);
  const panel = useUi(s => s.panel);
  const setUi = useUi(s => s.set);
  const list = useSessions(s => s.list);
  const sessions = useSessions(s => s.open);
  const released = useKeepAwake();
  const [, setViewport] = useState(0);
  const press = useRef<{ x: number; y: number; moved: boolean } | null>(null);
  const root = useRef<HTMLDivElement>(null);
  const desktop = isTauri();
  const SIZE = size;

  useEffect(() => {
    const onResize = () => setViewport(n => n + 1);
    window.addEventListener("resize", onResize);
    if (!desktop) return () => window.removeEventListener("resize", onResize);
    let un: (() => void) | undefined;
    void (async () => {
      const w = await currentWindow();
      setMaximized(await w.isMaximized());
      un = await w.onResized(async () => setMaximized(await w.isMaximized()));
    })();
    return () => { un?.(); window.removeEventListener("resize", onResize); };
  }, [desktop]);

  useEffect(() => { setUi({ bubbleOpen: open }); if (!open) setSub(false); }, [open, setUi]);

  // Any press outside, or Escape, folds the fan back in.
  useEffect(() => {
    if (!open) return;
    const away = (e: PointerEvent) => { if (!root.current?.contains(e.target as Node)) setOpen(false); };
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") setOpen(false); };
    document.addEventListener("pointerdown", away);
    document.addEventListener("keydown", esc);
    return () => { document.removeEventListener("pointerdown", away); document.removeEventListener("keydown", esc); };
  }, [open]);

  const clampTop = (t: number) => Math.min(Math.max(t, EDGE), window.innerHeight - SIZE - EDGE);
  const onPointerDown = (e: ReactPointerEvent<HTMLButtonElement>) => {
    if (e.button !== 0) return;
    e.currentTarget.setPointerCapture?.(e.pointerId);
    press.current = { x: e.clientX, y: e.clientY, moved: false };
  };
  const onPointerMove = (e: ReactPointerEvent<HTMLButtonElement>) => {
    const p = press.current;
    if (!p) return;
    if (!p.moved && Math.hypot(e.clientX - p.x, e.clientY - p.y) < DRAG_SLOP) return;
    if (!p.moved) { p.moved = true; setOpen(false); }
    setDrag({ x: e.clientX, y: e.clientY });
  };
  // A press the system took away (a touch cancel, the window dragged, the pointer over a native webview) ends the drag
  // where it is, so the bubble is never left stuck following a pointer that is gone.
  const onPointerCancel = () => {
    const p = press.current;
    press.current = null;
    if (!p?.moved || !drag) { setDrag(null); return; }
    const next: Spot = { side: drag.x < window.innerWidth / 2 ? "left" : "right", top: clampTop(drag.y - SIZE / 2) };
    setDrag(null);
    setSaved(next);
    saveSpot(next);
  };
  const onPointerUp = (e: ReactPointerEvent<HTMLButtonElement>) => {
    const p = press.current;
    press.current = null;
    if (!p) return;
    if (!p.moved) { setOpen(v => !v); return; }
    const next: Spot = { side: e.clientX < window.innerWidth / 2 ? "left" : "right", top: clampTop(e.clientY - SIZE / 2) };
    setDrag(null);
    setSaved(next);
    saveSpot(next);
  };
  const act = useCallback((run: () => Promise<unknown>) => { setOpen(false); void run(); }, []);
  const toggle = (p: BubblePanel) => { setOpen(false); setUi({ panel: panel === p ? null : p }); };
  const close = useCallback(() => setUi({ panel: null }), [setUi]);

  const left = drag
    ? Math.min(Math.max(drag.x - SIZE / 2, EDGE), window.innerWidth - SIZE - EDGE)
    : spot.side === "left" ? EDGE : window.innerWidth - SIZE - EDGE;
  const top = drag ? clampTop(drag.y - SIZE / 2) : clampTop(spot.top);
  // Where the bubble sits, for the browser webview to keep clear of it.
  useEffect(() => { window.dispatchEvent(new Event("alpha:bubble")); }, [left, top, open, SIZE]);

  const ringOff = useAppearance(s => s.a.bubbleRing === "off");
  const shown = useAppearance(s => s.a.bubble);
  const noBadge = useSettings(s => s.values["notify.badge"] === false);
  const ring = ringState(list, Object.fromEntries(Object.entries(sessions).map(([id, s]) => [id, s.mission])));
  const running = list.filter(s => !s.archived && s.status === "running").length;
  const waiting = list.filter(s => !s.archived && s.status === "waiting").length;
  const fill = ringOff ? "var(--seg-on)" : ring.kind === "working"
    ? `conic-gradient(var(--mind) 0 ${Math.round(ring.progress * 100)}%, var(--seg-on) ${Math.round(ring.progress * 100)}% 100%)`
    : RING_FILL[ring.kind];

  const panels: { key: BubblePanel; label: string; icon: IconName }[] = [
    { key: "pc", label: "This PC", icon: "monitor" },
    { key: "downloads", label: "Downloads", icon: "download" },
    { key: "bridge", label: "Bridge", icon: "cpu" },
    { key: "tasks", label: "Tasks", icon: "tasks" },
  ];
  const controls: { label: string; icon: IconName; danger?: boolean; down?: () => void; click?: () => void }[] = desktop ? [
    // Moving the window has to start on the press itself: the OS takes over the drag from there.
    { label: "Move window", icon: "move", down: () => { setOpen(false); void currentWindow().then(w => w.startDragging()); } },
    { label: "Minimize", icon: "minus", click: () => act(async () => (await currentWindow()).minimize()) },
    { label: maximized ? "Restore" : "Maximize", icon: maximized ? "restore" : "maximize", click: () => act(async () => (await currentWindow()).toggleMaximize()) },
    { label: "Close", icon: "x", danger: true, click: () => act(async () => (await currentWindow()).close()) },
  ] : [];

  // The fan faces the middle of the window, so nothing falls off an edge or a corner.
  const cx = left + SIZE / 2, cy = top + SIZE / 2;
  const facing = Math.atan2(window.innerHeight / 2 - cy, window.innerWidth / 2 - cx);
  const items = panels.length + (controls.length ? 1 : 0);
  const arc = Math.PI * 0.9, radius = SIZE / 2 + 96;
  const at = (i: number) => { const a = facing - arc / 2 + (arc / Math.max(1, items - 1)) * i; return { x: Math.cos(a) * radius, y: Math.sin(a) * radius }; };
  const panelTop = Math.min(Math.max(top - 40, EDGE), Math.max(EDGE, window.innerHeight - PANEL_H));

  // With the bubble off, the window keeps its controls in a small strip instead.
  if (!shown) return <TopLayer><WindowControls /></TopLayer>;
  return (
    <TopLayer>
      {desktop && !maximized && <div aria-hidden className="window-frame" />}
      <div ref={root} className="bubble-root" style={{ left, top, width: SIZE, height: SIZE, transition: drag ? "none" : undefined }}>
        <AnimatePresence>
          {open && panels.map((p, i) => {
            const { x, y } = at(i);
            return (
              <motion.button key={p.key} type="button" className="fan" aria-label={p.label}
                initial={{ x: 0, y: 0, opacity: 0, scale: 0.4 }} animate={{ x, y, opacity: 1, scale: 1 }} exit={{ x: 0, y: 0, opacity: 0, scale: 0.4 }}
                transition={{ type: "spring", stiffness: 520, damping: 32, delay: i * 0.025 }}
                style={{ [spot.side]: SIZE / 2 - 20, top: SIZE / 2 - 20, flexDirection: spot.side === "right" ? "row-reverse" : "row" }}
                onClick={() => toggle(p.key)}>
                <span className={panel === p.key ? "b on" : "b"}><Icon name={p.icon} size={17} /></span><span>{p.label}</span>
              </motion.button>
            );
          })}
          {open && controls.length > 0 && (() => {
            // One "Window" sub-bubble on the fan; its own small fan holds the window's controls.
            const { x, y } = at(panels.length);
            return (
              <motion.button key="window" type="button" className="fan" aria-label="Window" aria-expanded={sub}
                initial={{ x: 0, y: 0, opacity: 0, scale: 0.4 }} animate={{ x, y, opacity: 1, scale: 1 }} exit={{ x: 0, y: 0, opacity: 0, scale: 0.4 }}
                transition={{ type: "spring", stiffness: 520, damping: 32, delay: panels.length * 0.025 }}
                style={{ [spot.side]: SIZE / 2 - 20, top: SIZE / 2 - 20, flexDirection: spot.side === "right" ? "row-reverse" : "row" }}
                onClick={() => setSub(v => !v)}>
                <span className={sub ? "b on" : "b"}><Icon name="window" size={17} /></span><span>Window</span>
              </motion.button>
            );
          })()}
          {open && sub && controls.map((c, i) => {
            const base = at(panels.length);
            const out = Math.atan2(base.y, base.x);                 // away from the bubble, through the Window button
            const a = out - (Math.PI * 0.7) / 2 + ((Math.PI * 0.7) / Math.max(1, controls.length - 1)) * i;
            const x = base.x + Math.cos(a) * 58, y = base.y + Math.sin(a) * 58;
            return (
              <motion.button key={c.label} type="button" className={c.danger ? "fan ctl danger" : "fan ctl"} aria-label={c.label} title={c.label}
                initial={{ x: base.x, y: base.y, opacity: 0, scale: 0.4 }} animate={{ x, y, opacity: 1, scale: 1 }} exit={{ x: base.x, y: base.y, opacity: 0, scale: 0.4 }}
                transition={{ type: "spring", stiffness: 560, damping: 30, delay: i * 0.03 }}
                style={{ [spot.side]: SIZE / 2 - 20, top: SIZE / 2 - 20 }} onPointerDown={c.down} onClick={c.click}>
                <span className="b"><Icon name={c.icon} size={15} /></span>
              </motion.button>
            );
          })}
        </AnimatePresence>
        <button type="button" className={`bubble${open ? " open" : ""}${drag ? " dragging" : ""}`} style={{ width: SIZE, height: SIZE }}
          aria-label={`Herzian Code bubble: ${running} running, ${waiting} waiting`} aria-expanded={open}
          onPointerDown={onPointerDown} onPointerMove={onPointerMove} onPointerUp={onPointerUp}
          onPointerCancel={onPointerCancel} onLostPointerCapture={() => { if (press.current?.moved) onPointerCancel(); }}
          onKeyDown={e => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); setOpen(v => !v); } }}>
          <span className="ring" style={{ background: fill }} data-ring={ring.kind} />
          <span className="logo" style={{ width: SIZE * 0.63, height: SIZE * 0.63 }}><HerzianMark /></span>
          {ring.kind === "waiting" && !noBadge && <span className="badge" aria-hidden>{ring.count}</span>}
        </button>
        {released && <span className="bubble-note" role="status">On battery: let the PC sleep</span>}
      </div>
      <AnimatePresence>
        {panel === "pc" && <ThisPcPanel key="pc" side={spot.side} top={panelTop} onClose={close} />}
        {panel === "downloads" && <DownloadsPanel key="downloads" side={spot.side} top={panelTop} onClose={close} />}
        {panel === "bridge" && <BridgePanel key="bridge" side={spot.side} top={panelTop} onClose={close} />}
        {panel === "tasks" && <TasksPanel key="tasks" side={spot.side} top={panelTop} onClose={close} />}
      </AnimatePresence>
    </TopLayer>
  );
}

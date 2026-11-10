import { useEffect, useState } from "react";
import { Icon } from "@/lib/icons";
import { isTauri } from "@/native/tauri";

async function current() {
  const { getCurrentWindow } = await import("@tauri-apps/api/window");
  return getCurrentWindow();
}

/** Move, minimize, maximize and close for a frameless window, where the bubble does not offer them
 * (the bubble turned off in Appearance, or a pane in its own window). Desktop only. */
export function WindowControls() {
  const [maximized, setMaximized] = useState(false);
  const desktop = isTauri();
  useEffect(() => {
    if (!desktop) return;
    let off: (() => void) | undefined, live = true;
    void current().then(async w => {
      setMaximized(await w.isMaximized());
      const un = await w.onResized(async () => setMaximized(await w.isMaximized()));
      if (live) off = un; else un();
    }).catch(() => {});
    return () => { live = false; off?.(); };
  }, [desktop]);
  if (!desktop) return null;
  const run = (f: (w: Awaited<ReturnType<typeof current>>) => Promise<unknown>) => () => void current().then(f).catch(() => {});
  return (
    <div className="winctl" role="toolbar" aria-label="Window">
      {/* Moving has to start on the press itself: the OS takes over the drag from there. */}
      <button type="button" className="ib sm" aria-label="Move window" data-tauri-drag-region onPointerDown={run(w => w.startDragging())}><Icon name="move" size={13} /></button>
      <button type="button" className="ib sm" aria-label="Minimize window" onClick={run(w => w.minimize())}><Icon name="minus" size={13} /></button>
      <button type="button" className="ib sm" aria-label={maximized ? "Restore window" : "Maximize window"} onClick={run(w => w.toggleMaximize())}>
        <Icon name={maximized ? "restore" : "maximize"} size={13} />
      </button>
      <button type="button" className="ib sm danger" aria-label="Close window" onClick={run(w => w.close())}><Icon name="x" size={13} /></button>
    </div>
  );
}

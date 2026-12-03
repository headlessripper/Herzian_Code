import { useEffect, useState } from "react";
import { Icon, type IconName } from "@/lib/icons";

export interface AddItem { label: string; icon: IconName; hint: string; run: () => void }

/** The composer's "+": attach files, a screenshot, a photo, a folder, in one popup. The menu is fixed to the window
 *  (cards clip what sits inside them) and opens upward or downward to stay on screen. */
export function AddMenu({ items, count = 0 }: { items: AddItem[]; count?: number }) {
  const [at, setAt] = useState<{ left: number; top?: number; bottom?: number } | null>(null);
  useEffect(() => {
    if (!at) return;
    const close = (e: Event) => { if (!(e.target as HTMLElement | null)?.closest?.(".add-menu")) setAt(null); };
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); setAt(null); } };
    window.addEventListener("mousedown", close);
    window.addEventListener("keydown", esc, true);
    return () => { window.removeEventListener("mousedown", close); window.removeEventListener("keydown", esc, true); };
  }, [at]);
  const open = (el: HTMLElement) => {
    const r = el.getBoundingClientRect();
    const left = Math.max(8, Math.min(r.left, window.innerWidth - 300));
    setAt(r.top > window.innerHeight / 2 ? { left, bottom: window.innerHeight - r.top + 6 } : { left, top: r.bottom + 6 });
  };
  return (
    <span className="add-menu">
      <button type="button" className={at ? "ib add-btn on" : "ib add-btn"} aria-haspopup="menu" aria-expanded={!!at}
        aria-label="Add files, a screenshot, a photo or a folder" title="Add files, a screenshot, a photo or a folder"
        onClick={e => (at ? setAt(null) : open(e.currentTarget))}>
        <Icon name="plus" />
        {count > 0 && <span className="add-count" aria-hidden>{count}</span>}
      </button>
      {at && (
        <div className="menu add-list" role="menu" aria-label="Add to the message" style={{ position: "fixed", ...at }}>
          {items.map(it => (
            <button key={it.label} type="button" role="menuitem" onClick={() => { setAt(null); it.run(); }}>
              <span className="add-ic"><Icon name={it.icon} size={16} /></span>
              <span className="col" style={{ gap: 1, alignItems: "flex-start", minWidth: 0 }}>
                <b>{it.label}</b>
                <span className="dim" style={{ fontSize: 11.5, whiteSpace: "normal", textAlign: "left" }}>{it.hint}</span>
              </span>
            </button>
          ))}
          <div className="add-foot dim">You can also paste or drop files into the box.</div>
        </div>
      )}
    </span>
  );
}

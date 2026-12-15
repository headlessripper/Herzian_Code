import { useEffect, useRef, useState } from "react";
import { Icon } from "@/lib/icons";
import { useInbox } from "@/store/inbox";
import { useUi } from "@/store/ui";

const ago = (t: number) => {
  const s = Math.max(0, Math.round((Date.now() - t) / 1000));
  return s < 60 ? "just now" : s < 3600 ? `${Math.floor(s / 60)} min ago` : `${Math.floor(s / 3600)} h ago`;
};

/** The bell in the session top bar: what Alpha told you (asks, finished runs), newest first. */
export function Bell() {
  const items = useInbox(s => s.items);
  const readAll = useInbox(s => s.readAll);
  const clear = useInbox(s => s.clear);
  const go = useUi(s => s.go);
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLSpanElement>(null);
  const unread = items.filter(i => !i.read).length;

  useEffect(() => {
    if (!open) return;
    const away = (e: MouseEvent) => { if (box.current && !box.current.contains(e.target as Node)) setOpen(false); };
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") setOpen(false); };
    document.addEventListener("mousedown", away);
    document.addEventListener("keydown", esc);
    return () => { document.removeEventListener("mousedown", away); document.removeEventListener("keydown", esc); };
  }, [open]);

  const toggle = () => { if (open) setOpen(false); else { setOpen(true); readAll(); } };

  return (
    <span ref={box} style={{ position: "relative" }}>
      <button type="button" className="ib" aria-label={unread ? `Notifications, ${unread} unread` : "Notifications"} aria-expanded={open} onClick={toggle}>
        <Icon name="bell" size={17} />
        {unread > 0 && <span className="bell-dot" aria-hidden="true">{unread > 9 ? "9+" : unread}</span>}
      </button>
      {open && (
        <div className="menu bell-menu" role="menu" aria-label="Notifications">
          <div className="bell-head"><b>Notifications</b>{items.length > 0 && <button type="button" className="linkish" onClick={clear}>Clear</button>}</div>
          {items.length === 0 && <div className="muted bell-empty">Nothing yet. Alpha tells you here when it needs you or finishes.</div>}
          {items.map(i => (
            <button key={i.id} type="button" role="menuitem" className="bell-item" onClick={() => { setOpen(false); if (i.kind === "update") useUi.getState().set({ settingsTab: "updates" }); else go({ view: "session", id: i.sessionId }); }}>
              <span className="bell-title">{i.askId && <Icon name="shield" size={13} style={{ color: "var(--acc)" }} />} {i.title}</span>
              <span className="bell-body">{i.body}</span>
              <span className="bell-when">{ago(i.at)}</span>
            </button>
          ))}
        </div>
      )}
    </span>
  );
}

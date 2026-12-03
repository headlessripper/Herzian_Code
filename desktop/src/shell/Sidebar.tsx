import { useEffect, useRef, useState } from "react";
import { EdgeGrip } from "./EdgeGrip";
import type { SessionStatus, SessionSummary } from "@/contract/types";
import { Icon } from "@/lib/icons";
import { Confirm } from "@/overlays/Confirm";
import { bridgeHardware } from "@/native/hw";
import { useBackend } from "@/rpc/BackendProvider";
import { useSessions } from "@/store/sessions";
import { useUi } from "@/store/ui";

const DOT: Record<SessionStatus, string> = { running: "run", waiting: "wait", review: "wait", done: "done", failed: "fail", idle: "" };
const GROUPS: SessionSummary["group"][] = ["Today", "This week", "Older"];

type Menu = { id: string; x: number; y: number } | null;

export function Sidebar() {
  // The machine this app runs on (not whichever one wrote the code), and the project in view.
  const [host, setHost] = useState("");
  useEffect(() => { bridgeHardware().then(h => setHost(h.host)).catch(() => {}); }, []);
  const project = useSessions(st => {
    const r = useUi.getState().route;
    const id = r.view === "session" ? r.id : null;
    return (id && st.list.find(x => x.id === id)?.project) || st.list.find(x => !x.archived)?.project || "";
  });
  const c = useBackend();
  const { list, proposals } = useSessions();
  const route = useUi(s => s.route);
  const go = useUi(s => s.go);
  const setUi = useUi(s => s.set);
  const [q, setQ] = useState("");
  const [menu, setMenu] = useState<Menu>(null);
  const [renaming, setRenaming] = useState<string | null>(null);
  const [deleting, setDeleting] = useState<SessionSummary | null>(null);
  const search = useRef<HTMLInputElement>(null);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") { e.preventDefault(); search.current?.focus(); }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  useEffect(() => {
    if (!menu) return;
    const close = () => setMenu(null);
    window.addEventListener("click", close);
    return () => window.removeEventListener("click", close);
  }, [menu]);

  const match = (s: SessionSummary) => !q || s.title.toLowerCase().includes(q.toLowerCase());
  const shown = list.filter(s => !s.archived && match(s));
  const sections: [string, SessionSummary[]][] = [
    ["Pinned", shown.filter(s => s.pinned)],
    ...GROUPS.map(g => [g, shown.filter(s => !s.pinned && s.group === g)] as [string, SessionSummary[]]),
  ];
  const current = route.view === "session" ? route.id : null;

  const update = async (id: string, p: { title?: string; pinned?: boolean; archived?: boolean }) => {
    const s = await c.call("session.update", { id, ...p });
    useSessions.getState().apply({ type: "session.summary", summary: s });
  };
  const fork = async (id: string) => {
    const s = await c.call("session.get", { id });
    const last = s.turns[s.turns.length - 1];
    if (!last) return;
    const r = await c.call("session.fork", { id, fromTurnId: last.id });
    await useSessions.getState().load(c);
    go({ view: "session", id: r.id });
  };
  const remove = async (s: SessionSummary) => {
    setDeleting(null);
    await c.call("session.delete", { id: s.id });
    useSessions.setState({ list: useSessions.getState().list.filter(x => x.id !== s.id) });
    if (current === s.id) go({ view: "new" });
  };
  const accept = async (id: string) => {
    const r = await c.call("proposal.accept", { id });
    await useSessions.getState().load(c);
    go({ view: "session", id: r.sessionId });
  };
  const dismiss = async (id: string) => {
    await c.call("proposal.dismiss", { id });
    useSessions.setState({ proposals: useSessions.getState().proposals.filter(p => p.id !== id) });
  };

  const menuFor = menu ? list.find(s => s.id === menu.id) : undefined;

  return (
    <aside className="side side-in" aria-label="Sessions">
      <EdgeGrip panel="sidebar" edge="right" />
      <div className="side-h">
        <b>Sessions</b>
        <button type="button" className="ib sm" aria-label="New session" onClick={() => go({ view: "new" })}><Icon name="plus" /></button>
        <button type="button" className="ib sm" aria-label="Collapse sessions" title="Collapse sessions (Ctrl B)" onClick={() => useUi.getState().toggle("sidebar", true)}><Icon name="panelLeftClose" /></button>
      </div>
      <label className="search side-search">
        <Icon name="search" size={15} />
        <input ref={search} type="search" aria-label="Find a session" placeholder="Find a session" value={q} onChange={e => setQ(e.target.value)} />
        <span className="kbd">Ctrl K</span>
      </label>
      <div className="side-list">
        {!sections.some(([, rows]) => rows.length) && (
          <div className="side-empty">{q ? `No session matches "${q}".` : "No sessions yet. Start one from the + above or the box on the right."}</div>
        )}
        {sections.filter(([, rows]) => rows.length).map(([name, rows]) => (
          <section key={name} aria-label={name}>
            <div className="sl">{name}</div>
            {rows.map(s => renaming === s.id ? (
              <input key={s.id} className="field si-rename" aria-label="New name" defaultValue={s.title} autoFocus
                onBlur={() => setRenaming(null)}
                onKeyDown={e => {
                  if (e.key === "Enter") { const v = e.currentTarget.value.trim(); setRenaming(null); if (v) void update(s.id, { title: v }); }
                  if (e.key === "Escape") setRenaming(null);
                }} />
            ) : (
              <button key={s.id} type="button" className={current === s.id ? "si on" : "si"} title={s.detail}
                onClick={() => go({ view: "session", id: s.id })}
                onContextMenu={e => { e.preventDefault(); setMenu({ id: s.id, x: e.clientX, y: e.clientY }); }}>
                <span className={`dot ${DOT[s.status]}`} />
                <span className="n">{s.title}</span>
                <span className="m">{s.elapsed}</span>
              </button>
            ))}
          </section>
        ))}
        {proposals.length > 0 && (
          <section aria-label="Alpha suggests">
            <div className="sl">Alpha suggests</div>
            {proposals.map(p => (
              <div key={p.id} className="si idea" title={p.why}>
                <span className="dot idea" />
                <span className="n">{p.title}</span>
                <span className="si-acts">
                  <button type="button" className="ib sm" aria-label={`Start ${p.title}`} onClick={() => void accept(p.id)}><Icon name="check" size={14} /></button>
                  <button type="button" className="ib sm" aria-label={`Dismiss ${p.title}`} onClick={() => void dismiss(p.id)}><Icon name="x" size={14} /></button>
                </span>
              </div>
            ))}
          </section>
        )}
      </div>
      <button type="button" className="proj" onClick={() => setUi({ panel: "pc" })}>
        <span className="ic"><Icon name="monitor" /></span>
        <span className="col" style={{ gap: 1, alignItems: "flex-start", minWidth: 0, flex: 1 }}>
          <b className="ellipsis" style={{ fontWeight: 600, maxWidth: "100%" }} title={project}>{project ? project.split(/[\\/]/).filter(Boolean).pop() : "Projects"}</b>
          <span className="mono dim" style={{ fontSize: 11 }}>This PC{host ? <> &middot; {host}</> : null}</span>
        </span>
        <span style={{ marginLeft: "auto", color: "var(--text-3)" }}><Icon name="down" /></span>
      </button>

      {menu && menuFor && (
        <div className="menu" role="menu" style={{ left: menu.x, top: menu.y }} onClick={e => e.stopPropagation()}>
          <button type="button" role="menuitem" onClick={() => { setMenu(null); setRenaming(menuFor.id); }}>Rename</button>
          <button type="button" role="menuitem" onClick={() => { setMenu(null); void update(menuFor.id, { pinned: !menuFor.pinned }); }}>{menuFor.pinned ? "Unpin" : "Pin"}</button>
          <button type="button" role="menuitem" onClick={() => { setMenu(null); void fork(menuFor.id); }}>Fork</button>
          <button type="button" role="menuitem" onClick={() => { setMenu(null); void update(menuFor.id, { archived: true }); }}>Archive</button>
          <button type="button" role="menuitem" className="danger" onClick={() => { setMenu(null); setDeleting(menuFor); }}>Delete</button>
        </div>
      )}
      {deleting && (
        <Confirm title="Delete this session?" confirmLabel="Delete" danger
          body={<>&ldquo;{deleting.title}&rdquo; and its worktree are removed. What Alpha learned from it stays in its memory.</>}
          onCancel={() => setDeleting(null)} onConfirm={() => void remove(deleting)} />
      )}
    </aside>
  );
}

/** The way back to a hidden sessions list: at the start of the session's top bar, or floating at the top left of a
 *  page without one. Shown only while the list is hidden. */
export function ExpandSessions({ floating }: { floating?: boolean }) {
  const hidden = useUi(s => s.collapsed.sidebar);
  if (!hidden) return null;
  return (
    <button type="button" className={floating ? "ib sm sb-expand floating" : "ib sm sb-expand"} aria-label="Expand sessions"
      title="Show sessions (Ctrl B)" onClick={() => useUi.getState().toggle("sidebar", false)}>
      <Icon name="panelLeftOpen" />
    </button>
  );
}

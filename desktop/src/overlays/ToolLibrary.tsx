import { useEffect, useMemo, useState } from "react";
import type { ToolNode } from "@/contract/types";
import { Icon, type IconName } from "@/lib/icons";
import { useBackend } from "@/rpc/BackendProvider";
import { useUi } from "@/store/ui";

const GROUP_ICON: Record<string, IconName> = {
  files: "file", code: "type", tests: "check", shell: "terminal", git: "branch", packages: "blocks", build: "hammer",
  data: "db", docs: "book", web: "globe", alpha: "brain", forged: "wrench", computer: "monitor",
};
const PERM_TAG: Record<string, string> = { read: "tag g", edit: "tag a", run: "tag v", network: "tag l" };
const KIND_LABEL: Record<ToolNode["kind"], string> = { builtin: "built in", forged: "forged by Alpha", plugin: "MCP", trial: "on trial" };

const groupOf = (t: ToolNode) => (t.kind === "forged" || t.kind === "trial" ? "forged" : t.group ?? t.kind);
const pct = (v: number | null) => (v == null ? "no record yet" : `${Math.round(v * 100)}% as predicted`);

/** The tool library: every instrument Alpha can pick up, as cards, searchable and grouped. */
export function ToolLibrary() {
  const c = useBackend();
  const setUi = useUi(s => s.set);
  const [tools, setTools] = useState<ToolNode[] | null>(null);
  const [q, setQ] = useState("");
  const [group, setGroup] = useState<string>("all");
  const [open, setOpen] = useState<string | null>(null);
  const close = () => setUi({ overlay: null });

  useEffect(() => {
    useUi.setState(s => ({ modals: s.modals + 1 }));
    return () => useUi.setState(s => ({ modals: Math.max(0, s.modals - 1) }));
  }, []);
  useEffect(() => {
    void c.call("tools.list", {}).then(setTools).catch(() => setTools([]));
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") setUi({ overlay: null }); };
    window.addEventListener("keydown", esc);
    return () => window.removeEventListener("keydown", esc);
  }, [c, setUi]);

  const groups = useMemo(() => {
    const n = new Map<string, number>();
    for (const t of tools ?? []) n.set(groupOf(t), (n.get(groupOf(t)) ?? 0) + 1);
    return [...n.entries()].sort((a, b) => b[1] - a[1]);
  }, [tools]);
  const shown = (tools ?? []).filter(t => (group === "all" || groupOf(t) === group) &&
    (!q.trim() || `${t.name} ${t.note ?? ""} ${t.group ?? ""}`.toLowerCase().includes(q.trim().toLowerCase())));

  return (
    <>
      <div className="scrim" onClick={close} aria-hidden />
      <div className="modal tool-library" role="dialog" aria-modal="true" aria-label="Tool library">
        <div className="tl-head">
          <div className="col" style={{ gap: 4 }}>
            <b style={{ fontSize: 20, fontWeight: 600 }}>Tool library</b>
            <span className="muted" style={{ fontSize: 13 }}>
              {tools ? `${tools.length} instruments Alpha can pick up. Each call still goes through your permission mode.` : "Loading…"}
            </span>
          </div>
          <button type="button" className="ib" style={{ marginLeft: "auto" }} aria-label="Close" onClick={close}><Icon name="x" /></button>
        </div>
        <div className="tl-bar">
          <input className="field" type="search" aria-label="Search tools" placeholder="Search tools" value={q} onChange={e => setQ(e.target.value)} autoFocus />
          <nav className="tl-groups" aria-label="Tool groups">
            <button type="button" className={group === "all" ? "chip sm on" : "chip sm"} aria-pressed={group === "all"} onClick={() => setGroup("all")}>All {tools?.length ?? ""}</button>
            {groups.map(([g, n]) => (
              <button key={g} type="button" className={group === g ? "chip sm on" : "chip sm"} aria-pressed={group === g} onClick={() => setGroup(g)}>{g} {n}</button>
            ))}
          </nav>
        </div>
        <div className="tl-grid" role="list" aria-label="Tools">
          {shown.map(t => {
            const g = groupOf(t);
            const on = open === t.id;
            return (
              <button key={t.id} type="button" role="listitem" className={`tl-card${on ? " on" : ""}${t.kind !== "builtin" ? ` k-${t.kind}` : ""}`}
                aria-expanded={on} onClick={() => setOpen(on ? null : t.id)} data-tool={t.name}>
                <span className="tl-ic"><Icon name={GROUP_ICON[g] ?? (t.kind === "plugin" ? "plug" : "sparkles")} size={16} /></span>
                <span className="tl-name mono">{t.name}</span>
                <span className="tl-note">{t.note || "No description."}</span>
                <span className="tl-meta">
                  <span className={PERM_TAG[t.perms] ?? "tag g"}>{t.perms}</span>
                  <span className="cx">{KIND_LABEL[t.kind]}</span>
                  {t.core && <span className="cx">core</span>}
                  <span className="dim">{t.uses} uses</span>
                </span>
                {on && (
                  <span className="tl-more">
                    <span>Group: {g}</span>
                    <span>Track record: {pct(t.asPredicted)}</span>
                    <span>Stage: {t.stage}</span>
                    {t.helped.length > 0 && <span>Helped: {t.helped.join(", ")}</span>}
                  </span>
                )}
              </button>
            );
          })}
          {tools && shown.length === 0 && <div className="muted" style={{ padding: 24 }}>No tool matches.</div>}
        </div>
      </div>
    </>
  );
}

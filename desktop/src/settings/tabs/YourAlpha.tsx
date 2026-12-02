import { HerzianMark } from "@/lib/mark";
import { useEffect, useState } from "react";
import type { Identity, MemNode } from "@/contract/types";
import { Icon } from "@/lib/icons";
import { saveText } from "@/native/fs";
import { Confirm } from "@/overlays/Confirm";
import { useBackend } from "@/rpc/BackendProvider";
import { useSessions } from "@/store/sessions";
import { routeSessionId, useUi } from "@/store/ui";
import { Rows, Sec, Switch, TextField, useChange } from "../Rows";
import { SETTING } from "../schema";
import { useProfile } from "@/store/profile";
import type { ProfilePatch } from "@/contract/types";

/** SettingsAlpha.dc.html, plus Alpha's identity (read-only) and moving memory in and out. */
export function YourAlphaTab() {
  const c = useBackend();
  const set = useUi(s => s.set);
  const route = useUi(s => s.route);
  const firstSession = useSessions(s => s.list[0]?.id);
  const { values, change, dialog } = useChange();
  const [identity, setIdentity] = useState<Identity | null>(null);
  const [known, setKnown] = useState<MemNode[]>([]);
  const [forgetting, setForgetting] = useState(false);
  const [importing, setImporting] = useState(false);
  const [paste, setPaste] = useState("");
  const [from, setFrom] = useState("");
  const [note, setNote] = useState<string | null>(null);

  const loadKnown = () => c.call("memory.graph", { scope: "me" }).then(g => setKnown(g.nodes.slice(0, 6))).catch(() => {});
  useEffect(() => {
    void c.call("identity.get", {}).then(setIdentity).catch(() => {});
    void loadKnown();
  }, [c]); // eslint-disable-line react-hooks/exhaustive-deps

  const sessionId = routeSessionId(route) ?? firstSession;
  const openMemory = () => {
    if (!sessionId) return;
    set({ settingsTab: null, memoryScope: "me", route: { view: "memory", sessionId } });
  };
  const exportMd = async () => {
    const { markdown } = await c.call("memory.export", {});
    const where = await saveText("alpha-memory.md", markdown);
    setNote(where ? `Saved to ${where}` : "Export cancelled.");
  };
  const doImport = async () => {
    const r = await c.call("memory.import", { text: paste, from: from.trim() || "another AI" });
    setImporting(false); setPaste(""); setFrom("");
    setNote(`Added ${r.added} entr${r.added === 1 ? "y" : "ies"}, stored as told (never as lived).`);
    void loadKnown();
  };
  const forgetAll = async () => {
    setForgetting(false);
    const g = await c.call("memory.graph", { scope: "me" });
    for (const n of g.nodes) await c.call("memory.forget", { nodeId: n.id });
    setKnown([]); setNote(`Forgot ${g.nodes.length} entries about you.`);
  };
  const instr = SETTING["alpha.instructions"];

  return (
    <>
      <Sec title="Instructions">
        <textarea className="box" rows={3} aria-label="Instructions" key={String(values[instr.key] ?? "")} defaultValue={String(values[instr.key] ?? "")}
          onBlur={e => { if (e.target.value !== values[instr.key]) change(instr, e.target.value); }} />
        <div className="row muted" style={{ fontSize: 12.5 }}>Projects add their own from CLAUDE.md, AGENTS.md or ALPHA.md; those win inside the project.</div>
      </Sec>
      <Sec title="Memory" action={<button type="button" className="btn sm danger" onClick={() => setForgetting(true)}>Forget everything about me</button>}>
        <Rows tab="alpha" section="Memory" custom={{
          "alpha.sleepAt": ({ def, value, change: ch }) => (
            <div className="row">
              <TextField def={def} value={String(value ?? "")} width={64} onChange={ch} />
              <Switch label="Sleep" on={values["capabilities.sleep"] === true} onChange={v => change(SETTING["capabilities.sleep"], v)} />
            </div>
          ),
        }} />
        <div className="sr">
          <div className="t"><div>What Alpha knows about you</div>
            <div><span className="row wrap" style={{ gap: 6, marginTop: 6 }}>
              {known.length ? known.map(n => <span key={n.id} className={n.source === "lived" ? "chip sm" : "chip sm dash"}>{n.label}{n.source !== "lived" ? ` · ${n.source}` : ""}</span>)
                : <span className="muted">Nothing yet.</span>}
            </span></div>
          </div>
          <button type="button" className="btn sm" disabled={!sessionId} onClick={openMemory}>Open memory</button>
        </div>
        <div className="sr">
          <div className="t"><div>Move your memory</div><div>Export it as Markdown, or bring in what another AI knew about you</div></div>
          <div className="row">
            <button type="button" className="btn sm" onClick={() => void exportMd().catch(e => setNote(String(e)))}><Icon name="download" size={14} /> Export</button>
            <button type="button" className="btn sm" onClick={() => setImporting(true)}>Import</button>
          </div>
        </div>
        {note && <span className="muted" role="status" style={{ fontSize: 12.5 }}>{note}</span>}
      </Sec>
      <Sec title="Alpha">
        <section className="card identity" aria-label="Alpha's identity">
          {identity ? (
            <>
              <div className="row"><span className="logo" style={{ width: 28, height: 28, fontSize: 19, borderRadius: 8 }}><HerzianMark /></span>
                <b style={{ fontWeight: 600 }}>{identity.name}</b><span className="tag v" style={{ marginLeft: "auto" }}>Alpha's own</span></div>
              <p className="muted" style={{ margin: 0, fontSize: 13 }}>{identity.persona}</p>
              <ul className="identity-values">{identity.values.map(v => <li key={v}>{v}</li>)}</ul>
              <span className="dim" style={{ fontSize: 12 }}>You can read these; they are not yours to edit.</span>
            </>
          ) : <span className="muted">Loading&hellip;</span>}
        </section>
      </Sec>
      <Sec title="Remote devices"><Rows tab="alpha" section="Session tokens" /></Sec>
      {dialog}
      {forgetting && (
        <Confirm title="Forget everything about you?" danger confirmLabel="Forget everything"
          body="Alpha deletes every memory entry about you. It cannot be undone." onCancel={() => setForgetting(false)} onConfirm={() => void forgetAll()} />
      )}
      {importing && (
        <Confirm title="Import memory" confirmLabel="Import memory" onCancel={() => setImporting(false)} onConfirm={() => { if (paste.trim()) void doImport(); }}
          body="What comes in is stored as told, never as lived, with where it came from.">
          <div className="col" style={{ gap: 8, marginTop: 10 }}>
            <input className="field" aria-label="From" placeholder="From (e.g. ChatGPT)" value={from} onChange={e => setFrom(e.target.value)} />
            <textarea className="field list-edit" rows={6} aria-label="Paste a memory export from another AI" placeholder="Paste a memory export from another AI"
              value={paste} onChange={e => setPaste(e.target.value)} />
          </div>
        </Confirm>
      )}
    </>
  );
}

const COLORS = ["", "#c2410c", "#0f766e", "#4338ca", "#be185d", "#15803d", "#7c3aed"];

/** Settings > Profile: the person's name, how Herzian addresses them, the avatar's colour. Saved on blur. */
export function ProfileTab() {
  const c = useBackend();
  const p = useProfile(s => s.p);
  const put = useProfile(s => s.put);
  if (!p) return null;
  const save = (patch: ProfilePatch) => void c.call("profile.set", { patch }).then(put).catch(() => {});
  const field = (k: keyof ProfilePatch, label: string, placeholder = "") => (
    <div className="sr"><span>{label}</span>
      <input className="field" style={{ width: 260 }} aria-label={label} key={`${k}:${p[k]}`} defaultValue={p[k]} placeholder={placeholder}
        onBlur={e => { if (e.target.value.trim() !== p[k]) save({ [k]: e.target.value }); }} />
    </div>
  );
  return (
    <>
    <Sec title="You">
      <div className="row" style={{ gap: 12, padding: "4px 0 8px" }}>
        <span className="me welcome-me" style={p.color ? { background: p.color } : undefined} aria-hidden>{p.initials}</span>
        <span className="muted" style={{ fontSize: 12.5 }}>Kept on this computer. Your Windows account is {p.systemName || "unknown"}.</span>
      </div>
      {field("name", "Your name", p.systemName)}
      {field("callMe", "Herzian calls you")}
      {field("email", "Email")}
      {field("role", "What you work on")}
      <div className="sr"><span>Avatar colour</span>
        <div className="row" style={{ gap: 6 }} role="radiogroup" aria-label="Avatar colour">
          {COLORS.map(col => (
            <button key={col || "theme"} type="button" role="radio" aria-checked={p.color === col} aria-label={col || "Theme colour"}
              className={p.color === col ? "swatch on" : "swatch"} style={{ background: col || "var(--acc)" }} onClick={() => save({ color: col })} />
          ))}
        </div>
      </div>
    </Sec>
    <Sec title="Welcome">
      <div className="sr"><span>Show the welcome screen again</span>
        <button type="button" className="btn" onClick={() => void c.call("profile.set", { onboarded: false }).then(put).catch(() => {})}>Show it</button>
      </div>
    </Sec>
    </>
  );
}

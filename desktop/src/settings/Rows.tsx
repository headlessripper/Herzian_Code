import { useState, type ReactNode } from "react";
import type { SettingValue } from "@/contract/types";
import { Icon } from "@/lib/icons";
import { useAutosave } from "@/lib/persist";
import { Confirm } from "@/overlays/Confirm";
import { useBackend } from "@/rpc/BackendProvider";
import { useSettings } from "@/store/settings";
import type { SettingsTab } from "@/store/ui";
import { optionValue, SETTINGS, widens, type SettingDef } from "./schema";

/** A titled block of rows, as on the boards. */
export function Sec({ title, action, children }: { title: string; action?: ReactNode; children: ReactNode }) {
  return (
    <section className="sec" aria-label={title}>
      <div className="row" style={{ justifyContent: "space-between" }}><span className="h2" style={{ fontSize: 15 }}>{title}</span>{action}</div>
      {children}
    </section>
  );
}

export function RowText({ def, icon }: { def: SettingDef; icon?: ReactNode }) {
  const t = <div className="t"><div>{def.label}</div>{def.hint && <div>{def.hint}</div>}</div>;
  return icon ? <div className="row" style={{ gap: 12 }}>{icon}{t}</div> : t;
}

export function Switch({ label, on, onChange, disabled }: { label: string; on: boolean; onChange?: (v: boolean) => void; disabled?: boolean }) {
  return <button type="button" className={on ? "switch on" : "switch"} role="switch" aria-checked={on} aria-label={label} disabled={disabled} onClick={() => onChange?.(!on)} />;
}

export function Seg({ def, value, onChange }: { def: SettingDef; value: SettingValue | undefined; onChange: (v: string) => void }) {
  return (
    <nav className="seg" aria-label={def.label}>
      {(def.options ?? []).map((o, i) => {
        const v = optionValue(def, i);
        return <button key={o} type="button" className={String(value) === v ? "on" : ""} aria-pressed={String(value) === v} onClick={() => onChange(v)}>{o}</button>;
      })}
    </nav>
  );
}

/** A list setting: shown joined, edited one item per line. */
function ListEdit({ def, value, onChange }: { def: SettingDef; value: string[]; onChange: (v: string[]) => void }) {
  const [editing, setEditing] = useState<string | null>(null);
  if (editing == null) return <button type="button" className="btn sm" aria-label={`Edit ${def.label}`} onClick={() => setEditing(value.join("\n"))}>Edit</button>;
  return (
    <div className="col" style={{ gap: 6, alignItems: "flex-end" }}>
      <textarea className="field list-edit" rows={4} aria-label={def.label} value={editing} onChange={e => setEditing(e.target.value)} />
      <div className="row">
        <button type="button" className="btn sm ghost" onClick={() => setEditing(null)}>Cancel</button>
        <button type="button" className="btn sm pri" onClick={() => { onChange(editing.split("\n").map(s => s.trim()).filter(Boolean)); setEditing(null); }}>Save</button>
      </div>
    </div>
  );
}

/** Changes a backend setting; a widening goes through <Confirm> first. */
export function useChange() {
  const c = useBackend();
  const values = useSettings(s => s.values);
  const [pending, setPending] = useState<{ def: SettingDef; value: SettingValue } | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const run = (key: string, value: SettingValue, confirmed: boolean) =>
    useSettings.getState().set(c, key, value, confirmed).then(() => setErr(null), e => setErr(e instanceof Error ? e.message : String(e)));
  const change = (def: SettingDef, value: SettingValue) => {
    if (widens(def.key, values[def.key], value)) setPending({ def, value });
    else void run(def.key, value, false);
  };
  const dialog = pending && (
    <Confirm
      title={pending.def.confirm?.title ?? `Let Alpha do more: ${pending.def.label}?`}
      body={pending.def.confirm?.body ?? "This lets Alpha do more without asking. Learning can narrow it again, never widen it."}
      confirmLabel={pending.def.confirm?.label ?? "Allow"}
      danger={pending.def.key === "code.allowBypass"}
      onCancel={() => setPending(null)}
      onConfirm={() => { const p = pending; setPending(null); void run(p.def.key, p.value, true); }} />
  );
  return { values, change, dialog, err };
}

/** One row with the control its type calls for. `control` replaces it for rows with their own layout. */
export function SettingRow({ def, value, onChange, icon, control }: {
  def: SettingDef; value: SettingValue | undefined; onChange: (v: SettingValue) => void; icon?: ReactNode; control?: ReactNode;
}) {
  if (def.later) {
    return <div className="sr off" aria-disabled="true"><RowText def={def} icon={icon} /><span className="tag g">Coming later</span></div>;
  }
  if (def.locked) {
    return <div className="sr" aria-disabled="true"><RowText def={def} icon={icon} /><span className="tag g"><Icon name="lock" size={12} /> locked</span></div>;
  }
  let ctl: ReactNode = control;
  if (ctl === undefined) {
    if (def.type === "switch") ctl = <Switch label={def.label} on={value === true} onChange={onChange} />;
    else if (def.type === "seg") ctl = <Seg def={def} value={value} onChange={onChange} />;
    else if (def.type === "select") ctl = (
      <select className="field" aria-label={def.label} value={String(value ?? "")} onChange={e => onChange(e.target.value)}>
        {(def.options ?? []).map((o, i) => <option key={o} value={optionValue(def, i)}>{o}</option>)}
      </select>
    );
    else if (def.type === "text") ctl = <TextField def={def} value={String(value ?? "")} onChange={onChange} />;
    else ctl = <ListEdit def={def} value={Array.isArray(value) ? value : []} onChange={onChange} />;
  }
  const list = def.type === "list" && Array.isArray(value) && control === undefined;
  return (
    <div className="sr">
      {list ? (
        <div className={icon ? "row" : undefined} style={icon ? { gap: 12 } : undefined}>{icon}
          <div className="t"><div>{def.label}</div><div><span className="mono">{(value as string[]).join(" · ") || "none"}</span></div></div>
        </div>
      ) : <RowText def={def} icon={icon} />}
      {ctl}
    </div>
  );
}

/** Saves a moment after typing stops, and on blur or Enter. */
export function TextField({ def, value, onChange, width = 150 }: { def: SettingDef; value: string; onChange: (v: string) => void; width?: number }) {
  const [v, setV] = useState(value);
  const [was, setWas] = useState(value);
  if (value !== was) { setWas(value); setV(value); }
  const commit = () => { if (v !== value) onChange(v); };
  useAutosave(v, x => { if (x !== value) onChange(x); }, 800);
  return <input className="field" aria-label={def.label} value={v} style={{ width }} onChange={e => setV(e.target.value)} onBlur={commit} onKeyDown={e => { if (e.key === "Enter") commit(); }} />;
}

/** Every row of one section of a tab, in schema order, with optional per-key overrides. */
export function Rows({ tab, section, custom = {}, icons = {} }: {
  tab: SettingsTab; section: string;
  custom?: Record<string, (p: { def: SettingDef; value: SettingValue | undefined; change: (v: SettingValue) => void }) => ReactNode>;
  icons?: Record<string, ReactNode>;
}) {
  const { values, change, dialog, err } = useChange();
  return (
    <>
      {SETTINGS.filter(d => d.tab === tab && d.section === section).map(def => {
        const set = (v: SettingValue) => change(def, v);
        const own = custom[def.key] as typeof custom[string] | undefined;
        return <SettingRow key={def.key} def={def} value={values[def.key]} onChange={set} icon={icons[def.key]}
          control={own && !def.later && !def.locked ? own({ def, value: values[def.key], change: set }) : undefined} />;
      })}
      {err && <span className="tag r" role="alert">{err}</span>}
      {dialog}
    </>
  );
}

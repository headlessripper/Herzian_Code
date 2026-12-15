import { useEffect, useMemo, useState } from "react";
import type { EnvItem } from "@/contract/types";
import { Icon } from "@/lib/icons";
import { usePersisted } from "@/lib/persist";
import { useTick } from "@/lib/refresh";
import { sidecarAvailable, sidecarRestart } from "@/native/sidecar";
import { useBackend } from "@/rpc/BackendProvider";
import { Sec, Switch } from "../Rows";
import { BackendUpdate } from "../BackendUpdate";

const SOURCE: Record<EnvItem["source"], string> = { you: "changed by you", environment: "set in the environment", "this machine": ".env.local", ".env": ".env", default: "default" };

/** One setting: its key, what it does, where its value comes from, and a control that saves on Enter or when you leave it. */
function EnvRow({ it, onSet }: { it: EnvItem; onSet: (key: string, v: string | boolean | null) => Promise<void> }) {
  const [v, setV] = useState(it.value);
  const [was, setWas] = useState(it.value);
  if (it.value !== was) { setWas(it.value); setV(it.value); }
  const commit = () => { if (v !== it.value && !(it.secret && !v)) void onSet(it.key, v); };
  const ctl = it.type === "bool"
    ? <Switch label={it.key} on={it.value === "true"} onChange={on => void onSet(it.key, on ? "true" : "false")} />
    : <input className="field mono" aria-label={it.key} type={it.secret ? "password" : "text"} value={v}
        placeholder={it.secret ? (it.set ? "stored (type to replace)" : "not set") : it.default}
        inputMode={it.type === "int" || it.type === "float" ? "decimal" : undefined}
        style={{ width: it.type === "str" || it.type === "list" ? 260 : 120, fontSize: 12.5 }}
        onChange={e => setV(e.target.value)} onBlur={commit} onKeyDown={e => { if (e.key === "Enter") commit(); if (e.key === "Escape") setV(it.value); }} />;
  return (
    <div className="sr" role="listitem" aria-label={`Setting ${it.key}`}>
      <div className="t" style={{ minWidth: 0 }}>
        <div className="row wrap" style={{ gap: 6 }}>
          <span className="mono" style={{ fontSize: 12.5, overflowWrap: "anywhere" }}>{it.key}</span>
          {it.source !== "default" && <span className={`tag ${it.source === "you" ? "g" : ""}`}>{SOURCE[it.source]}</span>}
        </div>
        <div>{it.doc}{!it.secret && it.source !== "default" && it.default !== "" ? <span className="dim"> · default {it.default}</span> : null}</div>
      </div>
      <span className="row" style={{ gap: 6, flex: "none" }}>
        {ctl}
        {it.source === "you" && <button type="button" className="ib" aria-label={`Reset ${it.key}`} title="Back to .env / the default" onClick={() => void onSet(it.key, null)}><Icon name="history" size={14} /></button>}
      </span>
    </div>
  );
}

/** Settings > Environment: every Core.config setting, grouped by the part of Alpha that reads it. */
export function EnvironmentTab() {
  const c = useBackend();
  const tick = useTick();
  const [data, setData] = useState<{ file: string; items: EnvItem[] } | null>(null);
  const [q, setQ] = usePersisted("env.search", "");
  const [mine, setMine] = usePersisted("env.mine", false);
  const [open, setOpen] = usePersisted<string[]>("env.open", []);
  const [err, setErr] = useState<string | null>(null);
  const [dirty, setDirty] = useState(false);
  const [restarting, setRestarting] = useState(false);
  useEffect(() => { void c.call("env.list", {}).then(setData).catch(e => setErr(String(e?.message ?? e))); }, [c, tick]);

  const set = async (key: string, value: string | boolean | null) => {
    setErr(null);
    try {
      const it = await c.call("env.set", { key, value });
      setData(d => (d ? { ...d, items: d.items.map(x => (x.key === key ? it : x)) } : d));
      setDirty(true);
    } catch (e) { setErr(e instanceof Error ? e.message : String(e)); }
  };
  const restart = async () => {
    setRestarting(true); setErr(null);
    try { await sidecarRestart(); setDirty(false); } catch (e) { setErr(e instanceof Error ? e.message : String(e)); } finally { setRestarting(false); }
  };

  const groups = useMemo(() => {
    const words = q.trim().toLowerCase().split(/\s+/).filter(Boolean);
    const by = new Map<string, EnvItem[]>();
    for (const it of data?.items ?? []) {
      if (mine && it.source !== "you") continue;
      const hay = `${it.key} ${it.doc} ${it.group}`.toLowerCase();
      if (!words.every(w => hay.includes(w))) continue;
      by.set(it.group, [...(by.get(it.group) ?? []), it]);
    }
    return [...by.entries()];
  }, [data, q, mine]);
  const changed = data?.items.filter(i => i.source === "you").length ?? 0;
  const searching = q.trim().length > 0 || mine;

  return (
    <>
      <BackendUpdate />
      <Sec title="Your changes" action={sidecarAvailable() ? (
        <button type="button" className={`btn sm${dirty ? " pri" : ""}`} disabled={restarting} onClick={() => void restart()}>
          <Icon name="refresh" size={14} /> {restarting ? "Restarting…" : "Restart Alpha to apply"}
        </button>) : undefined}>
        <div className="muted" style={{ fontSize: 12.5, lineHeight: 1.55 }}>
          {changed ? `${changed} setting${changed > 1 ? "s" : ""} changed. ` : "Nothing changed yet. "}
          Changes are kept in <span className="mono">{data?.file || "your settings file"}</span>, over the shared <span className="mono">.env</span>; an update never overwrites them.
          Most take effect when Alpha restarts.
        </div>
        {dirty && <div className="tag a" role="status" style={{ alignSelf: "flex-start" }}>Saved. Restart Alpha to apply.</div>}
        {err && <div className="tag r" role="alert" style={{ whiteSpace: "normal", alignSelf: "flex-start" }}>{err}</div>}
      </Sec>
      <Sec title="Settings">
        <div className="row" style={{ gap: 8 }}>
          <span className="field row grow" style={{ gap: 8, alignItems: "center" }}>
            <Icon name="search" size={14} />
            <input aria-label="Search settings" placeholder="Search: context, temperature, port, budget…" value={q} onChange={e => setQ(e.target.value)}
              style={{ border: 0, outline: 0, background: "transparent", color: "inherit", font: "inherit", flex: 1 }} />
          </span>
          <button type="button" aria-pressed={mine} className={`btn sm${mine ? " pri" : " ghost"}`} onClick={() => setMine(!mine)}>Changed by me</button>
        </div>
        {!data && !err && <div className="muted">Reading Alpha's settings…</div>}
        {data && groups.length === 0 && <div className="muted">No setting matches.</div>}
        {groups.map(([g, items]) => {
          const shown = searching || open.includes(g);
          return (
            <div key={g} className="col" style={{ gap: 0 }}>
              <button type="button" className="row env-group" aria-expanded={shown} onClick={() => setOpen(shown && !searching ? open.filter(x => x !== g) : [...open, g])}>
                <Icon name={shown ? "down" : "right"} size={14} /><b>{g}</b><span className="dim">{items.length}</span>
              </button>
              {shown && <div role="list" aria-label={g}>{items.map(it => <EnvRow key={it.key} it={it} onSet={set} />)}</div>}
            </div>
          );
        })}
      </Sec>
    </>
  );
}

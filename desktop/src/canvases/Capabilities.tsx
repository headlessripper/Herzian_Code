import { useEffect, useState } from "react";
import type { CapabilityList, CapabilityRow } from "@/contract/types";
import { useBackend } from "@/rpc/BackendProvider";

const USABLE = new Set(["exposed", "available"]);
const GROUPS: [CapabilityRow["kind"], string][] = [["specialist", "Specialist models"], ["agent", "Agents"], ["skill", "Skills"],
  ["provider", "MCP servers, plugins and applications"]];

/** Everything Herzian can do for a task, as the model's Capability Intelligence sees it: what is ready, what is not
 *  and why. A model only ever sees a shortlist; it reaches the rest through capability_search. */
export function Capabilities() {
  const c = useBackend();
  const [d, setD] = useState<CapabilityList | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => { void c.call("capabilities.list", {}).then(setD).catch(e => setErr(String(e?.message ?? e))); }, [c]);
  if (err) return <div className="muted" style={{ padding: 32 }}>Capabilities could not be read: {err}</div>;
  if (!d) return <div className="muted" style={{ padding: 32 }}>Reading what Herzian can do…</div>;
  const blocked = d.items.filter(r => !USABLE.has(r.state) && r.state !== "held back");
  const cats = new Map<string, number>();
  for (const r of d.items) if (r.kind === "tool" && USABLE.has(r.state)) cats.set(r.category, (cats.get(r.category) ?? 0) + 1);
  return (
    <div className="col" style={{ padding: 32, gap: 18, maxWidth: 980 }} aria-label="Capabilities">
      <div className="row wrap" style={{ gap: 10 }}>
        <span className="pill"><span className="dot done" />{d.counts.registered} tools</span>
        <span className="pill">{d.counts.specialists} specialists</span>
        <span className="pill">{d.counts.agents} agents</span>
        <span className="pill">{d.counts.skills} skills</span>
        <span className="pill">{d.counts.plugins} plugins</span>
        <span className="pill">{d.counts.providers} providers</span>
        {blocked.length > 0 && <span className="pill"><span className="dot" />{blocked.length} not usable now</span>}
        <span className="muted" style={{ fontSize: 12.5 }}>A model sees a shortlist of these and finds the rest with capability_search.</span>
      </div>
      <div className="row wrap" style={{ gap: 8 }}>
        {[...cats.entries()].sort((a, b) => b[1] - a[1]).map(([k, n]) => <span key={k} className="chip">{k} · {n}</span>)}
      </div>
      {GROUPS.map(([kind, label]) => {
        const rows = d.items.filter(r => r.kind === kind);
        if (!rows.length) return null;
        return (
          <div key={kind} className="col" style={{ gap: 6 }}>
            <span className="label">{label}</span>
            {rows.map(r => <Row key={r.id} r={r} />)}
          </div>
        );
      })}
      {blocked.filter(r => r.kind === "tool").length > 0 && (
        <div className="col" style={{ gap: 6 }}>
          <span className="label">Tools not usable now</span>
          {blocked.filter(r => r.kind === "tool").map(r => <Row key={r.id} r={r} />)}
        </div>
      )}
    </div>
  );
}

function Row({ r }: { r: CapabilityRow }) {
  const ok = USABLE.has(r.state);
  return (
    <div className="row" style={{ gap: 10, fontSize: 13 }}>
      <span className={`tag ${ok ? "g" : r.state === "loading" ? "a" : "r"}`}>{r.state}</span>
      <b style={{ fontWeight: 600 }}>{r.name}</b>
      <span className="muted" style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{r.reason || r.description}</span>
    </div>
  );
}

import "@xyflow/react/dist/base.css";
import { Background, type Edge, Handle, type Node, type NodeProps, Position, ReactFlow } from "@xyflow/react";
import { useCallback, useEffect, useMemo, useState } from "react";
import type { Agent, AgentGraph, SharedEntry } from "@/contract/types";
import { themeIsLight } from "@/lib/color";
import { Icon, type IconName } from "@/lib/icons";
import { Confirm } from "@/overlays/Confirm";
import { useBackend } from "@/rpc/BackendProvider";
import { useAppearance } from "@/store/settings";
import { useUi } from "@/store/ui";
import { CanvasFrame } from "./CanvasFrame";
import { gridAt } from "./layout";

const TABS = ["The team", "One agent"] as const;
type Tab = (typeof TABS)[number];

const ROLE_ICON: [RegExp, IconName][] = [[/^alpha/i, "sparkles"], [/investig/i, "search"], [/review/i, "eye"], [/test|runner/i, "terminal"]];
const iconOf = (role: string) => ROLE_ICON.find(([re]) => re.test(role))?.[1] ?? "workflow";
const ENTRY_DOT: Record<SharedEntry["status"], string> = { unverified: "unv", confirmed: "done", reliable: "run", outdated: "", contradicted: "fail" };

function cardClass(a: Agent) {
  if (a.id === "alpha") return "alpha";
  if (a.state === "resting") return "rest";
  return a.state === "running" ? "run" : a.state === "waiting" || a.state === "blocked" ? "wait" : "";
}
function iconColor(a: Agent) {
  return a.id === "alpha" ? "var(--acc)" : a.state === "resting" ? "var(--text-3)" : a.state === "waiting" ? "var(--wait)" : "var(--mind)";
}

function AgentCard({ a, onSelect, selected, width = 250 }: { a: Agent; onSelect?: () => void; selected?: boolean; width?: number | string }) {
  const pct = a.maxSteps ? Math.round((a.step / a.maxSteps) * 100) : 0;
  return (
    <div className={`node ${cardClass(a)}`} style={{ position: "relative", width, outline: selected ? "2px solid var(--acc-line)" : undefined, cursor: onSelect ? "pointer" : undefined }}
      onClick={onSelect} role={onSelect ? "button" : undefined} aria-label={onSelect ? `Select ${a.role}` : undefined}>
      <div className="nh">
        <span className="ic" style={{ color: iconColor(a) }}><Icon name={iconOf(a.role)} size={16} /></span>
        <span className="nn">{a.role}</span><span className="cx">{a.state === "resting" ? "resting" : a.cortex}</span>
      </div>
      {(a.keeps || a.objective) && <div className="nd">{a.keeps ? `Keeps: ${a.keeps}` : a.objective}</div>}
      {a.state === "running" && <div className="bar"><i style={{ width: `${pct}%` }} /></div>}
      <div className="nm">
        <span>{a.state === "resting" ? `${a.jobs ?? 0} ${a.jobs === 1 ? "job" : "jobs"}` : a.state === "waiting" ? `0/${a.maxSteps}` : `step ${a.step}/${a.maxSteps}`}</span>
        <span>{a.id === "alpha" ? "" : `track ${a.track[0]}/${a.track[1]}`}</span>
      </div>
    </div>
  );
}

function EntryCard({ e, by }: { e: SharedEntry; by: string }) {
  const cls = e.status === "unverified" ? "unv" : e.status === "confirmed" ? "conf" : "";
  return (
    <div className={`entry ${cls}`} style={{ position: "relative" }}>
      <div className="row">
        <span className={`tag ${e.kind === "failure" ? "r" : "g"}`}>{e.kind}</span>
        {e.status === "unverified" ? <span className="tag g" style={{ border: "1px dashed var(--text-4)" }}>unverified</span>
          : <span className="tag l"><Icon name="check" size={11} /> {e.status}</span>}
      </div>
      <div>{e.text}</div>
      <div className="muted" style={{ fontSize: 11.5 }}>by {by}{e.status === "unverified" ? " · Alpha checks one before trusting it" : ` · step ${e.step}`}</div>
    </div>
  );
}

type AgentNode = Node<{ a: Agent; selected: boolean; onSelect: () => void }, "agent">;
type EntryNode = Node<{ e: SharedEntry; by: string }, "entry">;

/** The resting ground, in its own popup (like the tool library): finished specialists as cards, each one wakeable. */
function RestingGround({ resting, onWake, onClose }: { resting: Agent[]; onWake: (a: Agent) => void; onClose: () => void }) {
  useEffect(() => {
    useUi.setState(s => ({ modals: s.modals + 1 }));
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); };
    window.addEventListener("keydown", esc);
    return () => { window.removeEventListener("keydown", esc); useUi.setState(s => ({ modals: Math.max(0, s.modals - 1) })); };
  }, [onClose]);
  return (
    <>
      <div className="scrim" onClick={onClose} aria-hidden />
      <div className="modal tool-library resting-ground" role="dialog" aria-modal="true" aria-label="Resting ground">
        <div className="tl-head">
          <div className="col" style={{ gap: 4 }}>
            <b style={{ fontSize: 20, fontWeight: 600 }}>Resting ground</b>
            <span className="muted" style={{ fontSize: 13 }}>Finished specialists keep what they confirmed. Alpha wakes one for similar work, or you can.</span>
          </div>
          <button type="button" className="ib" style={{ marginLeft: "auto" }} aria-label="Close" onClick={onClose}><Icon name="x" /></button>
        </div>
        <div className="tl-grid rg-grid">
          {resting.map(a => (
            <div key={a.id} className="col rg-card" style={{ gap: 8 }}>
              <AgentCard a={a} width="100%" />
              <button type="button" className="btn sm" aria-label={`Wake ${a.role}`} onClick={() => onWake(a)}><Icon name="zap" size={13} /> Wake</button>
            </div>
          ))}
          {resting.length === 0 && <div className="placeholder" style={{ gridColumn: "1 / -1" }}>No one is resting. Specialists come here when their job is done.</div>}
        </div>
      </div>
    </>
  );
}

/** Invisible connection points: xyflow draws an edge only between handles. */
const Ends = () => (
  <>
    <Handle type="target" position={Position.Top} isConnectable={false} style={HANDLE} />
    <Handle type="source" position={Position.Bottom} isConnectable={false} style={HANDLE} />
  </>
);
const HANDLE: React.CSSProperties = { opacity: 0, width: 1, height: 1, minWidth: 0, minHeight: 0, border: 0 };

const NODE_TYPES = {
  agent: ({ data }: NodeProps<AgentNode>) => <><Ends /><AgentCard a={data.a} selected={data.selected} onSelect={data.onSelect} /></>,
  entry: ({ data }: NodeProps<EntryNode>) => <><Ends /><EntryCard e={data.e} by={data.by} /></>,
};

const EDGE = { stroke: "var(--line-3)", strokeWidth: 1.5 };
const LABEL = { fill: "var(--text-3)", fontFamily: "JetBrains Mono, monospace", fontSize: 10.5 };

/** Agents.dc.html: Alpha, the specialists it sent out, what they wrote to the job record, and who is resting. */
export function AgentsCanvas({ sessionId }: { sessionId: string }) {
  const c = useBackend();
  const setUi = useUi(s => s.set);
  const go = useUi(s => s.go);
  const theme = useAppearance(s => s.a.theme);
  const light = useMemo(() => themeIsLight(), [theme]);   // the board follows the theme (it was always dark)
  const [g, setG] = useState<AgentGraph | null>(null);
  const [tab, setTab] = useState<Tab>("The team");
  const [restOpen, setRestOpen] = useState(false);
  const closeRest = useCallback(() => setRestOpen(false), []);
  const [sel, setSel] = useState<string | null>(null);
  const [stopping, setStopping] = useState<Agent | null>(null);

  useEffect(() => {
    if (sessionId) void c.call("agents.graph", { sessionId }).then(setG).catch(() => {});
    return c.onEvent(e => { if (e.type === "agents" && e.sessionId === sessionId) setG(e.graph); });
  }, [c, sessionId]);

  const agents = g?.agents ?? [];
  const alpha = agents.find(a => a.id === "alpha");
  const team = agents.filter(a => a.id !== "alpha" && a.state !== "resting");
  const resting = agents.filter(a => a.state === "resting");
  const selected = agents.find(a => a.id === sel) ?? team.find(a => a.state === "running") ?? alpha;
  const wake = (a: Agent) => void c.call("agents.wake", { sessionId, agentId: a.id });

  const { nodes, edges } = useMemo(() => {
    const nodes: Node[] = [], edges: Edge[] = [];
    if (!g) return { nodes, edges };
    const shown = tab === "One agent" && selected ? [selected] : team;
    {
      if (alpha && tab === "The team") nodes.push({ id: alpha.id, type: "agent", position: { x: 366, y: 36 }, data: { a: alpha, selected: selected?.id === alpha.id, onSelect: () => setSel(alpha.id) } });
      shown.forEach((a, i) => {
        const pos = tab === "One agent" ? { x: 366, y: 60 } : gridAt(i, 3, 52, 236, 314, 380);
        nodes.push({ id: a.id, type: "agent", position: pos, data: { a, selected: selected?.id === a.id, onSelect: () => setSel(a.id) } });
        if (a.spawnedBy && tab === "The team" && nodes.some(n => n.id === a.spawnedBy)) {
          edges.push({ id: `s-${a.id}`, source: a.spawnedBy, target: a.id, label: a.state === "waiting" ? undefined : "spawned", style: { ...EDGE, strokeDasharray: a.state === "waiting" ? "4 5" : undefined }, labelStyle: LABEL, labelBgStyle: { fill: "var(--bg)" } });
        }
        g.entries.filter(e => e.writtenBy === a.id).forEach((e, k) => {
          const id = `e-${e.id}`;
          nodes.push({ id, type: "entry", position: { x: pos.x, y: pos.y + 184 + k * 130 }, data: { e, by: a.role } });
          edges.push({ id: `w-${e.id}`, source: a.id, target: id, label: "writes", style: { ...EDGE, stroke: "var(--mind)" }, labelStyle: LABEL, labelBgStyle: { fill: "var(--bg)" } });
          for (const r of e.readBy) if (nodes.some(n => n.id === r) || r === "alpha") {
            edges.push({ id: `r-${e.id}-${r}`, source: id, target: r, label: "reads next step", style: { stroke: "var(--acc)", strokeWidth: 1.5, strokeDasharray: "5 5" }, labelStyle: { ...LABEL, fill: "var(--acc-3)" }, labelBgStyle: { fill: "var(--bg)" } });
          }
        });
      });
    }
    return { nodes, edges };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [g, tab, selected?.id]);

  const shared = g?.entries ?? [];

  const inspector = selected ? (
    <>
      <div className="col" style={{ gap: 4 }}>
        <span className="label">Selected</span>
        <div className="row"><b style={{ fontSize: 17, fontWeight: 600 }}>{selected.role}</b><span className="cx">{selected.cortex}</span></div>
        <div className="muted" style={{ fontSize: 12.5 }}>
          {selected.id === "alpha" ? "Holds the mission and every tool. " : `Tools: ${selected.tools.join(", ") || "none"}. `}
          {selected.maxSteps ? `Its own budget of ${selected.maxSteps} steps. ` : ""}
          {selected.id === "alpha" ? "" : "It may not do more than these, and learning never widens that."}
        </div>
      </div>
      <div className="row wrap">
        <button className="btn sm" type="button" onClick={() => go({ view: "session", id: sessionId })}><Icon name="eye" size={14} /> Watch its steps</button>
        <button className="btn sm" type="button" onClick={() => setUi({ overlay: "cortex" })}><Icon name="zap" size={14} /> Switch cortex</button>
        {selected.id !== "alpha" && (selected.state === "running" || selected.state === "waiting" || selected.state === "blocked") && (
          <button className="btn sm danger" type="button" onClick={() => setStopping(selected)}><Icon name="stop" size={13} /> Stop</button>
        )}
      </div>
      <div className="label" style={{ marginTop: 6 }}>Shared state &middot; this job</div>
      <div className="list">
        {shared.map(e => (
          <div key={e.id} className="li">
            <span className={`dot ${e.kind === "failure" ? "fail" : ENTRY_DOT[e.status]}`} style={e.kind === "decision" ? { background: "var(--acc)" } : undefined} />
            <div className="t"><div>{e.text}</div><div>{e.kind} &middot; {e.by} &middot; {e.status === "unverified" || e.status === "confirmed" ? e.status : `step ${e.step}`}</div></div>
          </div>
        ))}
      </div>
      <div className="card" style={{ padding: "12px 14px", fontSize: 12.5, color: "var(--text-2)", lineHeight: 1.5 }}>
        Specialists don&rsquo;t message each other. They write here, tagged with who wrote it, and only confirmed entries reach Alpha&rsquo;s lasting memory when it sleeps.
      </div>
    </>
  ) : <div className="placeholder">{sessionId ? "No agents yet." : "Agents appear here when Alpha works on a job. Start one from Code."}</div>;

  return (
    <CanvasFrame title="Agents" sessionId={sessionId} tabs={TABS} tab={tab} onTab={setTab} inspector={inspector} selection={sel}
      extra={<button type="button" className="pill" aria-label={`Open the resting ground (${resting.length} resting)`} onClick={() => setRestOpen(true)}>
        <Icon name="moon" size={14} /><span className="rg-word">Resting ground</span>{resting.length > 0 && <span className="n">{resting.length}</span>}</button>}
      legend={[[{ background: "var(--acc)" }, "Alpha"], [{ background: "var(--mind)" }, "running"], [{ background: "var(--wait)" }, "waiting"], [{ border: "1.5px dashed var(--text-2)" }, "unverified"]]}>
      <div className="board">
        <ReactFlow nodes={nodes} edges={edges} nodeTypes={NODE_TYPES} fitView fitViewOptions={{ padding: 0.15, maxZoom: 1 }}
          minZoom={0.3} maxZoom={1.6} nodesConnectable={false} proOptions={{ hideAttribution: true }} colorMode={light ? "light" : "dark"}>
          <Background gap={18} size={1} color="var(--hover)" />
        </ReactFlow>
      </div>
      {restOpen && <RestingGround resting={resting} onWake={a => { wake(a); setRestOpen(false); }} onClose={closeRest} />}
      {stopping && (
        <Confirm title={`Stop ${stopping.role}?`} confirmLabel="Stop" danger onCancel={() => setStopping(null)}
          onConfirm={() => { const a = stopping; setStopping(null); void c.call("agents.stop", { sessionId, agentId: a.id }); }}
          body={<>It stops at its next step. What it wrote to the job record stays, marked as it is.</>} />
      )}
    </CanvasFrame>
  );
}

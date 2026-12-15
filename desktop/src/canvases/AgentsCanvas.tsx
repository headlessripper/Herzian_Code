import { useTick } from "@/lib/refresh";
import { usePersisted } from "@/lib/persist";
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

const TOOL_CHOICES = ["read_file", "list_files", "grep", "glob", "outline", "write_file", "edit_file", "run_command", "run_tests", "web_search", "browse"];

/** Make or change one of the person's own agents: a name, what it is for, its instructions, the tools it may use. */
function AgentEditor({ onSaved, onCancel }: { onSaved: () => void; onCancel: () => void }) {
  const c = useBackend();
  const [role, setRole] = useState("");
  const [description, setDescription] = useState("");
  const [prompt, setPrompt] = useState("");
  const [tools, setTools] = useState<string[]>(["read_file", "list_files", "grep"]);
  const [maxSteps, setMaxSteps] = useState(40);
  const [err, setErr] = useState<string | null>(null);
  const save = async () => {
    try {
      await c.call("agents.save", { agent: { role: role.trim(), description: description.trim(), prompt: prompt.trim() || undefined, tools, maxSteps } });
      onSaved();
    } catch (e) { setErr(e instanceof Error ? e.message : String(e)); }
  };
  return (
    <form className="card add-form" style={{ gridColumn: "1 / -1" }} onSubmit={e => { e.preventDefault(); void save(); }}>
      <label>Name<input className="field" aria-label="Agent name" placeholder="Security reviewer" value={role} onChange={e => setRole(e.target.value)} /></label>
      <label>What it is for<input className="field" aria-label="What the agent is for" placeholder="Reads a diff and lists security problems" value={description} onChange={e => setDescription(e.target.value)} /></label>
      <label>Instructions<textarea className="field" rows={3} aria-label="Agent instructions" placeholder="How it should work and what it should hand back." value={prompt} onChange={e => setPrompt(e.target.value)} /></label>
      <fieldset className="row wrap" style={{ gap: 6, border: 0, padding: 0 }} aria-label="Tools it may use">
        {TOOL_CHOICES.map(t => (
          <label key={t} className={tools.includes(t) ? "chip on" : "chip"} style={{ cursor: "pointer", position: "relative" }}>
            <input type="checkbox" className="sr-only" checked={tools.includes(t)} onChange={() => setTools(x => x.includes(t) ? x.filter(y => y !== t) : [...x, t])} />
            <span className="mono" style={{ fontSize: 11.5 }}>{t}</span>
          </label>
        ))}
      </fieldset>
      <label className="row" style={{ gap: 8 }}>Step budget<input className="field" type="number" min={5} max={400} style={{ width: 90 }} aria-label="Step budget" value={maxSteps} onChange={e => setMaxSteps(Number(e.target.value) || 40)} /></label>
      {err && <span className="tag r">{err}</span>}
      <div className="row" style={{ justifyContent: "flex-end", gap: 8 }}>
        <button type="button" className="btn sm ghost" onClick={onCancel}>Cancel</button>
        <button type="submit" className="btn sm pri" disabled={!role.trim()}>Save agent</button>
      </div>
    </form>
  );
}

/** The resting ground, in its own popup: every agent that can be sent out (presets, your own, plugins'), each deployable with a job. */
function RestingGround({ resting, onWake, onDeploy, onDelete, onClose, onChanged, err }: {
  resting: Agent[]; onWake: (a: Agent) => void; onDeploy: (a: Agent, objective: string) => void; onDelete: (a: Agent) => void;
  onClose: () => void; onChanged: () => void; err?: string | null;
}) {
  const [jobs, setJobs] = useState<Record<string, string>>({});
  const [making, setMaking] = useState(false);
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
            <span className="muted" style={{ fontSize: 13 }}>Every agent Alpha can send out. Give one a job and deploy it, or make your own.</span>
          </div>
          <button type="button" className="btn sm" style={{ marginLeft: "auto" }} onClick={() => setMaking(m => !m)} aria-expanded={making}><Icon name="plus" size={13} /> New agent</button>
          <button type="button" className="ib" aria-label="Close" onClick={onClose}><Icon name="x" /></button>
        </div>
        {err && <div className="tag r" role="alert" style={{ margin: "0 20px", whiteSpace: "normal" }}>{err}</div>}
        <div className="tl-grid rg-grid">
          {making && <AgentEditor onSaved={() => { setMaking(false); onChanged(); }} onCancel={() => setMaking(false)} />}
          {resting.map(a => {
            const job = jobs[a.id] ?? "";
            return (
              <div key={a.id} className="col rg-card" style={{ gap: 8 }}>
                <AgentCard a={a} width="100%" />
                {a.kind && a.kind !== "preset" && <span className="tag l" style={{ alignSelf: "flex-start" }}>{a.kind === "custom" ? "yours" : "from a plugin"}</span>}
                <input className="field" aria-label={`Job for ${a.role}`} placeholder="What should it do? (blank: its last job)" value={job}
                  onChange={e => setJobs(j => ({ ...j, [a.id]: e.target.value }))}
                  onKeyDown={e => { if (e.key === "Enter" && job.trim()) onDeploy(a, job.trim()); }} />
                <div className="row" style={{ gap: 6 }}>
                  <button type="button" className="btn sm pri grow" aria-label={job.trim() ? `Deploy ${a.role}` : `Wake ${a.role}`}
                    onClick={() => (job.trim() ? onDeploy(a, job.trim()) : onWake(a))}>
                    <Icon name="zap" size={13} /> {job.trim() ? "Deploy" : "Wake"}</button>
                  {a.kind === "custom" && <button type="button" className="btn sm ghost" aria-label={`Delete ${a.role}`} onClick={() => onDelete(a)}><Icon name="trash" size={13} /></button>}
                </div>
              </div>
            );
          })}
          {resting.length === 0 && !making && <div className="placeholder" style={{ gridColumn: "1 / -1" }}>No agents yet. Make one with New agent.</div>}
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
  const [tab, setTab] = usePersisted<Tab>("agents.tab", "The team", t => (TABS as readonly string[]).includes(t));
  const [restOpen, setRestOpen] = useState(false);
  const closeRest = useCallback(() => setRestOpen(false), []);
  const [sel, setSel] = useState<string | null>(null);
  const [stopping, setStopping] = useState<Agent | null>(null);
  const tick = useTick();

  const [err, setErr] = useState<string | null>(null);
  const reload = useCallback(() => { if (sessionId) void c.call("agents.graph", { sessionId }).then(setG).catch(() => {}); }, [c, sessionId]);
  useEffect(() => {
    reload();
    return c.onEvent(e => { if (e.type === "agents" && e.sessionId === sessionId) setG(e.graph); });
  }, [c, sessionId, tick, reload]);
  const deploy = (a: Agent, objective: string) => {
    setErr(null);
    void c.call("agents.deploy", { sessionId, agentId: a.id, objective })
      .then(r => { setRestOpen(false); setSel(r.id); setTab("The team"); reload(); })
      .catch(e => setErr(e instanceof Error ? e.message : String(e)));
  };
  const remove = (a: Agent) => void c.call("agents.delete", { id: a.id }).then(reload).catch(() => {});

  const agents = g?.agents ?? [];
  const alpha = agents.find(a => a.id === "alpha");
  const team = agents.filter(a => a.id !== "alpha" && a.state !== "resting");
  const resting = agents.filter(a => a.state === "resting");
  const selected = agents.find(a => a.id === sel) ?? team.find(a => a.state === "running") ?? alpha;
  const wake = (a: Agent) => {
    setErr(null);
    void c.call("agents.wake", { sessionId, agentId: a.id })
      .then(r => { setRestOpen(false); if (r && "id" in r && r.id) setSel(String(r.id)); setTab("The team"); reload(); })
      .catch(e => setErr(e instanceof Error ? e.message : String(e)));
  };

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
      {err && <span className="tag r" style={{ whiteSpace: "normal" }}>{err}</span>}
      {selected.kind === "run" && (
        <>
          <div className="label" style={{ marginTop: 6 }}>Its job</div>
          <div className="muted" style={{ fontSize: 12.5 }}>{selected.objective}</div>
          {selected.contract && <>
            <div className="label" style={{ marginTop: 6 }}>Contract</div>
            <div className="muted" style={{ fontSize: 12.5 }}>
              Owes {selected.contract.deliverable === "change" ? "a checked change to the files" : "a report with evidence"} &middot; {selected.contract.maxSteps} steps
              {selected.contract.doneWhen.length > 0 && <ul style={{ margin: "4px 0 0 16px", padding: 0 }}>{selected.contract.doneWhen.map((d, i) => <li key={i}>{d}</li>)}</ul>}
            </div>
          </>}
          {selected.task && selected.task !== "running" && <>
            <div className="label" style={{ marginTop: 6 }}>Ended</div>
            <div style={{ fontSize: 12.5 }}><b>{selected.task}</b>{selected.why ? <span className="muted"> &middot; {selected.why}</span> : null}
              {selected.tokens ? <span className="muted"> &middot; {selected.tokens.toLocaleString()} tokens</span> : null}</div>
            {selected.report?.evidence && <div className="muted" style={{ fontSize: 12.5 }}>Evidence: {selected.report.evidence}</div>}
            {selected.report?.left && selected.report.left.toLowerCase() !== "none" && <div className="muted" style={{ fontSize: 12.5 }}>Left: {selected.report.left}</div>}
          </>}
          {!!selected.log?.length && <>
            <div className="label" style={{ marginTop: 6 }}>What it did</div>
            <ol className="agent-log mono">{selected.log.map((l, i) => <li key={i}>{l}</li>)}</ol>
          </>}
          {selected.result && <>
            <div className="label" style={{ marginTop: 6 }}>What it found</div>
            <div className="card agent-result">{selected.result}</div>
          </>}
        </>
      )}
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
      extra={<>
        <button type="button" className="pill" disabled={!sessionId} title={sessionId ? "Send an agent to work on this session" : "Open a session first: agents work on a session's job"} onClick={() => setRestOpen(true)}><Icon name="zap" size={14} /> Deploy an agent</button>
        <button type="button" className="pill" aria-label={`Open the resting ground (${resting.length} resting)`} onClick={() => setRestOpen(true)}>
          <Icon name="moon" size={14} /><span className="rg-word">Resting ground</span>{resting.length > 0 && <span className="n">{resting.length}</span>}</button>
      </>}
      legend={[[{ background: "var(--acc)" }, "Alpha"], [{ background: "var(--mind)" }, "running"], [{ background: "var(--wait)" }, "waiting"], [{ border: "1.5px dashed var(--text-2)" }, "unverified"]]}>
      <div className="board">
        <ReactFlow nodes={nodes} edges={edges} nodeTypes={NODE_TYPES} fitView fitViewOptions={{ padding: 0.15, maxZoom: 1 }}
          minZoom={0.3} maxZoom={1.6} nodesConnectable={false} proOptions={{ hideAttribution: true }} colorMode={light ? "light" : "dark"}>
          <Background gap={18} size={1} color="var(--hover)" />
        </ReactFlow>
        {nodes.length === 0 && (
          <div className="canvas-empty">
            <Icon name="workflow" size={22} />
            <b>No agents at work</b>
            <span>When Alpha takes on a job it brings in specialists (a reviewer, a tester, a researcher). They show up here with what each is doing.</span>
            <button type="button" className="btn sm pri" onClick={() => go({ view: "new" })}>Start a job in Code</button>
          </div>
        )}
      </div>
      {restOpen && <RestingGround resting={resting} onWake={wake} err={err} onDeploy={deploy} onDelete={remove}
        onClose={closeRest} onChanged={reload} />}
      {stopping && (
        <Confirm title={`Stop ${stopping.role}?`} confirmLabel="Stop" danger onCancel={() => setStopping(null)}
          onConfirm={() => { const a = stopping; setStopping(null); void c.call("agents.stop", { sessionId, agentId: a.id }); }}
          body={<>It stops at its next step. What it wrote to the job record stays, marked as it is.</>} />
      )}
    </CanvasFrame>
  );
}

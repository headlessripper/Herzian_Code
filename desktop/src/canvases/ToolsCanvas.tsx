import { useTick } from "@/lib/refresh";
import { usePersisted } from "@/lib/persist";
import { useCallback, useEffect, useRef, useState } from "react";
import type { ForgeStage, ToolBoardRow, ToolBoardState, ToolNode } from "@/contract/types";
import { Icon, type IconName } from "@/lib/icons";
import { Confirm } from "@/overlays/Confirm";
import { useBackend } from "@/rpc/BackendProvider";
import { useUi } from "@/store/ui";
import { Capabilities } from "./Capabilities";
import { CanvasFrame } from "./CanvasFrame";
import { gridAt } from "./layout";

const TABS = ["Toolbox", "States", "Capabilities", "Forge", "Usage"] as const;
/** The Tool Board: how far each tool is from running, left to right. */
const STATES: [ToolBoardState, string, string][] = [
  ["installed", "Installed", "known to Herzian, its server not up"], ["connected", "Connected", "its server is up, but it is off"],
  ["available", "Available", "on for jobs"], ["exposed", "Exposed", "in a running job's tool list"], ["executing", "Executing", "a call in flight"],
];
const GAP = 30;
type Tab = (typeof TABS)[number];

export const LIFECYCLE: [ForgeStage, string][] = [
  ["proposed", "Proposed"], ["tested", "Tested"], ["judged", "Judged"], ["registered", "Registered"], ["in-use", "In use"], ["retired", "Retired"],
];
const BUILTIN_ICON: Record<string, IconName> = { edit: "file", shell: "terminal", run_tests: "check", screenshot: "camera", browser: "globe" };
const PLUGIN_ICON: Record<string, IconName> = { github: "github", aretlyx: "plug", postgres: "db" };
const pct = (x: number | null) => (x == null ? "no track yet" : `${Math.round(x * 100)}% as predicted`);

function ToolCard({ t, x, y, w = 290, selected, onSelect }: { t: ToolNode; x: number; y: number; w?: number; selected: boolean; onSelect: () => void }) {
  const cls = t.kind === "builtin" ? "" : t.stage === "retired" ? "rest" : t.kind;
  const icon: IconName = t.kind === "builtin" ? BUILTIN_ICON[t.id] ?? "blocks" : t.kind === "plugin" ? PLUGIN_ICON[t.id] ?? "plug" : "hammer";
  const color = t.stage === "retired" ? "var(--text-3)" : t.kind === "builtin" ? "var(--text-2)" : t.kind === "plugin" ? "var(--mind)" : t.kind === "trial" ? "var(--wait)" : "var(--acc)";
  const cx = t.kind === "trial" ? "on trial" : t.kind === "builtin" ? t.perms : t.kind === "plugin" ? (t.stage === "retired" ? "off" : t.note?.split(" · ")[0] ?? "plugin") : t.version ?? "";
  const meta: [string, string] = t.kind === "builtin" ? [`${t.uses} uses`, pct(t.asPredicted)]
    : t.kind === "plugin" ? [t.note?.split(" · ").slice(1).join(" · ") || "plugin", t.perms]
    : [t.tests ? `${t.tests[0]}/${t.tests[1]} tests` : "", t.kind === "trial" ? t.perms : `used ${t.uses} times`];
  return (
    <div className={`node ${cls}`} role="button" tabIndex={0} aria-label={`Select ${t.name}`} aria-pressed={selected} data-tool={t.id}
      style={{ left: x, top: y, width: w, cursor: "pointer", borderColor: selected ? "var(--acc-line)" : undefined }}
      onClick={onSelect} onKeyDown={e => { if (e.key === "Enter") onSelect(); }}>
      <div className="nh"><span className="ic" style={{ color }}><Icon name={icon} size={16} /></span><span className="nn">{t.name}</span><span className="cx">{cx}</span></div>
      {t.kind !== "builtin" && t.kind !== "plugin" && t.note && <div className="nd">{t.note}</div>}
      <div className="nm"><span>{meta[0]}</span><span>{meta[1]}</span></div>
    </div>
  );
}

function Lifecycle({ t, onApprove, onReject }: { t: ToolNode; onApprove: () => void; onReject: () => void }) {
  const at = LIFECYCLE.findIndex(([s]) => s === t.stage);
  const failing = t.tests && t.tests[0] < t.tests[1];
  return (
    <div className="col" style={{ gap: 18 }}>
      <ol className="row" aria-label={`Lifecycle of ${t.name}`} style={{ gap: 12, alignItems: "flex-start", listStyle: "none", margin: 0, padding: 0 }}>
        {LIFECYCLE.map(([s, label], i) => {
          const col = i < at ? "var(--ok)" : i === at ? (failing ? "var(--bad)" : "var(--acc)") : "var(--text-4)";
          const sub = s === "tested" && t.tests ? `${t.tests[0]}/${t.tests[1]} tests pass`
            : s === "judged" ? "you review its code and permissions"
            : s === "proposed" ? (t.createdBy ? `in “${t.createdBy}”` : "Alpha noticed a gap")
            : s === "registered" ? "in the toolbox, track record starts" : s === "in-use" ? `${t.uses} uses` : "kept for its history";
          return (
            <li key={s} aria-current={i === at ? "step" : undefined} className="col" style={{ flex: 1, gap: 8, minWidth: 0 }}>
              <div className="row">
                <span style={{ width: 30, height: 30, borderRadius: "50%", display: "grid", placeItems: "center", border: `1.5px solid ${col}`, color: col }}>
                  <Icon name={i < at ? "check" : i === at ? "eye" : "blocks"} size={14} />
                </span>
                {i < LIFECYCLE.length - 1 && <span style={{ flex: 1, height: 1.5, background: "var(--line-3)" }} />}
              </div>
              <b style={{ fontSize: 13.5, fontWeight: 600 }}>{label}</b>
              <span className="muted" style={{ fontSize: 12 }}>{sub}</span>
            </li>
          );
        })}
      </ol>
      {t.kind === "trial" && t.stage !== "retired" && (
        <div className="row">
          <button type="button" className="btn sm pri" onClick={onApprove}><Icon name="check" size={14} /> Approve</button>
          <button type="button" className="btn sm" onClick={onReject}>Reject</button>
          <span className="muted" style={{ fontSize: 12, marginLeft: "auto" }}>Permissions: {t.perms}</span>
        </div>
      )}
    </div>
  );
}

/** Tools.dc.html: what Alpha can use (built in, forged, plugins), the forge, and how each tool has done. */
export function ToolsCanvas({ sessionId }: { sessionId: string }) {
  const c = useBackend();
  const setUi = useUi(s => s.set);
  const [tools, setTools] = useState<ToolNode[]>([]);
  const [tab, setTab] = usePersisted<Tab>("tools.tab", "Toolbox", t => (TABS as readonly string[]).includes(t));
  const board = useRef<HTMLDivElement>(null);
  const [boardW, setBoardW] = useState(1000);
  useEffect(() => {
    const el = board.current;
    if (!el || typeof ResizeObserver === "undefined") return;
    const ro = new ResizeObserver(() => setBoardW(el.clientWidth));
    ro.observe(el);
    return () => ro.disconnect();
  }, []);
  const [sel, setSel] = useState<string | null>(null);
  const [approving, setApproving] = useState<ToolNode | null>(null);
  const [rows, setRows] = useState<ToolBoardRow[]>([]);
  const load = useCallback(() => {
    void c.call("tools.list", {}).then(setTools).catch(() => {});
    void c.call("tools.board", {}).then(setRows).catch(() => {});
  }, [c]);
  const tick = useTick();
  useEffect(load, [load, tick]);

  const builtin = tools.filter(t => t.kind === "builtin");
  const used = builtin.filter(t => t.uses > 0), quiet = builtin.filter(t => t.uses === 0);
  const forged = tools.filter(t => t.kind === "forged" || t.kind === "trial");
  const plugins = tools.filter(t => t.kind === "plugin");
  const trial = tools.find(t => t.kind === "trial" && t.stage !== "retired") ?? forged[forged.length - 1];
  const selected = tools.find(t => t.id === sel) ?? tools.find(t => t.kind === "forged");

  const review = async (t: ToolNode, verdict: "approve" | "reject") => {
    setApproving(null);
    await c.call("tools.review", { toolId: t.id, verdict });
    load();
  };
  const lifecycle = trial && <Lifecycle t={trial} onApprove={() => setApproving(trial)} onReject={() => void review(trial, "reject")} />;

  const inspector = selected ? (
    <>
      <div className="col" style={{ gap: 6 }}>
        <span className="label">Selected &middot; {selected.kind === "builtin" ? "built in" : selected.kind}</span>
        <div className="row"><b style={{ fontSize: 17, fontWeight: 600 }}>{selected.name}</b>{selected.version && <span className="cx">{selected.version}</span>}</div>
        <div className="muted" style={{ fontSize: 12.5 }}>{selected.perms}</div>
      </div>
      {selected.history.length > 0 && (
        <>
          <div className="label">Versions</div>
          <div className="list">
            {selected.history.map((h, i) => (
              <div key={h.version} className="li"><span className={i === 0 ? "dot done" : "dot"} /><div className="t"><div>{h.version} &middot; {h.note.split(" · ")[0]}</div><div>{h.date}{h.note.includes(" · ") ? ` · ${h.note.split(" · ").slice(1).join(" · ")}` : ""}</div></div></div>
            ))}
          </div>
        </>
      )}
      <div className="label">History</div>
      <div className="col" style={{ gap: 6, fontSize: 13 }}>
        <div>{selected.createdBy ? <>Created in &ldquo;{selected.createdBy}&rdquo;</> : selected.kind === "builtin" ? "Built in" : "Added by you"}</div>
        <div className="muted">{selected.helped.length ? <>Helped: {selected.helped.join(", ")}</> : "No jobs helped yet."}</div>
        <div className="muted">{selected.uses} uses &middot; {pct(selected.asPredicted)}{selected.tests ? ` · ${selected.tests[0]}/${selected.tests[1]} tests` : ""}</div>
      </div>
    </>
  ) : <div className="placeholder">Pick a tool.</div>;

  const forgedCount = tools.filter(t => t.kind === "forged").length;
  // Three columns that fit the board: cards shrink with the window instead of running off it.
  const colW = Math.max(200, Math.min(290, Math.floor((boardW - 2 * 32 - 2 * GAP) / 3)));
  const X = [32, 32 + colW + GAP, 32 + 2 * (colW + GAP)];
  return (
    <CanvasFrame title="Tools" sessionId={sessionId} tabs={TABS} tab={tab} onTab={setTab} inspector={inspector} selection={sel}
      live={<button type="button" className="pill" style={{ fontSize: 12.5 }} onClick={() => setUi({ overlay: "tools" })} aria-label="Open the tool library"><span className="dot run" />{tools.length} tools &middot; {forgedCount} forged</button>}
      legend={[[{ background: "var(--text-2)" }, "built in"], [{ background: "var(--acc)" }, "forged"], [{ background: "var(--mind)" }, "plugin"], [{ border: "1.5px dashed var(--wait)" }, "on trial"]]}>
      <div className="board" ref={board} style={{ overflow: "auto" }}>
        {tab === "Toolbox" && (
          <>
            <div className="label" style={{ position: "absolute", left: 32, top: 24 }}>Built in</div>
            <div className="label" style={{ position: "absolute", left: X[1], top: 24 }}>Forged by Alpha</div>
            <div className="label" style={{ position: "absolute", left: X[2], top: 24 }}>Plugins and connectors</div>
            {used.map((t, i) => <ToolCard key={t.id} t={t} {...gridAt(i, 1, X[0], 50, 0, 90)} w={colW} selected={t === selected} onSelect={() => setSel(t.id)} />)}
            <button type="button" className="chip dash" style={{ position: "absolute", left: X[0], top: 50 + used.length * 90 + 2, width: colW, justifyContent: "center" }}
              onClick={() => setUi({ overlay: "tools" })}><Icon name="blocks" size={14} /> Tool library{quiet.length ? ` · ${builtin.length} built in` : ""}</button>
            {forged.map((t, i) => <ToolCard key={t.id} t={t} {...gridAt(i, 1, X[1], 50, 0, 130)} w={colW} selected={t === selected} onSelect={() => setSel(t.id)} />)}
            {plugins.map((t, i) => <ToolCard key={t.id} t={t} {...gridAt(i, 1, X[2], 50, 0, 90)} w={colW} selected={t === selected} onSelect={() => setSel(t.id)} />)}
            <button type="button" className="chip dash" style={{ position: "absolute", left: X[2], top: 50 + plugins.length * 90 + 2, width: colW, justifyContent: "center" }}
              onClick={() => setUi({ settingsTab: "customize" })}><Icon name="plus" size={14} /> Add a connector or plugin</button>
            {trial && (
              <div className="zone" style={{ left: X[0], top: Math.max(590, 50 + forged.length * 130 + 20), width: 3 * colW + 2 * GAP, borderStyle: "solid", background: "var(--panel)" }}>
                <div className="row"><span className="label">The forge &middot; {trial.name}</span>
                  <span className="muted" style={{ fontSize: 12.5, marginLeft: "auto" }}>A forged tool stays in the sandbox until its tests pass and you approve it.</span></div>
                <div style={{ marginTop: 22 }}>{tab === "Toolbox" && <ForgeSummary t={trial} />}</div>
              </div>
            )}
          </>
        )}
        {tab === "States" && (
          <div className="col" style={{ padding: 32, gap: 18 }}>
            <div className="row" style={{ gap: 10, flexWrap: "wrap" }}>
              {STATES.map(([st, label, why]) => (
                <span key={st} className="pill" title={why} style={{ fontSize: 12.5 }}>
                  <span className={`dot ${st === "executing" ? "run" : st === "exposed" ? "done" : ""}`} />{label} &middot; {rows.filter(r => r.state === st).length}
                </span>
              ))}
              <span className="muted" style={{ fontSize: 12.5 }}>{rows.filter(r => !r.authorized).length} ask before running</span>
            </div>
            <div style={{ display: "grid", gridTemplateColumns: `repeat(${STATES.length}, minmax(140px, 1fr))`, gap: 14 }}>
              {STATES.map(([st, label]) => (
                <div key={st} className="col" style={{ gap: 6 }}>
                  <span className="label">{label}</span>
                  {rows.filter(r => r.state === st).slice(0, 60).map(r => (
                    <button key={r.id} type="button" className="chip" onClick={() => setSel(r.id)} title={`${r.group} · ${r.authorized ? "runs without asking" : "asks first"}`}
                      style={{ justifyContent: "flex-start", opacity: r.authorized ? 1 : 0.7, borderColor: r.executing ? "var(--acc)" : undefined }}>
                      <span className="mono" style={{ fontSize: 12, overflow: "hidden", textOverflow: "ellipsis" }}>{r.name}</span>
                      {r.executing > 1 && <span className="cx">&times;{r.executing}</span>}
                    </button>
                  ))}
                </div>
              ))}
            </div>
          </div>
        )}
        {tab === "Capabilities" && <Capabilities />}
        {tab === "Forge" && (
          <div className="col" style={{ padding: 32, gap: 18, maxWidth: 960 }}>
            <div className="row"><span className="label">The forge{trial ? ` · ${trial.name}` : ""}</span>
              <span className="muted" style={{ fontSize: 12.5, marginLeft: "auto" }}>A forged tool stays in the sandbox until its tests pass and you approve it.</span></div>
            {trial?.note && <div className="nd">{trial.note}</div>}
            {lifecycle ?? <div className="muted">Nothing in the forge.</div>}
          </div>
        )}
        {tab === "Usage" && (
          <div className="col" style={{ padding: 32, gap: 10, maxWidth: 760 }}>
            {[...tools].sort((a, b) => b.uses - a.uses).map(t => (
              <div key={t.id} className="row" style={{ gap: 12 }}>
                <span className="mono" style={{ width: 160, fontSize: 12.5 }}>{t.name}</span>
                <div className="bar" style={{ flex: 1 }}><i style={{ width: `${Math.round((t.asPredicted ?? 0) * 100)}%` }} /></div>
                <span className="mono muted" style={{ width: 200, fontSize: 12 }}>{t.uses} uses &middot; {pct(t.asPredicted)}</span>
              </div>
            ))}
          </div>
        )}
      </div>
      {approving && (
        <Confirm title={`Approve ${approving.name}?`} confirmLabel="Approve" onCancel={() => setApproving(null)} onConfirm={() => void review(approving, "approve")}
          body={<>It joins the toolbox with these permissions: <b>{approving.perms}</b>. {approving.tests ? `${approving.tests[0]}/${approving.tests[1]} of its tests pass.` : ""} Alpha may then use it in any job.</>} />
      )}
    </CanvasFrame>
  );
}

/** The forge row on the Toolbox board: where the trial tool stands, without the review buttons. */
function ForgeSummary({ t }: { t: ToolNode }) {
  const at = LIFECYCLE.findIndex(([s]) => s === t.stage);
  return (
    <div className="row" style={{ gap: 12 }}>
      {LIFECYCLE.map(([s, label], i) => (
        <span key={s} className={i === at ? "chip sm on" : "chip sm"} style={i < at ? { color: "var(--ok)" } : undefined}>
          {i < at && <Icon name="check" size={11} />}{label}{s === "tested" && t.tests ? ` ${t.tests[0]}/${t.tests[1]}` : ""}
        </span>
      ))}
    </div>
  );
}

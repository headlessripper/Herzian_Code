import { useEffect, useState } from "react";
import type { CortexRef, MindState, SystemInfo } from "@/contract/types";
import { env } from "@/lib/env";
import { Icon } from "@/lib/icons";
import { fits } from "@/native/hw";
import { Confirm } from "@/overlays/Confirm";
import { useBackend } from "@/rpc/BackendProvider";
import { ago, Gauge, gb, since, usePoll } from "./live";
import { PanelFrame } from "./PanelFrame";
import { useSetting } from "./useSetting";

/** "NVIDIA GeForce RTX 4060 Laptop GPU" -> "RTX 4060"; "13th Gen Intel(R) Core(TM) i7-13650HX" -> "i7-13650HX". */
export function shortName(name: string): string {
  const m = /(RTX|GTX|RX|Arc)\s?[A-Z]?\d{3,4}\w*(\s(Ti|XT|Super))?|i[3579]-\w+|Ryzen \d+ \w+|Core Ultra \d \w+|Apple M\d\w*( (Pro|Max|Ultra))?/i.exec(name);
  return m ? m[0] : name.replace(/\((R|TM)\)/g, "").trim();
}

const HISTORY = 30;

/** Bubble.dc.html "Bridge": this computer, live (CPU, memory, GPU, disks, power, processes, tools), what runs Alpha's
 *  cortex here, and what Alpha may do on it. System settings are never Alpha's. */
export function BridgePanel({ side, top, onClose }: { side: "left" | "right"; top: number; onClose: () => void }) {
  const c = useBackend();
  const { data: hw, history, error } = usePoll(() => c.call("system.info", {}), env.BRIDGE_POLL_MS, HISTORY);
  const [models, setModels] = useState<CortexRef[]>([]);
  const [awake, setAwake] = useSetting<boolean>("bridge.keepAwake", true);
  const [battery, setBattery] = useSetting<boolean>("bridge.awakeOnBattery", false);
  const [shotsValue, setShotsValue] = useSetting<string | boolean>("bridge.screenshots", "ask");
  const shots = shotsValue !== "off" && shotsValue !== false;
  const setShots = (on: boolean) => setShotsValue(on ? "ask" : "off", true);
  const [askShots, setAskShots] = useState(false);
  const [tab, setTab] = useState<"live" | "machine" | "mind" | "rules">("live");
  const [mind, setMind] = useState<MindState | null>(null);
  const [sleeping, setSleeping] = useState(false);
  const loadMind = () => void c.call("alpha.mind", {}).then(setMind).catch(() => {});
  useEffect(() => {
    if (tab !== "mind") return;
    loadMind();
    return c.onEvent(e => { if (e.type === "alpha.mind") loadMind(); });
  }, [c, tab]);
  const sleepNow = async () => {
    setSleeping(true);
    try { await c.call("alpha.sleep", {}); loadMind(); } finally { setSleeping(false); }
  };

  useEffect(() => {
    void c.call("cortex.list", {}).then(l => setModels(l.filter(m => m.where === "local" && m.sizeGb != null))).catch(() => {});
  }, [c]);

  const gpu = hw?.gpus[0];
  const memPct = hw?.memory.totalMb ? (100 * (hw.memory.usedMb ?? 0)) / hw.memory.totalMb : null;
  const vramPct = gpu?.vramMb ? (100 * gpu.usedMb) / gpu.vramMb : null;
  const series = (f: (h: SystemInfo) => number | null) => history.map(f);
  const fitting = gpu ? models.filter(m => fits(gpu.vramMb, m.sizeGb!)) : [];
  const tooBig = gpu ? models.filter(m => !fits(gpu.vramMb, m.sizeGb!)) : [];

  return (
    <PanelFrame label="Bridge" icon="cpu" color="var(--mind)" side={side} top={top} onClose={onClose}
      meta={<><span className={hw ? "dot run" : "dot"} style={{ display: "inline-block" }} /> {hw ? `${hw.host} · up ${since(hw.uptimeS)}` : error ? "not reachable" : "looking"}</>}>
      <nav className="seg sm" aria-label="Bridge view">
        {(["live", "machine", "mind", "rules"] as const).map(t => (
          <button key={t} type="button" className={tab === t ? "on" : ""} aria-pressed={tab === t} onClick={() => setTab(t)}>
            {t === "live" ? "Live" : t === "machine" ? "This machine" : t === "mind" ? "Mind" : "What Alpha may do"}
          </button>
        ))}
      </nav>
      {error && !hw && <div className="tag r">{error}</div>}

      {tab === "live" && hw && (
        <>
          <div className="gauges">
            <Gauge label="CPU" value={hw.cpu.percent == null ? "?" : String(Math.round(hw.cpu.percent))} pct={hw.cpu.percent}
              history={series(h => h.cpu.percent)} color="var(--acc)" sub={`${hw.cpu.cores} threads`} />
            <Gauge label="Memory" value={gb(hw.memory.usedMb)} unit={` / ${gb(hw.memory.totalMb)} GB`} pct={memPct}
              history={series(h => (h.memory.totalMb ? (100 * (h.memory.usedMb ?? 0)) / h.memory.totalMb : null))} color="var(--mind)"
              sub={hw.alphaMb != null ? `Alpha uses ${hw.alphaMb} MB` : undefined} />
            {gpu && <Gauge label="GPU" value={gpu.util == null ? "?" : String(Math.round(gpu.util))} pct={gpu.util}
              history={series(h => h.gpus[0]?.util ?? null)} color="var(--ok, #4ade80)"
              sub={[gpu.tempC != null && `${gpu.tempC}°C`, gpu.watts != null && `${gpu.watts.toFixed(0)} W`].filter(Boolean).join(" · ")} />}
            {gpu && <Gauge label="VRAM" value={gb(gpu.usedMb)} unit={` / ${gb(gpu.vramMb)} GB`} pct={vramPct}
              history={series(h => (h.gpus[0]?.vramMb ? (100 * h.gpus[0].usedMb) / h.gpus[0].vramMb : null))} color="var(--acc-3, #f59e0b)" />}
          </div>
          <div className="label">Cortex on this machine</div>
          <div className="list">
            {hw.cortexes.map(x => (
              <div key={x.id} className="li" style={{ alignItems: "center" }}>
                <span className={x.up ? "dot run" : "dot"} />
                <div className="t"><div>{x.label}</div><div className="mono">{x.url}</div></div>
                <span className={x.up ? "tag l" : "tag g"}>{x.up ? "answering" : "off"}</span>
              </div>
            ))}
          </div>
          {gpu && gpu.apps.length > 0 && (
            <div className="muted" style={{ fontSize: 12 }}>On the GPU: {gpu.apps.map(a => `${a.name} ${gb(a.memMb)} GB`).join(" · ")}</div>
          )}
          <div className="label">Largest programs</div>
          <div className="proc-list">
            {hw.processes.map(p => (
              <div key={p.name} className="proc">
                <span className="mono">{p.name}{p.count > 1 ? ` ×${p.count}` : ""}</span>
                <div className="bar thin"><i style={{ width: `${Math.min(100, (100 * p.memMb) / Math.max(1, hw.memory.totalMb ?? 1))}%` }} /></div>
                <span className="mono dim">{gb(p.memMb)} GB</span>
              </div>
            ))}
          </div>
        </>
      )}

      {tab === "machine" && hw && (
        <>
          <div className="kv">
            <span>Computer</span><b>{hw.host}</b>
            <span>System</span><b>{hw.os}</b>
            <span>Processor</span><b>{shortName(hw.cpu.name)} · {hw.cpu.cores} threads</b>
            <span>Memory</span><b>{gb(hw.memory.totalMb)} GB{hw.memory.commitMb ? ` · ${gb(hw.memory.commitMb)} GB committed` : ""}</b>
            {hw.gpus.map(g => <span key={g.name} style={{ display: "contents" }}><span>Graphics</span><b>{shortName(g.name)} · {gb(g.vramMb)} GB · driver {g.driver}</b></span>)}
            <span>Network</span><b className="mono">{hw.lanIp}</b>
            {hw.power && <><span>Power</span><b>{hw.power.pluggedIn ? "plugged in" : "on battery"}{hw.power.percent != null ? ` · ${hw.power.percent}%` : ""}{hw.power.minutesLeft ? ` · ${since(hw.power.minutesLeft * 60)} left` : ""}{hw.power.saver ? " · saver on" : ""}</b></>}
          </div>
          <div className="label">Disks</div>
          {hw.disks.map(d => {
            const used = d.totalMb - d.freeMb;
            return (
              <div key={d.mount} className="disk">
                <span className="mono">{d.mount}</span>
                <div className="bar thin"><i style={{ width: `${(100 * used) / Math.max(1, d.totalMb)}%`, background: d.freeMb / d.totalMb < 0.1 ? "var(--err, #f87171)" : undefined }} /></div>
                <span className="mono dim">{gb(d.freeMb)} GB free</span>
              </div>
            );
          })}
          {gpu && models.length > 0 && (
            <div className="muted" style={{ fontSize: 12, lineHeight: 1.5 }}>
              {fitting.length > 0 && <>Fits this card: {fitting.map(m => m.label).join(", ")}. </>}
              {tooBig.length > 0 && <>Too big: {tooBig.map(m => m.label).join(", ")}.</>}
            </div>
          )}
          <div className="label">Tools Alpha can use here</div>
          <div className="row wrap" style={{ gap: 6 }}>
            {hw.toolchain.map(t => <span key={t.name} className="cx" title={t.path}>{t.name} {t.version}</span>)}
          </div>
          <div className="label">Alpha on this machine</div>
          <div className="kv">
            <span>Sessions</span><b>{hw.alpha.sessions} · {hw.alpha.running} running</b>
            <span>Memory</span><b>{hw.alpha.memories} memories · {hw.alpha.lessons} lessons</b>
            <span>Home</span><b className="mono" title={hw.alpha.home}>{gb(hw.alpha.homeMb)} GB</b>
            <span>Remote Control</span><b>{hw.alpha.remote ? "on" : "off"}</b>
          </div>
        </>
      )}

      {tab === "mind" && (
        mind === null ? <div className="muted" style={{ fontSize: 12.5 }}>Asking Alpha&hellip;</div>
        : !mind.ready ? <div className="muted" style={{ fontSize: 12.5 }}>{mind.loading ? "Alpha's mind is waking up." : `Alpha's mind did not load: ${mind.error}`}</div>
        : (
          <>
            <div className="mind-feel">
              <span className="mind-word">{mind.feeling ?? "calm"}</span>
              <div className="mind-axes">
                <div><span>pleasant</span><div className="bar thin axis"><i style={{ left: "50%", width: `${Math.abs(mind.valence ?? 0) * 50}%`,
                  transform: (mind.valence ?? 0) < 0 ? "translateX(-100%)" : undefined, background: (mind.valence ?? 0) < 0 ? "var(--bad)" : "var(--mind)" }} /></div></div>
                <div><span>activated</span><div className="bar thin"><i style={{ width: `${(mind.arousal ?? 0) * 100}%`, background: "var(--acc)" }} /></div></div>
              </div>
            </div>
            <div className="kv">
              <span>Memory</span><b>{mind.memories?.toLocaleString()} memories · {mind.concepts?.toLocaleString()} concepts · {mind.links?.toLocaleString()} links</b>
              {mind.bySource && Object.keys(mind.bySource).length > 0 && <><span>Where from</span><b>{Object.entries(mind.bySource).map(([k, v]) => `${v} ${k}`).join(" · ")}</b></>}
              <span>Surprise</span><b>{mind.avgSurprise != null && mind.cycles.length > 0 ? `${mind.avgSurprise.toFixed(2)} on average, last 20 jobs` : "no jobs yet"}</b>
              {mind.goal && <><span>Working toward</span><b title={mind.goal}>{mind.goal}</b></>}
            </div>
            <div className="label">Last jobs, as Alpha lived them</div>
            <div className="list">
              {mind.cycles.slice(0, 5).map(cy => (
                <div key={cy.at} className="li">
                  <span className={/failed|error/.test(cy.outcome) ? "dot err" : "dot run"} />
                  <div className="t"><div>{cy.objective}</div>
                    <div>{cy.outcome.replace(/_/g, " ")} · surprise {cy.surprise.toFixed(2)} · {cy.rpe >= 0 ? "better" : "worse"} than expected{cy.feeling ? ` · felt ${cy.feeling}` : ""}</div></div>
                  <span className="dim" style={{ fontSize: 11 }}>{ago(cy.at)}</span>
                </div>
              ))}
              {mind.cycles.length === 0 && <div className="muted" style={{ fontSize: 12.5 }}>No job has finished since Alpha woke.</div>}
            </div>
            <div className="label">Sleep</div>
            <div className="muted" style={{ fontSize: 12.5, lineHeight: 1.5 }}>
              {mind.sleepOn ? `Sleeps at ${mind.sleepAt}.` : "Sleep is off in Settings."}{" "}
              {mind.lastSleep ? `Last slept ${ago(mind.lastSleep.at)}: ${mind.lastSleep.pruned} faded links let go, ${mind.lastSleep.merged} duplicate concepts merged.` : "Has not slept yet."}
            </div>
            <button className="btn sm" type="button" disabled={sleeping} onClick={() => void sleepNow()}>{sleeping ? "Sleeping…" : "Sleep now"}</button>
          </>
        )
      )}

      {tab === "rules" && (
        <div className="list">
          <div className="li" style={{ alignItems: "center" }}>
            <div className="t"><div>Keep this PC awake</div><div>while a job runs</div></div>
            <button className={awake ? "switch on" : "switch"} type="button" role="switch" aria-checked={awake} aria-label="Keep awake" onClick={() => void setAwake(!awake)} />
          </div>
          <div className="li" style={{ alignItems: "center" }}>
            <div className="t"><div>Also on battery</div><div>{hw?.power ? (hw.power.pluggedIn ? "plugged in now" : `on battery now${hw.power.percent != null ? `, ${hw.power.percent}%` : ""}`) : "no battery"}</div></div>
            <button className={battery ? "switch on" : "switch"} type="button" role="switch" aria-checked={battery} aria-label="Keep awake on battery" onClick={() => void setBattery(!battery)} />
          </div>
          <div className="li" style={{ alignItems: "center" }}>
            <div className="t"><div>Screenshots</div><div>{shots ? "asks each time" : "off"}</div></div>
            <button className={shots ? "switch on" : "switch"} type="button" role="switch" aria-checked={shots} aria-label="Screenshots"
              onClick={() => (shots ? void setShots(false) : setAskShots(true))} />
          </div>
          <div className="li" style={{ alignItems: "center" }}>
            <div className="t"><div>Change system settings</div><div>never; Alpha tells you how</div></div>
            <span className="dim" title="Alpha never changes system settings"><Icon name="lock" size={15} /></span>
          </div>
        </div>
      )}
      {askShots && (
        <Confirm title="Let Alpha ask for screenshots?" confirmLabel="Allow asking" onCancel={() => setAskShots(false)}
          onConfirm={() => { setAskShots(false); void setShots(true); }}
          body={<>Alpha may ask to see your screen. Each time, you pick what it sees, and nothing is taken without your yes.</>} />
      )}
    </PanelFrame>
  );
}

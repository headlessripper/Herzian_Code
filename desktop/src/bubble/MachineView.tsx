import { useEffect, useState } from "react";
import type { CortexRef, SystemInfo } from "@/contract/types";
import { env } from "@/lib/env";
import { fits } from "@/native/hw";
import { useBackend } from "@/rpc/BackendProvider";
import { Gauge, gb, since, usePoll } from "./live";

/** "NVIDIA GeForce RTX 4060 Laptop GPU" -> "RTX 4060"; "13th Gen Intel(R) Core(TM) i7-13650HX" -> "i7-13650HX". */
export function shortName(name: string): string {
  const m = /(RTX|GTX|RX|Arc)\s?[A-Z]?\d{3,4}\w*(\s(Ti|XT|Super))?|i[3579]-\w+|Ryzen \d+ \w+|Core Ultra \d \w+|Apple M\d\w*( (Pro|Max|Ultra))?/i.exec(name);
  return m ? m[0] : name.replace(/\((R|TM)\)/g, "").trim();
}

const HISTORY = 30;

/** This computer, live and in full: load, memory, GPU, what fills them, disks, power, and the tools on it. */
export function MachineView() {
  const c = useBackend();
  const { data: hw, history, error } = usePoll(() => c.call("system.info", {}), env.BRIDGE_POLL_MS, HISTORY);
  const [models, setModels] = useState<CortexRef[]>([]);
  useEffect(() => {
    void c.call("cortex.list", {}).then(l => setModels(l.filter(m => m.where === "local" && m.sizeGb != null))).catch(() => {});
  }, [c]);
  if (!hw) return error ? <div className="tag r">{error}</div> : <div className="muted" style={{ fontSize: 12.5 }}>Looking&hellip;</div>;

  const gpu = hw.gpus[0];
  const memPct = hw.memory.totalMb ? (100 * (hw.memory.usedMb ?? 0)) / hw.memory.totalMb : null;
  const vramPct = gpu?.vramMb ? (100 * gpu.usedMb) / gpu.vramMb : null;
  const series = (f: (h: SystemInfo) => number | null) => history.map(f);
  const fitting = gpu ? models.filter(m => fits(gpu.vramMb, m.sizeGb!)) : [];
  const tooBig = gpu ? models.filter(m => !fits(gpu.vramMb, m.sizeGb!)) : [];

  return (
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
      <div className="kv">
        <span>Computer</span><b>{hw.host}</b>
        <span>System</span><b>{hw.os}{hw.uptimeS ? ` · up ${since(hw.uptimeS)}` : ""}</b>
        <span>Processor</span><b>{shortName(hw.cpu.name)} · {hw.cpu.cores} threads</b>
        <span>Memory</span><b>{gb(hw.memory.totalMb)} GB{hw.memory.commitMb ? ` · ${gb(hw.memory.commitMb)} GB committed` : ""}</b>
        {hw.gpus.map(g => <span key={g.name} style={{ display: "contents" }}><span>Graphics</span><b>{shortName(g.name)} · {gb(g.vramMb)} GB · driver {g.driver}</b></span>)}
        <span>Network</span><b className="mono">{hw.lanIp}</b>
        {hw.power && <><span>Power</span><b>{hw.power.pluggedIn ? "plugged in" : "on battery"}{hw.power.percent != null ? ` · ${hw.power.percent}%` : ""}{hw.power.minutesLeft ? ` · ${since(hw.power.minutesLeft * 60)} left` : ""}{hw.power.saver ? " · saver on" : ""}</b></>}
      </div>
      {gpu && gpu.apps.length > 0 && (
        <div className="muted" style={{ fontSize: 12 }}>On the GPU: {gpu.apps.map(a => `${a.name} ${gb(a.memMb)} GB`).join(" · ")}</div>
      )}
      {gpu && models.length > 0 && (
        <div className="muted" style={{ fontSize: 12, lineHeight: 1.5 }}>
          {fitting.length > 0 && <>Fits this card: {fitting.map(m => m.label).join(", ")}. </>}
          {tooBig.length > 0 && <>Too big: {tooBig.map(m => m.label).join(", ")}.</>}
        </div>
      )}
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
      <div className="label">Tools Alpha can use here</div>
      <div className="row wrap" style={{ gap: 6 }}>
        {hw.toolchain.map(t => <span key={t.name} className="cx" title={t.path}>{t.name} {t.version}</span>)}
      </div>
    </>
  );
}

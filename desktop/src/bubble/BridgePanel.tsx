import { useEffect, useState } from "react";
import type { CortexRef } from "@/contract/types";
import { Icon } from "@/lib/icons";
import { bridgeHardware, fits, type Hardware } from "@/native/hw";
import { DesktopOnly } from "@/native/tauri";
import { Confirm } from "@/overlays/Confirm";
import { useBackend } from "@/rpc/BackendProvider";
import { PanelFrame } from "./PanelFrame";
import { useSetting } from "./useSetting";

/** "NVIDIA GeForce RTX 4060 Laptop GPU" -> "RTX 4060"; "13th Gen Intel(R) Core(TM) i7-13650HX" -> "i7-13650HX". */
export function shortName(name: string): string {
  const m = /(RTX|GTX|RX|Arc)\s?[A-Z]?\d{3,4}\w*(\s(Ti|XT|Super))?|i[3579]-\w+|Ryzen \d+ \w+|Core Ultra \d \w+|Apple M\d\w*( (Pro|Max|Ultra))?/i.exec(name);
  return m ? m[0] : name.replace(/\((R|TM)\)/g, "").trim();
}
const gb = (mb: number) => Math.round(mb / 1024);

/** Bubble.dc.html "Bridge": this computer's hardware and what Alpha may do on it. System settings are never Alpha's. */
export function BridgePanel({ side, top, onClose }: { side: "left" | "right"; top: number; onClose: () => void }) {
  const c = useBackend();
  const [hw, setHw] = useState<Hardware | null>(null);
  const [desktopOnly, setDesktopOnly] = useState(false);
  const [models, setModels] = useState<CortexRef[]>([]);
  const [awake, setAwake] = useSetting<boolean>("bridge.keepAwake", true);
  const [shotsValue, setShotsValue] = useSetting<string | boolean>("bridge.screenshots", "ask");
  const shots = shotsValue !== "off" && shotsValue !== false;
  const setShots = (on: boolean) => setShotsValue(on ? "ask" : "off", true);
  const [askShots, setAskShots] = useState(false);

  useEffect(() => {
    bridgeHardware().then(setHw).catch(e => { if (e instanceof DesktopOnly) setDesktopOnly(true); });
    void c.call("cortex.list", {}).then(l => setModels(l.filter(m => m.where === "local" && m.sizeGb != null))).catch(() => {});
  }, [c]);

  const gpu = hw?.gpus.find(g => g.vramMb > 0) ?? hw?.gpus[0];
  const sys = hw?.disks[0];
  const fitting = gpu ? models.filter(m => fits(gpu.vramMb, m.sizeGb!)) : [];
  const tooBig = gpu ? models.filter(m => !fits(gpu.vramMb, m.sizeGb!)) : [];

  return (
    <PanelFrame label="Bridge" icon="cpu" color="var(--mind)" side={side} top={top} onClose={onClose}
      meta={<><span className={hw ? "dot run" : "dot"} style={{ display: "inline-block" }} /> {hw ? "on" : desktopOnly ? "desktop app only" : "looking"}</>}>
      {hw && (
        <div className="row wrap" style={{ gap: 6 }}>
          {hw.gpus.map(g => <span key={g.name} className="cx">{shortName(g.name)}{g.vramMb ? ` · ${gb(g.vramMb)} GB` : ""}</span>)}
          <span className="cx">{shortName(hw.cpu.name)}</span>
          <span className="cx">{gb(hw.ramMb)} GB RAM</span>
          {sys && <span className="cx">{gb(sys.freeMb)} GB free</span>}
        </div>
      )}
      {gpu && gpu.usedMb != null && (
        <div className="col" style={{ gap: 6 }}>
          <div className="row muted" style={{ fontSize: 12 }}>GPU memory
            <span className="mono" style={{ marginLeft: "auto" }}>{(gpu.usedMb / 1024).toFixed(1)} / {gb(gpu.vramMb)} GB{gpu.topProcess ? ` · ${gpu.topProcess}` : ""}</span></div>
          <div className="bar"><i style={{ width: `${Math.min(100, (gpu.usedMb / gpu.vramMb) * 100)}%` }} /></div>
        </div>
      )}
      {gpu && models.length > 0 && (
        <div className="muted" style={{ fontSize: 12, lineHeight: 1.5 }}>
          {fitting.length > 0 && <>Fits here: {fitting.map(m => m.label).join(", ")}. </>}
          {tooBig.length > 0 && <>Too big for this card: {tooBig.map(m => m.label).join(", ")}.</>}
        </div>
      )}
      <div className="list">
        <div className="li" style={{ alignItems: "center" }}>
          <div className="t"><div>Keep this PC awake</div><div>while a job runs</div></div>
          <button className={awake ? "switch on" : "switch"} type="button" role="switch" aria-checked={awake} aria-label="Keep awake" onClick={() => void setAwake(!awake)} />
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
      {askShots && (
        <Confirm title="Let Alpha ask for screenshots?" confirmLabel="Allow asking" onCancel={() => setAskShots(false)}
          onConfirm={() => { setAskShots(false); void setShots(true); }}
          body={<>Alpha may ask to see your screen. Each time, you pick what it sees, and nothing is taken without your yes.</>} />
      )}
    </PanelFrame>
  );
}

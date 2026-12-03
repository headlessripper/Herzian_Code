import { useEffect, useState } from "react";
import type { Connector, CortexRef, DevStatus, MindState, RunStatus, SystemInfo } from "@/contract/types";
import { env } from "@/lib/env";
import { Icon } from "@/lib/icons";
import { Confirm } from "@/overlays/Confirm";
import { useBackend } from "@/rpc/BackendProvider";
import { useUi } from "@/store/ui";
import { ago, gb, usePoll } from "./live";
import { PanelFrame } from "./PanelFrame";
import { useSetting } from "./useSetting";

export { shortName } from "./MachineView";

/** One line of the bridge: a dot, what it is, its state, and the one thing to do about it. */
function Link({ up, title, sub, act }: { up: boolean | null; title: string; sub?: React.ReactNode; act?: React.ReactNode }) {
  return (
    <div className="li" style={{ alignItems: "center" }} data-link={title}>
      <span className={up == null ? "dot wait" : up ? "dot run" : "dot"} />
      <div className="t"><div>{title}</div>{sub && <div className="ellipsis">{sub}</div>}</div>
      {act}
    </div>
  );
}

/** Bubble "Bridge": what joins Alpha to this PC, live. The mind it thinks with (cortex and model server), how you and
 *  other apps reach it (this window, web chat, remote, MCP servers), Alpha's own feeling and memory, and what it may
 *  do here. The machine itself (gauges, disks, programs) is in This PC. */
export function BridgePanel({ side, top, onClose }: { side: "left" | "right"; top: number; onClose: () => void }) {
  const c = useBackend();
  const go = useUi(s => s.go);
  const setUi = useUi(s => s.set);
  const route = useUi(s => s.route);
  const sid = route.view === "session" ? route.id : "sessionId" in route ? route.sessionId : "";
  const { data: hw } = usePoll(() => c.call("system.info", {}), env.BRIDGE_POLL_MS, 2);
  const [tab, setTab] = useState<"links" | "mind" | "rules">("links");
  const [cortexes, setCortexes] = useState<CortexRef[]>([]);
  const [current, setCurrent] = useState<string>("");
  const [run, setRun] = useState<RunStatus | null>(null);
  const [dev, setDev] = useState<DevStatus | null>(null);
  const [mcp, setMcp] = useState<Connector[]>([]);
  const [mind, setMind] = useState<MindState | null>(null);
  const [sleeping, setSleeping] = useState(false);
  const [awake, setAwake] = useSetting<boolean>("bridge.keepAwake", true);
  const [battery, setBattery] = useSetting<boolean>("bridge.awakeOnBattery", false);
  const [shotsValue, setShotsValue] = useSetting<string | boolean>("bridge.screenshots", "ask");
  const [web, setWeb] = useSetting<boolean>("capabilities.webLearning", true);
  const shots = shotsValue !== "off" && shotsValue !== false;
  const [askShots, setAskShots] = useState(false);

  useEffect(() => {
    const load = () => {
      void c.call("cortex.list", {}).then(setCortexes).catch(() => {});
      void c.call("settings.get", {}).then(s => setCurrent(String(s["code.defaultCortex"] || s.defaultCortex || "llama-server"))).catch(() => {});
      void c.call("models.status", {}).then(setRun).catch(() => {});
      void c.call("dev.status", {}).then(setDev).catch(() => {});
      void c.call("connectors.list", {}).then(l => setMcp(l.filter(x => x.kind === "mcp"))).catch(() => {});
    };
    load();
    const t = setInterval(load, Math.max(3000, env.BRIDGE_POLL_MS));
    return () => clearInterval(t);
  }, [c]);
  useEffect(() => {
    if (tab !== "mind") return;
    const load = () => void c.call("alpha.mind", {}).then(setMind).catch(() => {});
    load();
    return c.onEvent(e => { if (e.type === "alpha.mind") load(); });
  }, [c, tab]);
  const sleepNow = async () => {
    setSleeping(true);
    try { await c.call("alpha.sleep", {}); setMind(await c.call("alpha.mind", {})); } finally { setSleeping(false); }
  };

  const cortex = cortexes.find(x => x.id === current);
  const gpu = (hw as SystemInfo | null)?.gpus[0];
  const external = run?.state !== "running" && cortex?.where === "local" && cortex.available !== false;   // a server started outside the app
  const mcpOn = mcp.filter(x => x.enabled);
  const mcpBad = mcpOn.filter(x => x.note && /fail|error|not/i.test(x.note));
  const openModels = () => { onClose(); go({ view: "models", sessionId: sid }); };

  return (
    <PanelFrame label="Bridge" icon="cpu" color="var(--mind)" side={side} top={top} onClose={onClose}
      meta={<><span className={cortex?.available !== false && cortex ? "dot run" : "dot"} style={{ display: "inline-block" }} /> {cortex ? `thinking with ${cortex.label}` : "no cortex chosen"}</>}>
      <nav className="seg sm" aria-label="Bridge view">
        {(["links", "mind", "rules"] as const).map(t => (
          <button key={t} type="button" className={tab === t ? "on" : ""} aria-pressed={tab === t} onClick={() => setTab(t)}>
            {t === "links" ? "Links" : t === "mind" ? "Mind" : "What Alpha may do"}
          </button>
        ))}
      </nav>

      {tab === "links" && (
        <>
          <div className="label">Alpha thinks with</div>
          <div className="list">
            <Link up={cortex ? cortex.available !== false : false} title={cortex?.label ?? "No cortex chosen"}
              sub={cortex ? [cortex.where === "local" ? "on this PC" : cortex.where === "frontier" ? "frontier API" : "hosted API", cortex.model, cortex.note].filter(Boolean).join(" · ") : "pick the model Alpha thinks with"}
              act={<button type="button" className="btn sm" onClick={() => setUi({ overlay: "cortex" })}>Switch</button>} />
            <Link up={run?.state === "running" || external ? true : run?.state === "loading" ? null : false}
              title={run?.state === "running" ? `Model server: ${run.name ?? run.model ?? "running"}` : run?.state === "loading" ? "Model server loading"
                : external ? "Model server: already running" : "Model server off"}
              sub={run?.state === "running" ? [run.url, run.settings?.context ? `${Math.round(run.settings.context / 1024)}K context` : "", gpu ? `VRAM ${gb(gpu.usedMb)} / ${gb(gpu.vramMb)} GB` : ""].filter(Boolean).join(" · ")
                : external ? `answering at ${cortex?.url || cortex?.detail}` : run?.error ? run.error : "start a model in Models to run Alpha on this PC"}
              act={<button type="button" className="btn sm" onClick={openModels}>Models</button>} />
          </div>

          <div className="label">How Alpha is reached</div>
          <div className="list">
            <Link up title="This window" sub={hw ? `${hw.host} · ${hw.lanIp}` : "connected"} />
            <Link up={dev ? dev.running : false} title={dev?.running ? "Web chat and API on" : "Web chat and API off"}
              sub={dev?.running ? [dev.local, ...(dev.lan ?? []).slice(0, 1), dev.tunnel].filter(Boolean).join(" · ") : dev?.error || "lets a phone or other app talk to Alpha"}
              act={<button type="button" className="btn sm ghost" onClick={openModels}>Set up</button>} />
            <Link up={hw ? hw.alpha.remote : false} title={hw?.alpha.remote ? "Remote Control on" : "Remote Control off"}
              sub={hw?.alpha.remote ? "your other devices can drive this PC's sessions" : "turn it on in Settings > Remote"} />
            <Link up={mcpOn.length ? mcpBad.length === 0 : null} title={`MCP servers: ${mcpOn.length} on${mcpBad.length ? `, ${mcpBad.length} failing` : ""}`}
              sub={mcpOn.length ? mcpOn.map(x => x.name).join(", ") : "add tools from other apps in Settings > Customize"}
              act={<button type="button" className="btn sm ghost" onClick={() => { onClose(); go({ view: "tools", sessionId: sid }); }}>Tools</button>} />
          </div>
          {hw && (
            <div className="muted" style={{ fontSize: 12 }}>
              Alpha: {hw.alpha.sessions} sessions, {hw.alpha.running} running · {hw.alpha.memories.toLocaleString()} memories · {hw.alpha.lessons} lessons · {gb(hw.alpha.homeMb)} GB on disk
            </div>
          )}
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
            <div className="t"><div>Keep this PC awake</div><div>while a job or background task runs</div></div>
            <button className={awake ? "switch on" : "switch"} type="button" role="switch" aria-checked={awake} aria-label="Keep awake" onClick={() => void setAwake(!awake)} />
          </div>
          <div className="li" style={{ alignItems: "center" }}>
            <div className="t"><div>Also on battery</div><div>{hw?.power ? (hw.power.pluggedIn ? "plugged in now" : `on battery now${hw.power.percent != null ? `, ${hw.power.percent}%` : ""}`) : "no battery"}</div></div>
            <button className={battery ? "switch on" : "switch"} type="button" role="switch" aria-checked={battery} aria-label="Keep awake on battery" onClick={() => void setBattery(!battery)} />
          </div>
          <div className="li" style={{ alignItems: "center" }}>
            <div className="t"><div>Ask for screenshots</div><div>{shots ? "Alpha may ask; you pick what it sees" : "off"}</div></div>
            <button className={shots ? "switch on" : "switch"} type="button" role="switch" aria-checked={shots} aria-label="Screenshots"
              onClick={() => (shots ? void setShotsValue("off", true) : setAskShots(true))} />
          </div>
          <div className="li" style={{ alignItems: "center" }}>
            <div className="t"><div>Camera</div><div>only when you take the photo; it is off otherwise</div></div>
            <span className="dim" title="The camera opens only when you press Take a photo or answer Alpha's ask"><Icon name="webcam" size={15} /></span>
          </div>
          <div className="li" style={{ alignItems: "center" }}>
            <div className="t"><div>Look things up by itself</div><div>{web ? "searches the web in its own browser in quiet moments" : "off; it only browses when a job needs it"}</div></div>
            <button className={web ? "switch on" : "switch"} type="button" role="switch" aria-checked={web} aria-label="Look things up" onClick={() => void setWeb(!web, true)} />
          </div>
          <div className="li" style={{ alignItems: "center" }}>
            <div className="t"><div>Folders it can reach</div><div>read, edit or run, per folder</div></div>
            <button type="button" className="btn sm ghost" onClick={() => setUi({ panel: "pc" })}>This PC</button>
          </div>
          <div className="li" style={{ alignItems: "center" }}>
            <div className="t"><div>Change system settings</div><div>never; Alpha tells you how</div></div>
            <span className="dim" title="Alpha never changes system settings"><Icon name="lock" size={15} /></span>
          </div>
        </div>
      )}
      {askShots && (
        <Confirm title="Let Alpha ask for screenshots?" confirmLabel="Allow asking" onCancel={() => setAskShots(false)}
          onConfirm={() => { setAskShots(false); void setShotsValue("ask", true); }}
          body={<>Alpha may ask to see your screen. Each time, you pick what it sees, and nothing is taken without your yes.</>} />
      )}
    </PanelFrame>
  );
}

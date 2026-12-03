import { useEffect, useState } from "react";
import { Icon } from "@/lib/icons";
import { useBackend } from "@/rpc/BackendProvider";
import { useSessions } from "@/store/sessions";
import { useSettings } from "@/store/settings";
import { useUi } from "@/store/ui";
import { closeVoice, openVoice, prepareVoice, sendNow, setMuted, speak, stopSpeaking, useVoice, voiceBands, voiceReady, type VoicePhase } from "@/store/voice";
import { VoiceOrb, type OrbState } from "./VoiceOrb";
import { VoicePicker } from "./VoicePicker";

const LABEL: Record<VoicePhase, string> = {
  off: "Voice", setup: "Setting up voice", listening: "Listening", hearing: "Listening", transcribing: "Getting that down",
  thinking: "Thinking", speaking: "Speaking",
};
const ORB: Record<VoicePhase, OrbState> = {
  off: "idle", setup: "idle", listening: "listening", hearing: "listening", transcribing: "working", thinking: "working", speaking: "speaking",
};

/** The orb fits the card on short windows. */
const orbSize = () => Math.round(Math.max(150, Math.min(260, window.innerHeight * 0.3)));
const tail = (s: string, n: number) => (s.length > n ? "…" + s.slice(s.length - n).replace(/^\S*\s/, "") : s);
const plain = (s: string) => s.replace(/```[\s\S]*?(```|$)/g, " ").replace(/[*_`#>|]/g, "").replace(/\s+/g, " ").trim();

/** Voice mode, in Aretlyx's recording look: where it is, the orb following the sound, live words under it, and
 *  three round controls. Talk; Alpha answers when you pause; talk over it to interrupt. */
export function VoiceOverlay({ sessionId }: { sessionId: string }) {
  const c = useBackend();
  const v = useVoice();
  const title = useSessions(s => s.open[sessionId]?.summary.title ?? "");
  const live = useSessions(s => s.live[sessionId]);
  const current = useSettings(s => String(s.values["voice.default"] ?? v.status?.default ?? "af_heart"));
  const [meter, setMeter] = useState(0);
  const [orb, setOrb] = useState(() => orbSize());
  useEffect(() => {
    const fit = () => setOrb(orbSize());
    window.addEventListener("resize", fit);
    return () => window.removeEventListener("resize", fit);
  }, []);
  const close = () => { closeVoice(); useUi.getState().set({ overlay: null }); };

  useEffect(() => {
    void openVoice(c, sessionId);
    useUi.setState(s => ({ modals: s.modals + 1 }));
    return () => { closeVoice(); useUi.setState(s => ({ modals: Math.max(0, s.modals - 1) })); };
  }, [c, sessionId]);

  // Back from Windows Settings with the microphone allowed: try again.
  useEffect(() => {
    const retry = () => { if (/Microphone access was refused|No microphone/.test(useVoice.getState().error)) void openVoice(c, sessionId); };
    window.addEventListener("focus", retry);
    return () => window.removeEventListener("focus", retry);
  }, [c, sessionId]);

  useEffect(() => {
    const t = window.setInterval(() => setMeter(voiceBands().rms), 100);
    return () => window.clearInterval(t);
  }, []);

  const primary = () => {
    const p = useVoice.getState().phase;
    if (p === "speaking") stopSpeaking(c);
    else if (p === "hearing") sendNow();
    else setMuted(!useVoice.getState().muted);
  };

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.target as HTMLElement)?.closest?.("select, input, .vp")) return;
      if (e.key === "Escape") { e.preventDefault(); close(); }
      else if (e.key === " ") { e.preventDefault(); primary(); }
      else if (e.key === "Enter") { e.preventDefault(); sendNow(); }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  });

  const ready = voiceReady(v.status);
  const p = v.progress;
  const pct = p && p.total ? Math.floor((p.done / p.total) * 100) : 0;
  const saying = plain(v.phase === "thinking" && live?.text ? live.text : v.saying);
  const paused = v.muted && v.phase !== "speaking";
  const phase: VoicePhase = paused ? "off" : v.phase;
  const pick = (id: string) => {
    void useSettings.getState().set(c, "voice.default", id).then(() => {
      const name = v.status?.voices.find(x => x.id === id)?.name ?? "";
      void speak(c, `Hi, I'm ${name}. This is how I sound.`);
    }).catch(() => {});
  };

  return (
    <div className={`vo vo-${phase}`} onMouseDown={e => { if (e.target === e.currentTarget) close(); }}>
     <div className="vo-card" role="dialog" aria-modal="true" aria-label="Voice mode">
      <div className="vo-corner">
        {ready && v.status && v.status.voices.length > 0 && (
          <VoicePicker voices={v.status.voices} value={current} onPick={pick}
            onHear={id => void speak(c, `Hi, I'm ${v.status?.voices.find(x => x.id === id)?.name ?? ""}.`, { voice: id })} />
        )}
        <button type="button" className="vo-x" aria-label="Leave voice mode" title="Leave voice mode (Esc)" onClick={close}><Icon name="x" size={16} /></button>
      </div>

      <span className="vo-status" aria-live="polite">
        <span className="vo-dot" />
        {paused ? "Paused" : LABEL[v.phase]}{title ? ` · ${title}` : ""}
      </span>

      <VoiceOrb state={paused ? "idle" : ORB[v.phase]} levels={voiceBands} size={orb} />

      {!ready && v.status?.available ? (
        <div className="vo-setup">
          <b>Voice needs a one-time download</b>
          <span>OpenVox's voice and speech recognition ({v.status.downloadMb} MB) run on this computer. Nothing you say leaves it.</span>
          {p ? (
            <>
              <span className="vo-meter wide"><i style={{ width: `${pct}%` }} /></span>
              <span className="vo-small">{p.role} · {pct}% · {Math.round(p.done / 1e6)} of {Math.round(p.total / 1e6)} MB</span>
            </>
          ) : <button type="button" className="vo-cta" onClick={() => void prepareVoice(c)}><Icon name="download" size={14} /> Download</button>}
        </div>
      ) : (
        <div className="vo-captions">
          {v.heard && <p className="vo-heard">{v.heard}</p>}
          {saying ? <p className="vo-saying">{tail(saying, 260)}</p>
            : v.phase === "listening" && !paused && !v.heard && <p className="vo-heard">Say something. Alpha answers when you pause.</p>}
          {v.phase === "thinking" && live?.thinking && <p className="vo-small">Thinking it through · {live.thinking.trim().split(/\s+/).length} words</p>}
        </div>
      )}
      {v.error && <p role="alert" className="vo-err">{v.error}</p>}
      {/Microphone access was refused|No microphone/.test(v.error) && (
        <button type="button" className="vo-cta ghost" onClick={() => void c.call("permissions.open", { id: "microphone" }).catch(() => {})}>
          <Icon name="settings" size={14} /> Open Windows Settings
        </button>
      )}

      <span aria-hidden className="vo-meter"><i style={{ width: `${paused ? 0 : Math.min(100, meter * 140)}%` }} /></span>

      <div className="vo-controls">
        <button type="button" className="vo-btn" onClick={() => setMuted(!v.muted)} disabled={!ready}
          aria-label={v.muted ? "Unmute microphone" : "Mute microphone"} aria-pressed={v.muted}>
          <Icon name={v.muted ? "micOff" : "mic"} size={20} />
        </button>
        <button type="button" className="vo-main" onClick={primary} disabled={!ready}
          aria-label={v.phase === "speaking" ? "Stop speaking" : v.phase === "hearing" ? "Send now" : paused ? "Resume listening" : "Pause listening"}>
          {v.phase === "speaking" ? <span className="vo-sq" /> : v.phase === "hearing" ? <Icon name="up" size={28} />
            : paused ? <Icon name="play" size={26} /> : <Icon name="pause" size={26} />}
        </button>
        <button type="button" className="vo-btn" onClick={close} aria-label="End voice mode"><Icon name="x" size={20} /></button>
      </div>
      <span className="vo-hint">Space to {v.phase === "speaking" ? "interrupt" : "pause"} · Enter to send now · Esc to leave</span>
     </div>
    </div>
  );
}

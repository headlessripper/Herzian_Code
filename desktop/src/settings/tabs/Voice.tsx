import { useEffect } from "react";
import type { VoiceInfo } from "@/contract/types";
import { Icon } from "@/lib/icons";
import { useBackend } from "@/rpc/BackendProvider";
import { loadVoice, prepareVoice, speak, useVoice, voiceReady } from "@/store/voice";
import { Rows, Sec } from "../Rows";
import { WinPermissions } from "../WinPermissions";

/** Settings > Voice: OpenVox's voices (pick one, hear it), speed, reading replies aloud, and the one-time download. */
export function VoiceTab() {
  const c = useBackend();
  const v = useVoice();
  useEffect(() => { void loadVoice(c); }, [c]);
  const s = v.status;
  const p = v.progress;
  const pct = p && p.total ? Math.floor((p.done / p.total) * 100) : 0;
  const groups = (s?.voices ?? []).reduce<Record<string, VoiceInfo[]>>((g, x) => {
    const k = `${x.accent} ${x.gender}`.trim() || "Other";
    (g[k] ??= []).push(x);
    return g;
  }, {});
  const hear = (id: string) => {
    const name = s?.voices.find(x => x.id === id)?.name ?? "";
    void speak(c, `Hi, I'm ${name}. This is how I sound when I read Alpha's replies.`);
  };

  return (
    <>
      <Sec title="Engine">
        <div className="card voice-engine">
          <span className="voice-engine-ic"><Icon name="wave" size={18} /></span>
          <div className="col" style={{ gap: 3, minWidth: 0 }}>
            <b>OpenVox</b>
            <span className="muted" style={{ fontSize: 12.5 }}>
              {!s ? "Checking…"
                : !s.available ? `Not available in this build: ${s.why}`
                : voiceReady(s) ? `Ready: ${s.voices.length} voices for speaking, speech recognition for listening. On this computer only.`
                : p ? `Downloading ${p.role}: ${pct}% (${Math.round(p.done / 1e6)} of ${Math.round(p.total / 1e6)} MB)`
                : `Needs a one-time download of ${s.downloadMb} MB.`}
            </span>
            {p && <div className="vo-bar" role="progressbar" aria-label="Voice download" aria-valuemin={0} aria-valuemax={100} aria-valuenow={pct}><i style={{ width: `${pct}%` }} /></div>}
            {v.error && <span className="tag r" role="alert">{v.error}</span>}
          </div>
          {s?.available && !voiceReady(s) && !p && (
            <button type="button" className="btn pri" style={{ marginLeft: "auto" }} onClick={() => void prepareVoice(c)}><Icon name="download" size={14} /> Download</button>
          )}
        </div>
      </Sec>
      <Sec title="Voice">
        <Rows tab="voice" section="Voice" custom={{
          "voice.default": ({ def, value, change }) => (
            <div className="row" style={{ gap: 6 }}>
              <select className="field" aria-label={def.label} value={String(value ?? s?.default ?? "af_heart")} disabled={!s?.voices.length}
                onChange={e => { change(e.target.value); if (s?.speak) setTimeout(() => hear(e.target.value), 150); }}>
                {Object.entries(groups).map(([g, list]) => (
                  <optgroup key={g} label={g.replace(/^./, x => x.toUpperCase())}>
                    {list.map(x => <option key={x.id} value={x.id}>{x.name}</option>)}
                  </optgroup>
                ))}
              </select>
              <button type="button" className="ib" aria-label="Hear this voice" title="Hear this voice" disabled={!s?.speak}
                onClick={() => hear(String(value ?? s?.default ?? "af_heart"))}><Icon name="play" size={14} /></button>
            </div>
          ),
        }} />
      </Sec>
      <Sec title="Listening"><Rows tab="voice" section="Listening" /></Sec>
      <WinPermissions only={["microphone"]} title="Microphone access" />
    </>
  );
}

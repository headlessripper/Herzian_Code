import { useEffect, useRef, useState } from "react";
import { Icon } from "@/lib/icons";
import { useBackend } from "@/rpc/BackendProvider";
import { useSettings } from "@/store/settings";
import { useUi } from "@/store/ui";
import { dictationLevel, loadVoice, primeAudio, prepareVoice, speak, speaking, startDictation, stopDictation, stopSpeaking, useVoice, voiceFail, voiceReady } from "@/store/voice";

/** Dictate into the composer: click to talk, click again (or Enter-free pause) to put the words in the box. */
export function MicButton({ onText }: { onText: (text: string) => void }) {
  const c = useBackend();
  const on = useVoice(s => s.dictating);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const ring = useRef<HTMLSpanElement>(null);
  useEffect(() => {
    if (!on) return;
    let raf = 0;
    const f = () => { if (ring.current) ring.current.style.transform = `scale(${1 + Math.min(1, dictationLevel()) * 0.6})`; raf = requestAnimationFrame(f); };
    raf = requestAnimationFrame(f);
    return () => cancelAnimationFrame(raf);
  }, [on]);
  const click = async () => {
    setErr("");
    if (busy) return;
    try {
      if (!on) { primeAudio(); await startDictation(c); return; }
      setBusy(true);
      const t = await stopDictation(c);
      if (t) onText(t);
    } catch (e) { setErr(e instanceof Error ? e.message : String(e)); }
    finally { setBusy(false); }
  };
  return (
    <span className="mic-wrap">
      <button type="button" className={on ? "ib mic on" : "ib mic"} aria-pressed={on} disabled={busy}
        aria-label={on ? "Stop dictating" : "Dictate"} title={err || (on ? "Stop and put what you said in the box" : "Dictate: speak, and your words go in the box")}
        onClick={() => void click()}>
        {on && <span className="mic-ring" ref={ring} aria-hidden />}
        <Icon name={busy ? "dots" : "mic"} />
      </button>
      {err && <span className="mic-err" role="alert">{err}</span>}
    </span>
  );
}

/** Open voice mode: talk with Alpha and hear it answer. */
export function VoiceModeButton() {
  const c = useBackend();
  useEffect(() => { void loadVoice(c); }, [c]);
  const status = useVoice(s => s.status);
  const title = !status ? "Voice mode: talk with Alpha" : !status.available ? `Voice is not available: ${status.why}`
    : voiceReady(status) ? "Voice mode: talk with Alpha, hear it answer" : `Voice mode (first use downloads ${status.downloadMb} MB, once)`;
  return (
    <button type="button" className="ib voice-mode" aria-label="Voice mode" title={title} disabled={!!status && !status.available}
      onClick={() => useUi.getState().set({ overlay: "voice" })}>
      <Icon name="wave" />
    </button>
  );
}

/** Read one reply aloud, or stop it. */
export function ReadAloud({ id, text }: { id: string; text: string }) {
  const c = useBackend();
  const reading = useVoice(s => s.reading === id);
  const [, tick] = useState(0);
  useEffect(() => {
    if (!reading) return;
    const t = setInterval(() => { if (!speaking()) useVoice.setState({ reading: null }); else tick(x => x + 1); }, 400);
    return () => clearInterval(t);
  }, [reading]);
  const click = async () => {
    if (reading) { stopSpeaking(c); return; }
    primeAudio();                                            // inside the click, so the reply may play
    const s = useVoice.getState().status ?? (await loadVoice(c));
    if (!s) { voiceFail("Voice did not answer: restart Herzian Code's backend and try again."); return; }
    if (!s.available) { voiceFail(`Voice is not available in this build: ${s.why}`); return; }
    if (!s.speak) {                                          // the one-time download, then it reads
      useSettings.getState().toast(`Downloading Alpha's voice (${s.downloadMb} MB, once). It reads this reply when ready.`);
      await prepareVoice(c);
      const off = useVoice.subscribe(st => { if (st.status?.speak) { off(); void speak(c, text, { reading: id }); } });
      return;
    }
    void speak(c, text, { reading: id });
  };
  return (
    <button type="button" className={reading ? "read-aloud on" : "read-aloud"} aria-label={reading ? "Stop reading" : "Read aloud"}
      title={reading ? "Stop reading" : "Read aloud"} onClick={() => void click()}>
      <Icon name={reading ? "square" : "volume"} size={13} />
    </button>
  );
}

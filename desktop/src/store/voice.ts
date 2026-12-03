import { create } from "zustand";
import type { AppEvent } from "@/contract/events";
import type { VoiceProgress, VoiceStatus } from "@/contract/types";
import type { RpcClient } from "@/rpc/client";
import { useSettings } from "@/store/settings";
import { Mic, SILENT, Speaker, type Levels } from "@/voice/audio";

/** Voice, through OpenVox. Herzian reads replies aloud (a button on any reply, every reply with Settings > Voice >
 * Read replies aloud, and always in voice mode), and hears the person (the composer's mic, or voice mode: talk, it
 * answers out loud, talk again; speaking over it interrupts it). */

export type VoicePhase = "off" | "setup" | "listening" | "hearing" | "transcribing" | "thinking" | "speaking";

interface VoiceState {
  status: VoiceStatus | null;
  progress: VoiceProgress | null;
  /** Voice mode is open on this session. */
  sessionId: string | null;
  phase: VoicePhase;
  /** The mic is paused in voice mode. */
  muted: boolean;
  /** What the person said last, and what Herzian is saying now (captions). */
  heard: string;
  saying: string;
  /** The reply turn being read aloud from a reply's own button (its id), for that button's state. */
  reading: string | null;
  error: string;
  dictating: boolean;
}

const speaker = new Speaker();
let mic: Mic | null = null;
let client: RpcClient | null = null;
let offEvents: (() => void) | null = null;
let loop: number | null = null;

/** Speech queued for playback, in order: each id's chunks play only after the ids before it finished. */
const order: string[] = [];
const chunks = new Map<string, { got: Map<number, string>; next: number; last: number | null }>();
let seq = 0;

function pump(): void {
  while (order.length) {
    const id = order[0];
    const q = chunks.get(id);
    if (!q) { order.shift(); continue; }
    while (q.got.has(q.next)) { void speaker.play(q.got.get(q.next)!); q.got.delete(q.next); q.next++; }
    if (q.last !== null && q.next >= q.last) { order.shift(); chunks.delete(id); continue; }
    break;
  }
}

export const useVoice = create<VoiceState>(() => ({
  status: null, progress: null, sessionId: null, phase: "off", muted: false, heard: "", saying: "", reading: null, error: "", dictating: false,
}));

const set = useVoice.setState;
const get = useVoice.getState;

/** Say why voice failed: in the overlay when it is open, else as a toast (a silent failure looks like nothing happened). */
export function voiceFail(msg: string): void {
  set({ error: msg, reading: null });
  if (!get().sessionId) useSettings.getState().toast(msg);
}

/** Wake the audio output inside a click, so speech that arrives later may play. */
export function primeAudio(): void { speaker.prime(); }

export function voiceReady(s: VoiceStatus | null = get().status): boolean {
  return !!s && s.available && s.speak && s.hear;
}

/** Hook the backend's voice events once per client. */
export function bindVoice(c: RpcClient): void {
  if (client === c && offEvents) return;
  offEvents?.();
  client = c;
  offEvents = c.onEvent((e: AppEvent) => {
    if (e.type === "voice.audio") {
      const q = chunks.get(e.id);
      if (!q) return;                                       // stopped, or someone else's
      if (e.audio) q.got.set(e.seq, e.audio);
      if (e.last) q.last = e.seq;
      if (e.error) voiceFail(`Could not speak: ${e.error}`);
      pump();
    } else if (e.type === "voice.progress") set({ progress: e.progress });
    else if (e.type === "voice.status") {
      set({ status: e.status, progress: e.status.preparing, error: e.status.error ? `Voice download failed: ${e.status.error}` : get().error });
      if (get().phase === "setup" && voiceReady(e.status)) void startListening();
    }
  });
}

export async function loadVoice(c: RpcClient): Promise<VoiceStatus | null> {
  bindVoice(c);
  try {
    const s = await c.call("voice.status", {});
    set({ status: s, progress: s.preparing });
    return s;
  } catch { return null; }
}

export async function prepareVoice(c: RpcClient): Promise<void> {
  bindVoice(c);
  try {
    const s = await c.call("voice.prepare", {});
    set({ status: s, progress: s.preparing, error: "" });
  } catch (e) { set({ error: e instanceof Error ? e.message : String(e) }); }
}

/** Read text aloud. `queue` adds it after what is playing (a reply streamed sentence by sentence); otherwise it
 * replaces it. */
export async function speak(c: RpcClient, text: string, opts: { queue?: boolean; reading?: string | null; voice?: string } = {}): Promise<void> {
  bindVoice(c);
  if (!text.trim()) return;
  if (!opts.queue) stopSpeaking(c, false);
  const id = `v${Date.now().toString(36)}${(seq++).toString(36)}`;
  order.push(id);
  chunks.set(id, { got: new Map(), next: 0, last: null });
  if (opts.reading !== undefined) set({ reading: opts.reading });
  try {
    await c.call("voice.speak", opts.voice ? { id, text, voice: opts.voice } : { id, text });
  } catch (e) {
    chunks.delete(id);
    order.splice(order.indexOf(id), 1);
    voiceFail(e instanceof Error ? e.message : String(e));
  }
}

/** Speech is queued or playing. */
export function speaking(): boolean { return order.length > 0 || speaker.busy; }

export function stopSpeaking(c: RpcClient | null = client, tell = true): void {
  for (const id of order) if (tell) void c?.call("voice.stop", { id }).catch(() => {});
  order.length = 0;
  chunks.clear();
  speaker.stop();
  set({ reading: null });
}

// ---- voice mode -------------------------------------------------------------------------------------------

const SPEECH = 0.018;          // loudness that counts as speech (rms)
const BARGE = 0.05;            // louder: needed to interrupt while Herzian speaks (its own voice leaks in)
const START_MS = 160;          // speech this long starts an utterance
const END_MS = 900;            // silence this long ends it
const MIN_S = 0.35;            // shorter is a cough, not words

let floor = 0.006;
let loudSince = 0, quietSince = 0;

/** Open voice mode on a session: listen, send what is said, read the reply aloud, listen again. */
export async function openVoice(c: RpcClient, sessionId: string): Promise<void> {
  bindVoice(c);
  primeAudio();
  set({ sessionId, heard: "", saying: "", error: "", muted: false, phase: "setup" });
  const s = (await loadVoice(c)) ?? get().status;
  if (!s?.available) { set({ error: s?.why ? `Voice is not available in this build (${s.why}).` : "Voice is not available." }); return; }
  if (!voiceReady(s)) return;                              // the overlay offers the one-time download
  void c.call("voice.prepare", {}).catch(() => {});        // loads the engines now, so the first reply is quick
  for (const helper of ["voice-hear", "voice-speak"]) void c.call("gpu.hint", { helper, perMinute: 8 }).catch(() => {});
  await startListening();
}

async function startListening(): Promise<void> {
  if (!get().sessionId) return;
  try {
    mic ??= await Mic.open();
  } catch (e) {
    set({ error: e instanceof Error && e.name === "NotAllowedError" ? "Microphone access was refused. Allow it for Herzian Code in Windows Settings > Privacy > Microphone." : `No microphone: ${e instanceof Error ? e.message : String(e)}` });
    return;
  }
  set({ phase: speaking() ? "speaking" : "listening" });
  if (loop === null) loop = window.setInterval(tick, 50);
}

function tick(): void {
  const st = get();
  if (!mic || !st.sessionId) return;
  const now = performance.now();
  const lvl = mic.raw;
  const talking = speaking();
  if (st.phase === "speaking" && !talking) set({ phase: "listening", saying: "" });
  if (st.muted || st.phase === "transcribing" || st.phase === "thinking") { loudSince = 0; return; }
  if (!mic.isRecording) floor = floor * 0.98 + Math.min(lvl, 0.05) * 0.02;   // learn the room's noise
  const loud = lvl > Math.max(talking ? BARGE : SPEECH, floor * 3);
  if (!mic.isRecording) {
    if (loud) {
      loudSince ||= now;
      if (now - loudSince >= START_MS) {
        if (talking) stopSpeaking();                       // the person spoke over Herzian: stop and listen
        mic.start();
        quietSince = 0;
        set({ phase: "hearing", saying: "" });
      }
    } else loudSince = 0;
    return;
  }
  if (loud) { quietSince = 0; return; }
  quietSince ||= now;
  if (now - quietSince >= END_MS) void finishUtterance();
}

async function finishUtterance(now = false): Promise<void> {
  if (!mic || !client) return;
  const said = mic.take();
  loudSince = quietSince = 0;
  if (said.seconds < MIN_S + (now ? 0 : END_MS / 1000)) { set({ phase: "listening" }); return; }
  set({ phase: "transcribing" });
  try {
    const r = await client.call("voice.transcribe", { audio: said.audio, rate: said.rate });
    const text = r.text.trim();
    if (!text || /^[\s.,!?]*$/.test(text)) { set({ phase: "listening" }); return; }
    set({ heard: text, phase: "thinking", saying: "" });
    const id = get().sessionId;
    if (id) await client.call("session.send", { id, text, attachments: [] });
  } catch (e) {
    set({ phase: "listening", error: e instanceof Error ? e.message : String(e) });
  }
}

/** Send what has been said so far now, without waiting for the pause. */
export function sendNow(): void {
  if (mic?.isRecording) void finishUtterance(true);
}

export function setMuted(m: boolean): void {
  if (m) mic?.cancel();
  set({ muted: m, phase: m ? (speaking() ? "speaking" : "listening") : get().phase });
}

export function closeVoice(): void {
  if (loop !== null) { clearInterval(loop); loop = null; }
  mic?.close();
  mic = null;
  stopSpeaking();
  set({ sessionId: null, phase: "off", heard: "", saying: "", muted: false });
}

/** Called as a reply streams in voice mode, or lands: Herzian is now saying this. */
export function noteSaying(text: string): void {
  set({ saying: text, phase: get().sessionId ? "speaking" : get().phase });
}

/** Back to listening once a reply finished without anything to say (tool steps, a job starting). */
export function backToListening(): void {
  if (get().sessionId && !speaking() && get().phase !== "hearing") set({ phase: "listening" });
}

/** Low/high/overall level for the orb: the person's voice while it listens, its own while it speaks. */
export function voiceBands(): Levels {
  const p = get().phase;
  if (p === "speaking" || speaking()) return speaker.bands();
  if ((p === "listening" || p === "hearing") && mic && !get().muted) return mic.bands();
  return SILENT;
}

/** Live loudness for the blob: the mic while listening, the speaker while speaking. */
export function voiceLevel(): number {
  const p = get().phase;
  if (p === "speaking" || speaking()) return speaker.level();
  if (p === "listening" || p === "hearing") return mic?.level ?? 0;
  return 0;
}

// ---- dictation (the composer's mic) -----------------------------------------------------------------------

let dictMic: Mic | null = null;

export async function startDictation(c: RpcClient): Promise<void> {
  bindVoice(c);
  const s = get().status ?? (await loadVoice(c));
  if (!s?.available) throw new Error(s?.why ? `Voice is not available: ${s.why}` : "Voice is not available.");
  if (!s.hear) { await prepareVoice(c); throw new Error("Downloading speech recognition first (one time). Try again when it finishes."); }
  dictMic = await Mic.open();
  dictMic.start();
  set({ dictating: true });
}

export async function stopDictation(c: RpcClient): Promise<string> {
  const m = dictMic;
  dictMic = null;
  set({ dictating: false });
  if (!m) return "";
  const said = m.take();
  m.close();
  if (said.seconds < 0.3) return "";
  const r = await c.call("voice.transcribe", { audio: said.audio, rate: said.rate });
  return r.text.trim();
}

export function dictationLevel(): number { return dictMic?.level ?? 0; }

// OS notifications (src-tauri/src/notify.rs) for when Nate is away from the window.
import { useEffect } from "react";
import type { AppEvent } from "@/contract/events";
import type { Settings } from "@/contract/types";
import { useBackend } from "@/rpc/BackendProvider";
import { useSettings } from "@/store/settings";
import { useUi } from "@/store/ui";
import { invoke } from "./tauri";

export type NotifyEvent = Extract<AppEvent, { type: "notify" }>;

/** Settings the Notifications tab owns (Task 15's schema); on unless turned off. */
const DEFAULTS: Settings = { "notify.os": true, "notify.needsMe": true, "notify.jobDone": true, "bridge.screenshots": "ask" };

/** Only when the window is not focused, Windows notifications are on, and the matching "Tell me when" row is on. */
export function shouldNotify(e: NotifyEvent, { focused, settings, now = new Date() }: { focused: boolean; settings: Settings; now?: Date }): boolean {
  if (settings["notify.os"] === false) return false;
  if (focused && settings["notify.onlyAway"] !== false) return false;
  const kind = e.kind ?? (e.askId || e.screenshot ? "needsMe" : "jobDone");
  if (settings[`notify.${kind}`] === false) return false;
  return kind === "needsMe" || !inQuietHours(settings["notify.quietHours"], now);
}

/** "22:00-07:00" style windows (may wrap midnight). */
export function inQuietHours(v: unknown, now: Date): boolean {
  const mins = now.getHours() * 60 + now.getMinutes();
  const at = (s: string) => { const [h, m] = s.split(":").map(Number); return (h || 0) * 60 + (m || 0); };
  for (const w of Array.isArray(v) ? v : typeof v === "string" && v ? [v] : []) {
    const m = String(w).match(/(\d{1,2}(?::\d{2})?)\s*[-–]\s*(\d{1,2}(?::\d{2})?)/);
    if (!m) continue;
    const a = at(m[1]), b = at(m[2]);
    if (a <= b ? mins >= a && mins < b : mins >= a || mins < b) return true;
  }
  return false;
}

/** Settings > Notifications > Sound: a short tone made in the page (no files to ship). */
export function playChime(kind: unknown) {
  if (kind === "None" || typeof AudioContext === "undefined") return;
  try {
    const ac = new AudioContext();
    const notes = kind === "Ping" ? [1320] : [880, 1175];
    notes.forEach((f, i) => {
      const o = ac.createOscillator(), g = ac.createGain();
      o.type = "sine"; o.frequency.value = f;
      const t = ac.currentTime + i * 0.12;
      g.gain.setValueAtTime(0.0001, t); g.gain.exponentialRampToValueAtTime(0.18, t + 0.02); g.gain.exponentialRampToValueAtTime(0.0001, t + 0.35);
      o.connect(g).connect(ac.destination); o.start(t); o.stop(t + 0.4);
    });
    setTimeout(() => void ac.close().catch(() => {}), 1200);
  } catch { /* no audio device */ }
}

export const notifySend = (title: string, body: string, askId?: string) => invoke<void>("notify_send", { title, body, askId: askId ?? null });

/**
 * Turns notify events into OS notifications, and screenshot asks into the screenshot overlay. Desktop notifications
 * cannot carry buttons or a click handler, so the session a notification was about opens when the window next gets
 * focus; its ask is answered on the in-app card (answerAsk keeps it to one answer).
 */
export function useNotifications() {
  const c = useBackend();
  useEffect(() => {
    void useSettings.getState().load(c);
    let pending: string | null = null;
    const onFocus = () => { if (pending) { useUi.getState().go({ view: "session", id: pending }); pending = null; } };
    window.addEventListener("focus", onFocus);
    const off = c.onEvent(e => {
      if (e.type !== "notify") return;
      const settings: Settings = { ...DEFAULTS, ...useSettings.getState().values };
      if (e.screenshot && settings["bridge.screenshots"] !== false && settings["bridge.screenshots"] !== "off") {
        useUi.getState().set({ overlay: "screenshot", shotAsk: { sessionId: e.sessionId, text: e.body, pictureId: e.pictureId } });
      }
      if (e.camera) useUi.getState().set({ overlay: "camera", shotAsk: { sessionId: e.sessionId, text: e.body, pictureId: e.pictureId } });
      if (shouldNotify(e, { focused: document.hasFocus(), settings })) {
        playChime(settings["notify.sound"] ?? "Soft chime");
        pending = e.sessionId;
        void notifySend(e.title, e.body, e.askId).catch(() => {});
      }
    });
    return () => { off(); window.removeEventListener("focus", onFocus); };
  }, [c]);
}

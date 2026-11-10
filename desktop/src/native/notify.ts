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
export function shouldNotify(e: NotifyEvent, { focused, settings }: { focused: boolean; settings: Settings }): boolean {
  if (focused || settings["notify.os"] === false) return false;
  const row = e.askId || e.screenshot ? "notify.needsMe" : "notify.jobDone";
  return settings[row] !== false;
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
        useUi.getState().set({ overlay: "screenshot", shotAsk: { sessionId: e.sessionId, text: e.body } });
      }
      if (shouldNotify(e, { focused: document.hasFocus(), settings })) {
        pending = e.sessionId;
        void notifySend(e.title, e.body, e.askId).catch(() => {});
      }
    });
    return () => { off(); window.removeEventListener("focus", onFocus); };
  }, [c]);
}

import { useCallback, useEffect, useState } from "react";
import type { PermissionItem, PermissionsStatus } from "@/contract/types";
import { Icon, type IconName } from "@/lib/icons";
import { useBackend } from "@/rpc/BackendProvider";
import { useSettings } from "@/store/settings";
import { Sec } from "./Rows";

const ICON: Record<PermissionItem["id"], IconName> = { microphone: "mic", camera: "camera", notifications: "bell" };
const STATE: Record<PermissionItem["state"], [string, string]> = {
  allowed: ["Allowed", "tag g"], denied: ["Off", "tag r"], "off-for-desktop-apps": ["Off for desktop apps", "tag r"],
  "off-for-device": ["Off for this PC", "tag r"], unknown: ["Unknown", "tag"],
};

/** Ask the app's own way first (the webview's prompt), so Windows lists Herzian under the switch. */
async function ask(id: PermissionItem["id"]): Promise<void> {
  if (id === "notifications") {
    if (typeof Notification !== "undefined" && Notification.permission === "default") await Notification.requestPermission();
    return;
  }
  const s = await navigator.mediaDevices.getUserMedia(id === "microphone" ? { audio: true } : { video: true });
  s.getTracks().forEach(t => t.stop());
}

/** The Windows privacy switches Herzian needs: what Windows allows now, a way to ask, and the exact Settings page
 *  when Windows says no. `only` narrows it to some (the Voice tab shows just the microphone). */
export function WinPermissions({ only, title = "Windows permissions" }: { only?: PermissionItem["id"][]; title?: string }) {
  const c = useBackend();
  const [st, setSt] = useState<PermissionsStatus | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const load = useCallback(() => { void c.call("permissions.status", {}).then(setSt).catch(() => setSt(null)); }, [c]);
  useEffect(() => {
    load();
    window.addEventListener("focus", load);          // back from Windows Settings: read the switches again
    return () => window.removeEventListener("focus", load);
  }, [load]);
  if (!st || st.platform !== "win32") return null;
  const items = st.items.filter(i => !only || only.includes(i.id));
  if (!items.length) return null;
  const blocked = items.filter(i => i.state !== "allowed" && i.state !== "unknown").length;

  const request = async (i: PermissionItem) => {
    setBusy(i.id);
    try {
      if (i.state === "allowed") await ask(i.id);
      else await c.call("permissions.open", { id: i.id });
    } catch (e) {
      const denied = e instanceof Error && e.name === "NotAllowedError";
      useSettings.getState().toast(denied ? `${i.label} was refused. Opening Windows Settings so you can allow it.` : `${i.label}: ${e instanceof Error ? e.message : String(e)}`);
      if (denied) await c.call("permissions.open", { id: i.id }).catch(() => {});
    } finally {
      setBusy(null);
      load();
    }
  };

  return (
    <Sec title={title} action={blocked ? <span className="tag r">{blocked} need{blocked === 1 ? "s" : ""} you</span> : <span className="tag g">All set</span>}>
      {items.map(i => {
        const [label, cls] = STATE[i.state];
        return (
          <div className="sr" key={i.id} aria-label={i.label}>
            <div className="row" style={{ gap: 12 }}>
              <span className="ic cap-ic"><Icon name={ICON[i.id]} size={16} /></span>
              <div className="t"><div>{i.label} <span className={cls} style={{ marginLeft: 6 }}>{label}</span></div><div>{i.state === "allowed" ? i.why : i.detail}</div></div>
            </div>
            <button type="button" className="btn sm" disabled={busy === i.id} onClick={() => void request(i)}>
              {i.state === "allowed" ? "Check access" : "Open Windows Settings"}
            </button>
          </div>
        );
      })}
    </Sec>
  );
}

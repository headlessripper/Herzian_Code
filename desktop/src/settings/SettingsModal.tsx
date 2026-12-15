import { useEffect } from "react";
import { env } from "@/lib/env";
import { Icon, type IconName } from "@/lib/icons";
import { useBackend } from "@/rpc/BackendProvider";
import { useSettings } from "@/store/settings";
import { useUi, type SettingsTab } from "@/store/ui";
import { AppearanceTab } from "./tabs/Appearance";
import { CapabilitiesTab } from "./tabs/Capabilities";
import { CodeTab } from "./tabs/Code";
import { VoiceTab } from "./tabs/Voice";
import { CustomizeTab } from "./tabs/Customize";
import { DeveloperTab } from "./tabs/Developer";
import { EnvironmentTab } from "./tabs/Environment";
import { NotificationsTab } from "./tabs/Notifications";
import { UpdatesTab } from "./tabs/Updates";
import { ProfileTab, YourAlphaTab } from "./tabs/YourAlpha";
import { useProfile } from "@/store/profile";

const TABS: [SettingsTab, string, IconName, string][] = [
  ["profile", "Profile", "user", "Who you are to Herzian: your name, what it calls you, your avatar. Kept on this computer."],
  ["code", "Code", "terminal", "How Alpha works in your projects."],
  ["voice", "Voice", "wave", "Talk with Alpha and hear it answer, through OpenVox. Everything runs on this computer."],
  ["notifications", "Notifications", "bell", "When and how Alpha gets your attention."],
  ["capabilities", "Capabilities", "shield", "What Alpha may do on this PC. Learning can narrow these, never widen them."],
  ["alpha", "Your Alpha", "brain", "One mind across every session and every cortex."],
  ["customize", "Customize", "blocks", "Connectors, skills and plugins. Alpha can also forge its own."],
  ["developer", "Developer", "globe", "Serve Alpha and its model to other apps and devices: an OpenAI-compatible API and a web chat."],
  ["environment", "Environment", "settings", "Every tunable Alpha reads at start: thresholds, budgets, model and server settings."],
  ["updates", "Updates", "download", "Herzian Code and its backend ship apart and update on their own; versions come from GitHub releases."],
  ["appearance", "Appearance", "palette", "Herzian Code shares Aretlyx's layout and wears its own colours."],
];

/** The settings overlay (Settings*.dc.html): six tabs on the left, the tab's sections on the right. */
export function SettingsModal({ tab }: { tab: SettingsTab }) {
  const c = useBackend();
  const me = useProfile(s => s.p);
  const set = useUi(s => s.set);
  const close = () => set({ settingsTab: null });
  useEffect(() => { void useSettings.getState().load(c); }, [c]);
  useEffect(() => {
    useUi.setState(s => ({ modals: s.modals + 1 }));
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") useUi.getState().set({ settingsTab: null }); };
    window.addEventListener("keydown", esc);
    return () => { window.removeEventListener("keydown", esc); useUi.setState(s => ({ modals: Math.max(0, s.modals - 1) })); };
  }, []);
  const [, title, , sub] = TABS.find(t => t[0] === tab) ?? TABS[0];

  return (
    <>
      <div className="scrim" onClick={close} aria-hidden />
      <div className="modal settings-modal" role="dialog" aria-modal="true" aria-label="Settings">
        <nav className="mnav" aria-label="Settings sections">
          <div className="t">Settings</div>
          {TABS.map(([id, label, icon]) => (
            <button key={id} type="button" className={id === tab ? "mi on" : "mi"} aria-current={id === tab ? "page" : undefined} onClick={() => set({ settingsTab: id })}>
              <Icon name={icon} />{label}
            </button>
          ))}
          <div className="grow" />
          <div className="muted" style={{ fontSize: 12, padding: "0 10px", lineHeight: 1.5 }}>{me?.name || env.USER_NAME}<br />Settings sync to your account. Appearance stays on this computer.</div>
        </nav>
        <div className="mbody">
          <div className="mhead">
            <div className="col" style={{ gap: 2 }}><b style={{ fontSize: 18, fontWeight: 600 }}>{title}</b><span className="muted" style={{ fontSize: 12.5 }}>{sub}</span></div>
            <button type="button" className="ib" style={{ marginLeft: "auto" }} aria-label="Close settings" onClick={close}><Icon name="x" /></button>
          </div>
          <div className="mscroll">
            {tab === "profile" ? <ProfileTab /> : tab === "code" ? <CodeTab /> : tab === "voice" ? <VoiceTab /> : tab === "notifications" ? <NotificationsTab /> : tab === "capabilities" ? <CapabilitiesTab />
              : tab === "alpha" ? <YourAlphaTab /> : tab === "customize" ? <CustomizeTab /> : tab === "developer" ? <DeveloperTab />
              : tab === "environment" ? <EnvironmentTab /> : tab === "updates" ? <UpdatesTab /> : <AppearanceTab />}
          </div>
        </div>
      </div>
    </>
  );
}

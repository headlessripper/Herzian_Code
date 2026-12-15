import type { SettingValue } from "@/contract/types";
import type { SettingsTab } from "@/store/ui";

/**
 * Every row of the six Settings boards, in their order and copy, plus the spec's rows the boards leave out
 * (bypass, allowed sites, PRs, computer use, files and the internet, download sites, Remote Control).
 * Values come from the backend; `local` rows live on this computer (Appearance).
 */
export interface SettingDef {
  key: string;
  tab: SettingsTab;
  section: string;
  label: string;
  hint?: string;
  type: "switch" | "select" | "text" | "list" | "seg";
  /** What the control shows. */
  options?: string[];
  /** What is stored for each option, when it differs from what is shown. Later entries give Alpha more room. */
  values?: string[];
  later?: boolean;
  /** Turning it up lets Alpha do more without asking: Nate confirms it, and the backend can never do it. */
  widens?: boolean;
  /** For a `widens` row: turning it off, or taking items out of the list, is what lets Alpha do more. */
  inverse?: boolean;
  /** Shown, never changeable. */
  locked?: boolean;
  /** Stored on this computer, not in the backend. */
  local?: boolean;
  /** The Confirm a widening asks with. */
  confirm?: { title: string; body: string; label: string };
}

const BYPASS_WARNING = "Alpha will edit, install and run commands without asking, inside and outside the worktree. Use it only on a machine or folder you can throw away.";

export const SETTINGS: SettingDef[] = [
  // Code
  { key: "code.defaultCortex", tab: "code", section: "Cortex", label: "Default cortex", hint: "The model Alpha thinks with. Swap it any time; the mind and memory stay.", type: "select" },
  { key: "code.routeSpecialists", tab: "code", section: "Cortex", label: "Route specialists by track record", hint: "Each specialty goes to the cortex that has done it best", type: "switch" },
  { key: "code.thinking", tab: "code", section: "Cortex", label: "Think before answering", hint: "The model reasons first (slower, often better on hard questions); each reply shows its thought process, folded", type: "switch" },
  // Updates
  { key: "updates.auto", tab: "updates", section: "Automatic updates", label: "Update automatically",
    hint: "Install new backend versions as they come out and switch to them once nothing is running. Off: you are told, and install when you choose.", type: "switch" },
  // Voice (OpenVox)
  { key: "voice.default", tab: "voice", section: "Voice", label: "Alpha's voice", hint: "The OpenVox voice Alpha speaks with. Pick one to hear it.", type: "select" },
  { key: "voice.speed", tab: "voice", section: "Voice", label: "Speaking speed", type: "seg", options: ["Slower", "Natural", "Faster", "Quick"], values: ["0.85", "1.0", "1.15", "1.3"] },
  { key: "voice.autoRead", tab: "voice", section: "Voice", label: "Read replies aloud", hint: "Every reply is spoken as it is written, not only in voice mode. Each reply also has its own Read aloud button.", type: "switch" },
  { key: "voice.language", tab: "voice", section: "Listening", label: "Language you speak", hint: "Detecting works for most languages; naming yours is a little quicker and surer", type: "select",
    options: ["Detect automatically", "English", "Spanish", "French", "German", "Italian", "Portuguese", "Dutch", "Japanese", "Chinese", "Korean", "Hindi"],
    values: ["", "en", "es", "fr", "de", "it", "pt", "nl", "ja", "zh", "ko", "hi"] },
  { key: "code.frontier", tab: "code", section: "Cortex", label: "Frontier cortex", hint: "Claude, Gemini and the other hosted frontier models, with your own API key", type: "switch" },
  { key: "code.permissionMode", tab: "code", section: "Sessions", label: "Default permission mode", hint: "Accept edits still asks for installs, pushes and anything outside the worktree. Auto lets Herzian decide: it goes ahead on routine work and asks only for risky or irreversible actions", type: "seg", options: ["Plan", "Ask first", "Accept edits", "Auto"], values: ["plan", "default", "accept-edits", "auto"], widens: true },
  { key: "code.fullAccessHome", tab: "code", section: "Sessions", label: "Full access in my user folder", hint: "Alpha reads, edits and runs anywhere in your user folder without asking. Plan mode and your always-ask commands still hold.", type: "switch", widens: true,
    confirm: { title: "Give Alpha your whole user folder?", body: "Alpha will read, edit and run commands anywhere under your user folder without asking first.", label: "Give full access" } },
  { key: "code.anywhere", tab: "code", section: "Sessions", label: "Work anywhere on this computer", hint: "Every drive is in reach; outside your user folder Alpha asks before it edits or runs", type: "switch", widens: true },
  { key: "code.worktree", tab: "code", section: "Sessions", label: "A worktree for every session", hint: "Each job gets its own branch; your checkout stays untouched", type: "switch", widens: true, inverse: true },
  { key: "code.branchPrefix", tab: "code", section: "Sessions", label: "Branch prefix", type: "text" },
  { key: "code.budgets", tab: "code", section: "Sessions", label: "Budgets per job", hint: "Alpha stops and asks when one runs out", type: "list" },
  { key: "code.autoArchive", tab: "code", section: "Sessions", label: "Auto-archive", hint: "A day after its changes are on the ground or merged", type: "switch" },
  { key: "code.allowedCommands", tab: "code", section: "Commands", label: "Allowed without asking", type: "list", widens: true },
  { key: "code.alwaysAsk", tab: "code", section: "Commands", label: "Always ask", type: "list", widens: true, inverse: true },
  { key: "code.shell", tab: "code", section: "Commands", label: "Terminal shell", hint: "For the Terminal pane and the shell tool", type: "select", options: ["PowerShell", "Git Bash"], values: ["powershell", "gitbash"] },
  { key: "code.allowedSites", tab: "code", section: "Tools", label: "Allowed sites", hint: "The browser pane opens these without asking", type: "list", widens: true },
  { key: "code.keepCookies", tab: "code", section: "Tools", label: "Keep cookies", hint: "Per session, or shared by every session's browser", type: "seg", options: ["Per session", "Shared"], values: ["session", "shared"] },
  { key: "code.prAuto", tab: "code", section: "Pull requests", label: "Open pull requests automatically", hint: "When a job's checks pass; pushing still asks", type: "switch", widens: true },
  { key: "code.prDraft", tab: "code", section: "Pull requests", label: "Open them as drafts", type: "switch" },
  { key: "code.allowBypass", tab: "code", section: "Local development", label: "Allow bypass permissions mode", hint: "Offers a mode where nothing asks first", type: "switch", widens: true,
    confirm: { title: "Allow bypass permissions mode?", body: BYPASS_WARNING, label: "Allow bypass" } },
  { key: "bridge.awakeOnBattery", tab: "code", section: "Local development", label: "Keep awake on battery", type: "switch" },
  { key: "code.remoteControl", tab: "code", section: "Local development", label: "Remote Control", hint: "Steer sessions from your phone on this network: a link per device", type: "switch", widens: true },

  // Notifications
  { key: "notify.needsMe", tab: "notifications", section: "Tell me when", label: "Alpha needs me", hint: "A permission ask, a question, or a budget running out", type: "switch" },
  { key: "notify.jobDone", tab: "notifications", section: "Tell me when", label: "A job finishes", hint: "With what changed and whether the done-when checks pass", type: "switch" },
  { key: "notify.testFails", tab: "notifications", section: "Tell me when", label: "A watched test fails", type: "switch" },
  { key: "notify.toolReview", tab: "notifications", section: "Tell me when", label: "A forged tool is ready for review", type: "switch" },
  { key: "notify.surprise", tab: "notifications", section: "Tell me when", label: "A specialist is surprised", hint: "Usually handled without you", type: "switch" },
  { key: "notify.morning", tab: "notifications", section: "Tell me when", label: "Morning summary", hint: "What sleep consolidated, what changed in memory", type: "switch" },
  { key: "notify.os", tab: "notifications", section: "How", label: "Windows notifications", hint: "Even when Herzian Code is minimised", type: "switch" },
  { key: "notify.sound", tab: "notifications", section: "How", label: "Sound", type: "select", options: ["Soft chime", "Ping", "None"] },
  { key: "notify.badge", tab: "notifications", section: "How", label: "Badge on the bubble", hint: "A count of what waits on you", type: "switch" },
  { key: "notify.onlyAway", tab: "notifications", section: "How", label: "Only when I'm away from the app", type: "switch" },
  { key: "notify.email", tab: "notifications", section: "How", label: "Email through Aretlyx", hint: "After deployment", type: "switch", later: true },
  { key: "notify.quietHours", tab: "notifications", section: "How", label: "Quiet hours", hint: "Only “Alpha needs me” gets through", type: "list" },

  // Capabilities
  { key: "capabilities.browser", tab: "capabilities", section: "Hands", label: "Browser", hint: "Its own browser pane; a new site asks first", type: "seg", options: ["Off", "Ask per site", "On"], values: ["off", "ask", "on"], widens: true },
  { key: "bridge.screenshots", tab: "capabilities", section: "Hands", label: "Screenshots", hint: "Region, window or full screen; you see what is sent", type: "seg", options: ["Off", "Ask", "On"], values: ["off", "ask", "on"], widens: true },
  { key: "bridge.readHardware", tab: "capabilities", section: "Hands", label: "Bridge: read hardware", hint: "GPU, memory, disks, temperatures", type: "switch" },
  { key: "bridge.keepAwake", tab: "capabilities", section: "Hands", label: "Bridge: keep this PC awake", hint: "While a job or task runs", type: "switch" },
  { key: "capabilities.systemSettings", tab: "capabilities", section: "Hands", label: "Change system settings", hint: "Never. Alpha tells you how instead.", type: "switch", locked: true },
  { key: "capabilities.downloads", tab: "capabilities", section: "Hands", label: "Downloads", hint: "Models, packages and files; each one asks", type: "seg", options: ["Off", "Ask"], values: ["off", "ask"], widens: true },
  { key: "capabilities.computerUse", tab: "capabilities", section: "Files and computer use", label: "Computer use", hint: "Clicks and types in other apps; each app asks first", type: "switch", widens: true },
  { key: "capabilities.internetInFiles", tab: "capabilities", section: "Files and computer use", label: "Use the internet while making files", type: "switch", widens: true },
  { key: "capabilities.downloadSites", tab: "capabilities", section: "Files and computer use", label: "Allowed download sites", type: "list", widens: true },
  { key: "capabilities.specialists", tab: "capabilities", section: "Mind", label: "Specialists", hint: "At most this many at once", type: "switch" },
  { key: "capabilities.forge", tab: "capabilities", section: "Mind", label: "Forge tools", hint: "New tools stay in the sandbox until you approve them", type: "switch", widens: true },
  { key: "capabilities.webLearning", tab: "capabilities", section: "Mind", label: "Learn from the web", hint: "Reads docs it needs and keeps where it read them", type: "switch", widens: true },
  { key: "capabilities.sleep", tab: "capabilities", section: "Mind", label: "Sleep", hint: "Consolidates memory overnight", type: "switch" },

  // Your Alpha
  { key: "alpha.instructions", tab: "alpha", section: "Instructions", label: "Instructions", type: "text" },
  { key: "alpha.remember", tab: "alpha", section: "Memory", label: "Remember across sessions", hint: "What it lived, was told and read, each with where it came from", type: "switch" },
  { key: "alpha.memoryScope", tab: "alpha", section: "Memory", label: "Whose memory", hint: "Session tokens keep people apart on a shared PC", type: "seg", options: ["Per account", "One shared"], values: ["account", "shared"] },
  { key: "alpha.sleepAt", tab: "alpha", section: "Memory", label: "Sleep at", hint: "Replays the day; only confirmed entries become lasting", type: "text" },
  { key: "alpha.tokens", tab: "alpha", section: "Session tokens", label: "Devices", hint: "Each device gets its own Remote Control link; take one out to revoke it", type: "list" },

  // Customize: connectors, skills and plugins come from connectors.list.

  // Appearance (this computer)
  { key: "appearance.matchSystem", tab: "appearance", section: "Theme", label: "Match Windows", hint: "Paper by day, your dark theme at night", type: "switch", local: true },
  { key: "appearance.density", tab: "appearance", section: "Layout", label: "Density", type: "seg", options: ["Comfortable", "Compact"], values: ["comfortable", "compact"], local: true },
  { key: "appearance.textSize", tab: "appearance", section: "Layout", label: "Text size", type: "seg", options: ["13", "14", "15", "16"], local: true },
  { key: "appearance.dock", tab: "appearance", section: "Layout", label: "Pane dock", hint: "Where Terminal, Changes and the rest sit", type: "seg", options: ["Right", "Bottom"], values: ["right", "bottom"], local: true },
  { key: "appearance.monoFont", tab: "appearance", section: "Layout", label: "Code font", type: "select", options: ["JetBrains Mono", "Cascadia Code", "Consolas"], local: true },
  { key: "appearance.reduceMotion", tab: "appearance", section: "Motion and bubble", label: "Reduce motion", hint: "No springs or glows", type: "switch", local: true },
  { key: "appearance.bubble", tab: "appearance", section: "Motion and bubble", label: "Show the bubble over other apps", hint: "Snaps to the screen edge", type: "switch", local: true },
  { key: "appearance.bubbleRing", tab: "appearance", section: "Motion and bubble", label: "Bubble ring shows", type: "seg", options: ["Job progress", "Off"], values: ["progress", "off"], local: true },
  { key: "appearance.bubbleSize", tab: "appearance", section: "Motion and bubble", label: "Bubble size", type: "seg", options: ["Small", "Medium", "Large"], values: ["48", "60", "72"], local: true },
  { key: "appearance.bubbleEdge", tab: "appearance", section: "Motion and bubble", label: "Bubble edge", type: "seg", options: ["Left", "Right"], values: ["left", "right"], local: true },
];

export const SETTING = Object.fromEntries(SETTINGS.map(d => [d.key, d])) as Record<string, SettingDef>;

/** The stored value of option `i`. */
export const optionValue = (d: SettingDef, i: number) => d.values?.[i] ?? d.options?.[i] ?? "";

/** True when going from `from` to `to` lets Alpha do more without asking. A locked row never changes, and a value
 * the row does not know counts as widening, so the backend cannot slip past the guard with one. */
export function widens(key: string, from: SettingValue | undefined, to: SettingValue): boolean {
  const d = SETTING[key];
  if (!d) return false;
  if (d.locked) return JSON.stringify(from) !== JSON.stringify(to);
  if (!d.widens) return false;
  if (typeof to === "boolean") return d.inverse ? !to && from !== false : to && from !== true;
  if (Array.isArray(to)) {
    const before = Array.isArray(from) ? from : [];
    return d.inverse ? before.some(x => !to.includes(x)) : to.some(x => !before.includes(x));
  }
  const order = d.values ?? d.options ?? [];
  const i = order.indexOf(String(to));
  return i < 0 || i > order.indexOf(String(from ?? ""));
}

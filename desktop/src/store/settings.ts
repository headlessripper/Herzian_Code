import { create } from "zustand";
import type { AppEvent } from "@/contract/events";
import type { Settings, SettingValue } from "@/contract/types";
import { applyAppearance, loadAppearance, saveAppearance, type Appearance } from "@/lib/theme";
import type { RpcClient } from "@/rpc/client";
import { widens } from "@/settings/schema";

export const IGNORED_WIDENING = "Alpha tried to change a permission setting; it was ignored";

export interface Toast { id: number; text: string }

interface SettingsState {
  values: Settings;
  loaded: boolean;
  toasts: Toast[];
  load(c: RpcClient): Promise<void>;
  /** Nate changes a setting. A widening value throws unless `confirmed` (the caller showed <Confirm> first). */
  set(c: RpcClient, key: string, value: SettingValue, confirmed?: boolean): Promise<void>;
  /** A backend event. The backend may narrow a permission setting, never widen one. */
  apply(e: AppEvent): void;
  /** After a reconnect: the backend's current values, each through `apply`, so it can narrow but never widen. */
  refresh(c: RpcClient): Promise<void>;
  toast(text: string): void;
  dismiss(id: number): void;
}

export const initialSettings = { values: {} as Settings, loaded: false, toasts: [] as Toast[] };
let nextToast = 1;
let loading: Promise<void> | null = null;

export const useSettings = create<SettingsState>((set, get) => ({
  ...initialSettings,
  load: c => {
    if (get().loaded) return Promise.resolve();
    loading ??= c.call("settings.get", {})
      .then(v => set({ values: { ...v, ...get().values }, loaded: true }))
      .catch(() => {})
      .finally(() => { loading = null; });
    return loading;
  },
  set: async (c, key, value, confirmed = false) => {
    const before = get().values[key];
    if (widens(key, before, value) && !confirmed) throw new Error(`Widening ${key} needs Nate's confirmation.`);
    set({ values: { ...get().values, [key]: value } });
    try {
      await c.call("settings.set", { key, value });
    } catch (e) {
      set({ values: { ...get().values, [key]: before } });
      throw e;
    }
  },
  apply: e => {
    if (e.type !== "settings.changed") return;
    if (widens(e.key, get().values[e.key], e.value)) { get().toast(IGNORED_WIDENING); return; }
    set({ values: { ...get().values, [e.key]: e.value } });
  },
  refresh: async c => {
    const v = await c.call("settings.get", {});
    for (const [key, value] of Object.entries(v)) {
      if (JSON.stringify(get().values[key]) !== JSON.stringify(value)) get().apply({ type: "settings.changed", key, value });
    }
  },
  toast: text => set({ toasts: [...get().toasts, { id: nextToast++, text }] }),
  dismiss: id => set({ toasts: get().toasts.filter(t => t.id !== id) }),
}));

export function resetSettings() {
  loading = null;
  useSettings.setState({ ...initialSettings });
}

/** Appearance: this computer only. Every change applies at once and is saved. */
interface AppearanceState { a: Appearance; update(p: Partial<Appearance>): void }
export const useAppearance = create<AppearanceState>((set, get) => ({
  a: loadAppearance(),
  update: p => {
    const a = { ...get().a, ...p };
    applyAppearance(a);
    saveAppearance(a);
    set({ a });
  },
}));

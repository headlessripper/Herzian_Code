// One backend setting, from the settings store (loaded once, kept current by settings.changed).
import { useCallback, useEffect } from "react";
import type { SettingValue } from "@/contract/types";
import { useBackend } from "@/rpc/BackendProvider";
import { useSettings } from "@/store/settings";

/** The setter's `confirmed` must be true for a widening value (the caller showed <Confirm>). */
export function useSetting<T extends SettingValue>(key: string, fallback: T): [T, (v: T, confirmed?: boolean) => Promise<void>] {
  const c = useBackend();
  const value = useSettings(s => s.values[key]) as T | undefined;
  useEffect(() => { void useSettings.getState().load(c); }, [c]);
  const set = useCallback((v: T, confirmed?: boolean) => useSettings.getState().set(c, key, v, confirmed), [c, key]);
  return [value ?? fallback, set];
}

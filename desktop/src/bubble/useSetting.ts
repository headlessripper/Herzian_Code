// One setting, read from the backend and kept current by settings.changed. Task 15's settings store supersedes this.
import { useCallback, useEffect, useState } from "react";
import type { SettingValue } from "@/contract/types";
import { useBackend } from "@/rpc/BackendProvider";

export function useSetting<T extends SettingValue>(key: string, fallback: T): [T, (v: T) => Promise<void>] {
  const c = useBackend();
  const [value, setValue] = useState<T>(fallback);
  useEffect(() => {
    let live = true;
    void c.call("settings.get", {}).then(s => { if (live && key in s) setValue(s[key] as T); }).catch(() => {});
    const off = c.onEvent(e => { if (e.type === "settings.changed" && e.key === key) setValue(e.value as T); });
    return () => { live = false; off(); };
  }, [c, key]);
  const set = useCallback(async (v: T) => { setValue(v); await c.call("settings.set", { key, value: v }); }, [c, key]);
  return [value, set];
}

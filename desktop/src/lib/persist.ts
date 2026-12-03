import { useCallback, useEffect, useRef, useState } from "react";

/** What the person left the app as (tabs, filters, drafts, picks) survives a restart: kept on this computer. */
const PREFIX = "alpha-code:";

/** Forget everything kept (tests; a reset). */
export function clearPersisted(): void {
  try {
    for (const k of Object.keys(localStorage)) if (k.startsWith(PREFIX)) localStorage.removeItem(k);
  } catch { /* nothing kept */ }
}

export function readPersisted<T>(key: string, fallback: T): T {
  try {
    const raw = localStorage.getItem(PREFIX + key);
    return raw == null ? fallback : (JSON.parse(raw) as T);
  } catch {
    return fallback;
  }
}

export function writePersisted(key: string, value: unknown): void {
  try {
    if (value === undefined || value === null || value === "") localStorage.removeItem(PREFIX + key);
    else localStorage.setItem(PREFIX + key, JSON.stringify(value));
  } catch { /* storage blocked: this launch only */ }
  try { window.dispatchEvent(new CustomEvent(CHANGED, { detail: { key, value } })); } catch { /* no window */ }
}

/** Fired on every write, so a hook already showing that key (the new-session project, say) follows a write from elsewhere. */
const CHANGED = "alpha-code:persisted";

/** useState that is saved as it changes and read back next time. `valid` drops a stored value that no longer fits. */
export function usePersisted<T>(key: string, initial: T, valid?: (v: T) => boolean): [T, (v: T | ((x: T) => T)) => void] {
  const [v, setV] = useState<T>(() => {
    const got = readPersisted(key, initial);
    return valid && !valid(got) ? initial : got;
  });
  const k = useRef(key);
  useEffect(() => {          // a new key (another session's draft, say) reads its own value
    if (k.current === key) return;
    k.current = key;
    const got = readPersisted(key, initial);
    setV(valid && !valid(got) ? initial : got);
  }, [key]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    const on = (e: Event) => {
      const d = (e as CustomEvent<{ key: string; value: unknown }>).detail;
      if (d?.key === k.current) setV(prev => (Object.is(prev, d.value) ? prev : ((d.value ?? initial) as T)));
    };
    window.addEventListener(CHANGED, on);
    return () => window.removeEventListener(CHANGED, on);
  }, []); // eslint-disable-line react-hooks/exhaustive-deps
  const set = useCallback((x: T | ((y: T) => T)) => {
    setV(prev => {
      const next = typeof x === "function" ? (x as (y: T) => T)(prev) : x;
      writePersisted(k.current, next);
      return next;
    });
  }, []);
  return [v, set];
}

/** Calls `save` once `value` has stopped changing for `ms` (autosave), and not for the first value. */
export function useAutosave<T>(value: T, save: (v: T) => void, ms = 600, enabled = true): void {
  const first = useRef(true);
  const fn = useRef(save);
  fn.current = save;
  const json = JSON.stringify(value);
  useEffect(() => {
    if (first.current) { first.current = false; return; }
    if (!enabled) return;
    const t = setTimeout(() => fn.current(value), ms);
    return () => clearTimeout(t);
  }, [json, ms, enabled]); // eslint-disable-line react-hooks/exhaustive-deps
}

import { useEffect, useState } from "react";
import type { PermissionMode } from "@/contract/types";
import { Icon, type IconName } from "@/lib/icons";

/** How much Alpha may do without asking, best first: Auto is the default. */
export const MODE_INFO: [PermissionMode, string, IconName, string][] = [
  ["auto", "Auto", "sparkles", "Goes ahead on routine work; asks before anything risky or irreversible"],
  ["accept-edits", "Accept edits", "check", "Edits files freely; asks before installs, pushes and commands"],
  ["default", "Ask first", "shield", "Asks before every edit and command"],
  ["plan", "Plan", "eye", "Reads and plans only; changes nothing"],
];

/** One chip that opens the permission modes as a menu. The menu is fixed to the window (cards clip what sits inside
 *  them) and opens upward or downward to stay on screen. */
export function ModeMenu({ mode, onPick, className = "chip on", label = true }: {
  mode: PermissionMode; onPick: (m: PermissionMode) => void; className?: string; label?: boolean;
}) {
  const [at, setAt] = useState<{ left: number; top?: number; bottom?: number } | null>(null);
  const cur = MODE_INFO.find(([m]) => m === mode) ?? MODE_INFO[0];
  useEffect(() => {
    if (!at) return;
    const close = (e: Event) => { if (!(e.target as HTMLElement | null)?.closest?.(".mode-menu")) setAt(null); };
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") { e.preventDefault(); setAt(null); } };
    window.addEventListener("mousedown", close);
    window.addEventListener("keydown", esc, true);
    return () => { window.removeEventListener("mousedown", close); window.removeEventListener("keydown", esc, true); };
  }, [at]);
  const open = (el: HTMLElement) => {
    const r = el.getBoundingClientRect();
    const left = Math.min(r.left, window.innerWidth - 330);
    setAt(r.top > window.innerHeight / 2 ? { left, bottom: window.innerHeight - r.top + 6 } : { left, top: r.bottom + 6 });
  };
  return (
    <span className="mode-menu" style={{ position: "relative" }}>
      <button type="button" className={className} aria-haspopup="menu" aria-expanded={!!at} aria-label={`Permission mode: ${cur[1]}`}
        title={cur[3]} onClick={e => (at ? setAt(null) : open(e.currentTarget))}>
        <Icon name={cur[2]} size={14} />{label && <span className="lbl">{cur[1]}</span>}<Icon name="down" size={12} />
      </button>
      {at && (
        <div className="menu mode-list" role="menu" aria-label="Permission mode" style={{ position: "fixed", ...at }}>
          {MODE_INFO.map(([m, name, icon, what]) => (
            <button key={m} type="button" role="menuitemradio" aria-checked={m === mode} className={m === mode ? "on" : ""}
              onClick={() => { onPick(m); setAt(null); }}>
              <Icon name={icon} size={15} />
              <span className="col" style={{ gap: 1, alignItems: "flex-start", minWidth: 0 }}>
                <b>{name}{m === "auto" && <span className="dim" style={{ fontWeight: 400 }}> · default</span>}</b>
                <span className="dim" style={{ fontSize: 11.5, whiteSpace: "normal", textAlign: "left" }}>{what}</span>
              </span>
              {m === mode && <Icon name="check" size={14} />}
            </button>
          ))}
        </div>
      )}
    </span>
  );
}

import { useEffect, useRef, useState } from "react";
import type { VoiceInfo } from "@/contract/types";
import { Icon } from "@/lib/icons";

/** The voice menu in voice mode: a pill that opens a themed list of OpenVox's voices, grouped by accent, each with
 *  a quick listen. Arrow keys move, Enter picks, Esc closes the list (not voice mode). */
export function VoicePicker({ voices, value, onPick, onHear }: {
  voices: VoiceInfo[]; value: string; onPick: (id: string) => void; onHear: (id: string) => void;
}) {
  const [open, setOpen] = useState(false);
  const [at, setAt] = useState(0);
  const root = useRef<HTMLDivElement>(null);
  const list = useRef<HTMLDivElement>(null);
  const cur = voices.find(v => v.id === value) ?? voices[0];
  const groups = [...new Set(voices.map(v => v.accent || "Other"))].map(a => [a, voices.filter(v => (v.accent || "Other") === a)] as const);
  const flat = groups.flatMap(([, vs]) => vs);

  useEffect(() => {
    if (!open) return;
    setAt(Math.max(0, flat.findIndex(v => v.id === value)));
    const away = (e: MouseEvent) => { if (!root.current?.contains(e.target as Node)) setOpen(false); };
    document.addEventListener("mousedown", away);
    return () => document.removeEventListener("mousedown", away);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);
  useEffect(() => {
    if (open) list.current?.querySelector<HTMLElement>(`[data-i="${at}"]`)?.scrollIntoView({ block: "nearest" });
  }, [open, at]);

  const choose = (id: string) => { setOpen(false); if (id !== value) onPick(id); };
  const live = useRef({ at, flat, choose });
  live.current = { at, flat, choose };
  // While the list is open it owns the keyboard, wherever focus is: voice mode's own keys (Space, Enter, Esc) wait.
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (!["ArrowDown", "ArrowUp", "Enter", "Escape", "Home", "End", " "].includes(e.key)) return;
      e.preventDefault();
      e.stopImmediatePropagation();
      const { at: i, flat: f, choose: pick } = live.current;
      if (e.key === "Escape") setOpen(false);
      else if (e.key === "ArrowDown") setAt(Math.min(f.length - 1, i + 1));
      else if (e.key === "ArrowUp") setAt(Math.max(0, i - 1));
      else if (e.key === "Home") setAt(0);
      else if (e.key === "End") setAt(f.length - 1);
      else if (f[i]) pick(f[i].id);
    };
    window.addEventListener("keydown", onKey, true);
    return () => window.removeEventListener("keydown", onKey, true);
  }, [open]);
  const onKey = (e: React.KeyboardEvent) => {                // closed: the focused pill opens it
    if (open || !["ArrowDown", "ArrowUp", "Enter", " "].includes(e.key)) return;
    e.preventDefault();
    e.stopPropagation();
    setOpen(true);
  };

  if (!cur) return null;
  return (
    <div className="vp" ref={root} onKeyDown={onKey}>
      <button type="button" className={open ? "vp-pill on" : "vp-pill"} aria-haspopup="listbox" aria-expanded={open}
        aria-label={`Voice: ${cur.name}`} title="Alpha's voice" onClick={() => setOpen(o => !o)}>
        <span className="vp-av" aria-hidden>{cur.name.slice(0, 1)}</span>
        <span className="vp-name">{cur.name}</span>
        <Icon name="down" size={13} className="vp-chev" />
      </button>
      {open && (
        <div className="vp-menu" role="listbox" aria-label="Voices" ref={list} aria-activedescendant={flat[at] ? `vp-${flat[at].id}` : undefined}>
          {groups.map(([accent, vs]) => (
            <div key={accent} className="vp-group" role="group" aria-label={accent}>
              <div className="vp-gh">{accent}</div>
              {vs.map(v => {
                const i = flat.indexOf(v);
                return (
                  <div key={v.id} id={`vp-${v.id}`} data-i={i} role="option" aria-selected={v.id === value}
                    className={`vp-opt${i === at ? " at" : ""}${v.id === value ? " sel" : ""}`}
                    onMouseEnter={() => setAt(i)} onClick={() => choose(v.id)}>
                    <span className="vp-av" aria-hidden>{v.name.slice(0, 1)}</span>
                    <span className="vp-t"><b>{v.name}</b><span>{v.gender}</span></span>
                    <button type="button" className="vp-hear" aria-label={`Hear ${v.name}`} title="Hear this voice"
                      onClick={e => { e.stopPropagation(); onHear(v.id); }}><Icon name="play" size={12} /></button>
                    {v.id === value ? <Icon name="check" size={14} className="vp-ok" /> : <span className="vp-ok" />}
                  </div>
                );
              })}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

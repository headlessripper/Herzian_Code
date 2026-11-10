import { useEffect, useRef, type ReactNode } from "react";
import { useUi } from "@/store/ui";

/** The one confirm dialog. Every action that widens access, spends, pushes or deletes goes through it. */
export function Confirm({ title, body, confirmLabel, danger, onConfirm, onCancel, children }: {
  title: string; body?: ReactNode; confirmLabel: string; danger?: boolean;
  onConfirm: () => void; onCancel: () => void; children?: ReactNode;
}) {
  const cancelRef = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    useUi.setState(s => ({ modals: s.modals + 1 }));
    return () => useUi.setState(s => ({ modals: Math.max(0, s.modals - 1) }));
  }, []);
  useEffect(() => {
    cancelRef.current?.focus();
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") { e.stopPropagation(); onCancel(); } };
    window.addEventListener("keydown", onKey, true);
    return () => window.removeEventListener("keydown", onKey, true);
  }, [onCancel]);
  return (
    <>
      <div className="scrim confirm-scrim" onClick={onCancel} aria-hidden />
      <div className="confirm" role="dialog" aria-modal="true" aria-label={title}>
        <h3>{title}</h3>
        {body && <div className="confirm-body">{body}</div>}
        {children}
        <div className="row" style={{ justifyContent: "flex-end", marginTop: 18 }}>
          <button ref={cancelRef} type="button" className="btn ghost" onClick={onCancel}>Cancel</button>
          <button type="button" className={danger ? "btn danger" : "btn pri"} onClick={onConfirm}>{confirmLabel}</button>
        </div>
      </div>
    </>
  );
}

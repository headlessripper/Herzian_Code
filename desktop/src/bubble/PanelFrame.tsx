import { useEffect, type ReactNode } from "react";
import { motion } from "framer-motion";
import { Icon, type IconName } from "@/lib/icons";

/* A bubble panel (Bubble.dc.html `.fp`): beside the bubble, on the side away from its edge. From Reclip's
 * PanelFrame, without the phone sheet. Escape puts it away. */
export function PanelFrame({ label, icon, color, meta, side, top, onClose, children }: {
  label: string; icon: IconName; color: string; meta?: ReactNode; side: "left" | "right"; top: number; onClose: () => void; children: ReactNode;
}) {
  useEffect(() => {
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); };
    window.addEventListener("keydown", esc);
    return () => window.removeEventListener("keydown", esc);
  }, [onClose]);
  return (
    <motion.aside role="dialog" aria-label={label} className="fp bubble-panel"
      initial={{ opacity: 0, x: side === "right" ? 24 : -24, scale: 0.96 }}
      animate={{ opacity: 1, x: 0, scale: 1 }}
      exit={{ opacity: 0, x: side === "right" ? 24 : -24, scale: 0.96 }}
      transition={{ type: "spring", stiffness: 420, damping: 34 }}
      style={{ position: "fixed", top, [side]: 92, transformOrigin: side === "right" ? "right center" : "left center" }}>
      <div className="fp-h">
        <span className="ic" style={{ color }}><Icon name={icon} size={16} /></span><b>{label}</b>
        <span style={{ marginLeft: "auto" }} className="muted">{meta}</span>
        <button type="button" className="ib" aria-label={`Close ${label}`} onClick={onClose}><Icon name="x" size={14} /></button>
      </div>
      <div className="fp-b">{children}</div>
    </motion.aside>
  );
}

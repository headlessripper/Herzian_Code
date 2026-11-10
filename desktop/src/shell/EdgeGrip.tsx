import { Icon } from "@/lib/icons";
import { useUi, type Collapsible } from "@/store/ui";

/**
 * A thin handle on a side panel's inner edge that folds it. Shows on hover; the panel's own header button and the
 * keyboard (Ctrl B, Ctrl Shift B) do the same, so it stays out of the accessibility tree.
 */
export function EdgeGrip({ panel, edge }: { panel: Collapsible; edge: "left" | "right" }) {
  const toggle = useUi(s => s.toggle);
  const icon = edge === "right" ? "left" : "right";
  return (
    <button type="button" className={`edge-grip ${edge}`} data-panel={panel} aria-hidden tabIndex={-1} title="Fold"
      onClick={() => toggle(panel, true)}><Icon name={icon} size={12} /></button>
  );
}

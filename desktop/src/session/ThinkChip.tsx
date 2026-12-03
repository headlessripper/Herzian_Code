import { useEffect } from "react";
import { Icon } from "@/lib/icons";
import { useBackend } from "@/rpc/BackendProvider";
import { useSettings } from "@/store/settings";

/** Let the model think before it answers. Off by default: thinking is slower and spends tokens, and a small local
 *  model can use its whole reply on it. When on, each reply shows its thought process, folded. */
export function ThinkChip() {
  const c = useBackend();
  const on = useSettings(s => s.values["code.thinking"] === true);
  const loaded = useSettings(s => s.loaded);
  useEffect(() => { if (!loaded) void useSettings.getState().load(c).catch(() => {}); }, [c, loaded]);
  return (
    <button type="button" className={on ? "chip on" : "chip"} aria-pressed={on} aria-label="Think before answering"
      title={on ? "Thinking is on: the model reasons first; open “Thought process” on a reply to read it"
        : "Let the model think before it answers (slower, often better on hard questions)"}
      onClick={() => void useSettings.getState().set(c, "code.thinking", !on).catch(() => {})}>
      <Icon name="brain" size={14} /><span className="lbl">Think</span>
    </button>
  );
}

import { useEffect } from "react";
import { env } from "@/lib/env";
import { Icon } from "@/lib/icons";
import { useSettings, type Toast } from "@/store/settings";

function One({ t }: { t: Toast }) {
  const dismiss = useSettings(s => s.dismiss);
  useEffect(() => { const h = setTimeout(() => dismiss(t.id), env.TOAST_MS); return () => clearTimeout(h); }, [t.id, dismiss]);
  return (
    <div className="toast" role="status">
      <Icon name="shield" size={15} /> <span>{t.text}</span>
      <button type="button" className="ib sm" aria-label="Dismiss" onClick={() => dismiss(t.id)}><Icon name="x" size={14} /></button>
    </div>
  );
}

/** Short notes the app owes Nate, such as a permission change it refused. */
export function Toasts() {
  const toasts = useSettings(s => s.toasts);
  if (!toasts.length) return null;
  return <div className="toasts">{toasts.map(t => <One key={t.id} t={t} />)}</div>;
}

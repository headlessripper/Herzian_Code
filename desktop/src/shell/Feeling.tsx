import { useEffect, useState } from "react";
import { useBackend } from "@/rpc/BackendProvider";

interface Felt { feeling: string | null; valence: number | null; arousal: number | null; working: boolean }

/** "pos" / "neg" / "neu" from valence, as the chip's tone. */
export const tone = (v: number | null | undefined) => (v == null ? "neu" : v > 0.15 ? "pos" : v < -0.15 ? "neg" : "neu");

/** Alpha's one feeling (Core's affect), in the session top bar. It moves live while this session's job runs. */
export function Feeling({ sessionId }: { sessionId: string }) {
  const c = useBackend();
  const [f, setF] = useState<Felt | null>(null);

  useEffect(() => {
    let live = true;
    c.call("alpha.mind", {}).then(m => {
      if (live && m.ready) setF(prev => prev ?? { feeling: m.feeling ?? null, valence: m.valence ?? null, arousal: m.arousal ?? null, working: false });
    }).catch(() => { /* an older sidecar has no mind readout */ });
    const off = c.onEvent(e => {
      if (e.type !== "alpha.mind" || e.sessionId !== sessionId) return;
      setF({ feeling: e.feeling, valence: e.valence ?? null, arousal: e.arousal ?? null, working: e.outcome === "working" });
    });
    return () => { live = false; off(); };
  }, [c, sessionId]);

  if (!f?.feeling) return null;
  const pct = (x: number | null) => (x == null ? "" : `${Math.round(x * 100)}`);
  const title = `Alpha's feeling${f.valence != null ? ` · valence ${f.valence >= 0 ? "+" : ""}${f.valence.toFixed(2)}` : ""}` +
    `${f.arousal != null ? ` · arousal ${f.arousal.toFixed(2)}` : ""}${f.working ? " · moving with this job" : ""}`;
  return (
    <span className="pill feel" role="status" aria-label={`Alpha feels ${f.feeling}`} title={title}
      data-tone={tone(f.valence)} data-working={f.working || undefined}>
      <span className="feel-dot" style={{ opacity: f.arousal == null ? 0.7 : 0.35 + 0.65 * f.arousal }} aria-hidden="true" />
      {f.feeling}
      {f.arousal != null && <span className="dim mono" style={{ fontSize: 11 }}>{pct(f.arousal)}</span>}
    </span>
  );
}

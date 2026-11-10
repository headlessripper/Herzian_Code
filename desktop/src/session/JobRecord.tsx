import type { RecordEntry, RecordKind, RecordStatus } from "@/contract/types";
import { Icon } from "@/lib/icons";

const GROUPS: [RecordKind, string][] = [
  ["constraint", "Constraints"], ["decision", "Decisions"], ["failure", "Failures"], ["procedure", "Procedures"], ["investigation", "Investigations"],
];
export const STATUS_TAG: Record<RecordStatus, string> = { reliable: "l", confirmed: "l", unverified: "g", outdated: "a", contradicted: "r" };

/** The job record: what Alpha holds about this job, outside the transcript. */
export function JobRecord({ record, onClose }: { record: RecordEntry[]; onClose: () => void }) {
  return (
    <aside className="record-drawer" aria-label="Job record">
      <div className="row" style={{ justifyContent: "space-between" }}>
        <b style={{ fontSize: 15, fontWeight: 600 }}>Job record</b>
        <button type="button" className="ib sm" aria-label="Close job record" onClick={onClose}><Icon name="x" size={14} /></button>
      </div>
      <div className="muted" style={{ fontSize: 12.5 }}>Alpha rebuilds its context from this every step. The transcript is not its memory.</div>
      {GROUPS.map(([kind, label]) => {
        const rows = record.filter(r => r.kind === kind);
        if (!rows.length) return null;
        return (
          <section key={kind} aria-label={label} className="col" style={{ gap: 6 }}>
            <div className="label">{label}</div>
            {rows.map(r => (
              <div key={r.id} className="rec">
                <div>{r.text}</div>
                <div className="row" style={{ gap: 6 }}>
                  <span className="mono dim" style={{ fontSize: 11 }}>{r.by} &middot; step {r.step}</span>
                  {r.pinned && <span className="tag v">pinned</span>}
                  <span className={`tag ${STATUS_TAG[r.status]}`} style={{ marginLeft: "auto" }}>{r.status}</span>
                </div>
              </div>
            ))}
          </section>
        );
      })}
    </aside>
  );
}

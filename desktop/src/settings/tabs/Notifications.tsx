import { HerzianMark } from "@/lib/mark";
import { Rows, Sec } from "../Rows";

/** SettingsNotifications.dc.html. */
export function NotificationsTab() {
  return (
    <>
      <Sec title="Tell me when"><Rows tab="notifications" section="Tell me when" /></Sec>
      <Sec title="How">
        <Rows tab="notifications" section="How" custom={{
          "notify.quietHours": ({ def, value, change }) => {
            const v = Array.isArray(value) && value.length === 2 ? value : ["23:00", "07:00"];
            const at = (i: number) => (e: React.FocusEvent<HTMLInputElement>) => { if (e.target.value !== v[i]) change(i ? [v[0], e.target.value] : [e.target.value, v[1]]); };
            return (
              <div className="row">
                <input className="field" aria-label={`${def.label} from`} defaultValue={v[0]} style={{ width: 70 }} onBlur={at(0)} />
                <span className="muted">to</span>
                <input className="field" aria-label={`${def.label} to`} defaultValue={v[1]} style={{ width: 70 }} onBlur={at(1)} />
              </div>
            );
          },
        }} />
      </Sec>
      <Sec title="Preview">
        <div className="card" style={{ padding: "12px 14px", display: "flex", gap: 12, alignItems: "flex-start", maxWidth: 440 }}>
          <span className="logo" style={{ width: 28, height: 28, fontSize: 19, borderRadius: 8, flex: "none" }}><HerzianMark /></span>
          <div className="col" style={{ gap: 3 }}>
            <b style={{ fontSize: 13.5, fontWeight: 600 }}>Alpha finished: CSV importer</b>
            <span className="muted" style={{ fontSize: 12.5 }}>All 3 checks pass. 2 files changed. Put on the ground?</span>
          </div>
        </div>
      </Sec>
    </>
  );
}

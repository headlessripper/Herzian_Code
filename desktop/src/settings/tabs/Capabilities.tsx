import { Icon, type IconName } from "@/lib/icons";
import { useBackend } from "@/rpc/BackendProvider";
import { useSettings } from "@/store/settings";
import { Rows, Sec, Switch, TextField } from "../Rows";
import { SETTING } from "../schema";
import { WinPermissions } from "../WinPermissions";

const ICON: Record<string, IconName> = {
  "capabilities.browser": "globe", "bridge.screenshots": "camera", "bridge.readHardware": "cpu", "bridge.keepAwake": "coffee",
  "capabilities.systemSettings": "settings", "capabilities.downloads": "download", "capabilities.computerUse": "monitor",
  "capabilities.internetInFiles": "file", "capabilities.downloadSites": "globe", "capabilities.specialists": "workflow",
  "capabilities.forge": "hammer", "capabilities.webLearning": "book", "capabilities.sleep": "moon",
};
const icons = Object.fromEntries(Object.entries(ICON).map(([k, n]) => [k,
  <span key={k} className="ic cap-ic"><Icon name={n} size={16} /></span>]));

/** SettingsCapabilities.dc.html: learning can narrow these, never widen them. */
export function CapabilitiesTab() {
  return (
    <>
      <WinPermissions />
      <Sec title="Hands"><Rows tab="capabilities" section="Hands" icons={icons} /></Sec>
      <Sec title="Files and computer use"><Rows tab="capabilities" section="Files and computer use" icons={icons} /></Sec>
      <Sec title="Mind">
        <Rows tab="capabilities" section="Mind" icons={icons} custom={{
          "capabilities.specialists": ({ def, value, change }) => (
            <div className="row">
              <MaxSpecialists />
              <Switch label={def.label} on={value === true} onChange={change} />
            </div>
          ),
        }} />
      </Sec>
    </>
  );
}

function MaxSpecialists() {
  const c = useBackend();
  const value = useSettings(s => s.values["capabilities.maxSpecialists"]);
  return (
    <TextField def={{ ...SETTING["capabilities.specialists"], label: "Max specialists" }} value={String(value ?? "")} width={54}
      onChange={v => { const n = Number(v); if (Number.isInteger(n) && n > 0) void useSettings.getState().set(c, "capabilities.maxSpecialists", n); }} />
  );
}

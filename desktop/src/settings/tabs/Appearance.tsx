import { THEMES, type Appearance, type ThemeName } from "@/lib/theme";
import { useAppearance } from "@/store/settings";
import { Seg, SettingRow, Sec, Switch } from "../Rows";
import { SETTING, type SettingDef } from "../schema";

const THEME_COPY: Record<ThemeName, [string, string]> = {
  ember: ["Ember", "gold to coral; teal mind"], aretlyx: ["Aretlyx", "violet to cyan, the sibling app"],
  tide: ["Tide", "teal to blue"], paper: ["Paper", "light, warm"],
};

/** A miniature of the app, drawn in the theme it previews. */
function Mini({ theme }: { theme: ThemeName }) {
  return (
    <div className={`t-${theme} theme-mini`}>
      <div className="theme-mini-rail"><span style={{ background: "var(--grad)" }} /><span style={{ background: "var(--rail-on)" }} /><span className="sm" /></div>
      <div className="theme-mini-body">
        <div style={{ height: 30, borderRadius: 7, background: "var(--hero)", border: "1px solid var(--hero-line)" }} />
        <div style={{ height: 8, width: "70%", borderRadius: 3, background: "var(--line-3)" }} />
        <div style={{ display: "flex", gap: 5 }}>
          <span style={{ height: 14, width: 30, borderRadius: 4, background: "var(--acc-bg)" }} />
          <span style={{ height: 14, width: 22, borderRadius: 4, background: "var(--mind)" }} />
          <span style={{ marginLeft: "auto", height: 14, width: 36, borderRadius: 5, background: "var(--grad)" }} />
        </div>
      </div>
    </div>
  );
}

/** SettingsAppearance.dc.html. Stored on this computer; every change applies at once. */
export function AppearanceTab() {
  const a = useAppearance(s => s.a);
  const update = useAppearance(s => s.update);
  const lastDark: ThemeName = a.theme === "system" || a.theme === "paper" ? "ember" : a.theme;
  // Each local row reads and writes one Appearance field.
  const bind: Record<string, [string | boolean, (v: string | boolean) => Partial<Appearance>]> = {
    "appearance.matchSystem": [a.theme === "system", v => ({ theme: v ? "system" : lastDark })],
    "appearance.density": [a.density, v => ({ density: v as Appearance["density"] })],
    "appearance.textSize": [String(Math.round(a.fontScale * 14)), v => ({ fontScale: Number(v) / 14 })],
    "appearance.dock": [a.dock, v => ({ dock: v as Appearance["dock"] })],
    "appearance.monoFont": [a.monoFont, v => ({ monoFont: String(v) })],
    "appearance.reduceMotion": [a.motion === "reduced", v => ({ motion: v ? "reduced" : "full" })],
    "appearance.bubble": [a.bubble, v => ({ bubble: Boolean(v) })],
    "appearance.bubbleRing": [a.bubbleRing, v => ({ bubbleRing: v as Appearance["bubbleRing"] })],
    "appearance.bubbleSize": [String(a.bubbleSize), v => ({ bubbleSize: Number(v) })],
    "appearance.bubbleEdge": [a.bubbleEdge, v => ({ bubbleEdge: v as Appearance["bubbleEdge"] })],
  };
  const row = (key: string) => {
    const def: SettingDef = SETTING[key];
    const [value, to] = bind[key];
    const change = (v: string | boolean) => update(to(v));
    const control = def.type === "switch" ? <Switch label={def.label} on={value === true} onChange={change} />
      : def.type === "seg" ? <Seg def={def} value={value} onChange={change} /> : undefined;
    return <SettingRow key={key} def={def} value={value} onChange={v => change(v as string)} control={control} />;
  };

  return (
    <>
      <section className="sec" aria-label="Theme">
        <span className="h2" style={{ fontSize: 15 }}>Theme</span>
        <div className="theme-grid">
          {THEMES.map(t => {
            const on = a.theme === t;
            const [name, sub] = THEME_COPY[t];
            return (
              <button key={t} type="button" className="theme-card" aria-pressed={on} aria-label={`${name}: ${sub}`} onClick={() => update({ theme: t })}>
                <div className={on ? "theme-frame on" : "theme-frame"}><Mini theme={t} /></div>
                <div className="row"><b style={{ fontWeight: 600, fontSize: 13.5 }}>{name}</b>{on && <span className="tag v" style={{ marginLeft: "auto" }}>on</span>}</div>
                <span className="muted" style={{ fontSize: 12, marginTop: -6 }}>{sub}</span>
              </button>
            );
          })}
        </div>
        {row("appearance.matchSystem")}
      </section>
      <Sec title="Layout">{["appearance.density", "appearance.textSize", "appearance.dock", "appearance.monoFont"].map(row)}</Sec>
      <Sec title="Motion and bubble">{["appearance.reduceMotion", "appearance.bubble", "appearance.bubbleRing", "appearance.bubbleSize", "appearance.bubbleEdge"].map(row)}</Sec>
    </>
  );
}

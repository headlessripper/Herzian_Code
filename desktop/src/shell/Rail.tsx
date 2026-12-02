import { HerzianMark } from "@/lib/mark";
import { useProfile } from "@/store/profile";
import { useEffect, useState } from "react";
import { Icon, type IconName } from "@/lib/icons";
import { useBackend } from "@/rpc/BackendProvider";
import { useSessions } from "@/store/sessions";
import { routeSessionId, useUi, type BubblePanel, type Route } from "@/store/ui";

type Item = { key: string; label: string; icon: IconName };
const TOP: Item[] = [
  { key: "code", label: "Code", icon: "terminal" },
  { key: "agents", label: "Agents", icon: "workflow" },
  { key: "memory", label: "Memory", icon: "brain" },
  { key: "tools", label: "Tools", icon: "wrench" },
  { key: "models", label: "Models", icon: "box" },
];
const PC: { key: BubblePanel; label: string; icon: IconName }[] = [
  { key: "pc", label: "This PC", icon: "monitor" },
  { key: "bridge", label: "Bridge", icon: "cpu" },
];

export function Rail() {
  const me = useProfile(s => s.p);
  const route = useUi(s => s.route);
  const ui = useUi();
  const list = useSessions(s => s.list);
  const open = useSessions(s => s.open);
  const sid = routeSessionId(route) ?? list.find(s => s.status === "running")?.id ?? list[0]?.id ?? null;
  const specialists = sid ? open[sid]?.mission.counts.specialists ?? 0 : 0;
  const c = useBackend();
  const [review, setReview] = useState(false);
  // The Tools pip: a trial tool is waiting for Nate's review (reloaded on every route change, so a review clears it).
  useEffect(() => {
    void c.call("tools.list", {}).then(ts => setReview(ts.some(t => t.kind === "trial" && ["proposed", "tested", "judged"].includes(t.stage)))).catch(() => {});
  }, [c, route.view]);
  const active = route.view === "session" || route.view === "new" ? "code" : route.view;

  const goTo = (key: string) => {
    if (key === "code") {
      ui.go(sid ? { view: "session", id: sid } : { view: "new" });
    } else {
      // Memory, Tools and Models are Alpha's own (no job needed); Agents shows who is out on a job, or that none is.
      ui.go({ view: key, sessionId: sid ?? "" } as Route);
    }
  };

  return (
    <nav className="rail" aria-label="Herzian Code">
      <button type="button" className="logo" aria-label="New session" onClick={() => ui.go({ view: "new" })}><HerzianMark /></button>
      {TOP.map(it => (
        <button key={it.key} type="button" className={active === it.key ? "rt on" : "rt"} aria-current={active === it.key ? "page" : undefined}
          aria-label={it.label} onClick={() => goTo(it.key)}>
          {((it.key === "agents" && specialists > 0) || (it.key === "tools" && review)) && <span className="pip" />}
          <Icon name={it.icon} size={20} />{it.label}
        </button>
      ))}
      <div className="rdiv" />
      {PC.map(it => (
        <button key={it.key} type="button" className={ui.panel === it.key ? "rt on" : "rt"} aria-label={it.label}
          onClick={() => ui.set({ panel: ui.panel === it.key ? null : it.key })}>
          <Icon name={it.icon} size={20} />{it.label}
        </button>
      ))}
      <div className="grow" />
      <button type="button" className="rbtn" aria-label="Help" onClick={() => ui.set({ overlay: "help" })}><Icon name="help" size={20} /></button>
      <button type="button" className={ui.settingsTab ? "rbtn on" : "rbtn"} aria-label="Settings" onClick={() => ui.set({ settingsTab: "code" })}><Icon name="settings" size={20} /></button>
      <button type="button" className="me" aria-label={`You: ${me?.name ?? ""}`} title={me?.name}
        style={me?.color ? { background: me.color } : undefined} onClick={() => ui.set({ settingsTab: "profile" })}>{me?.initials ?? ""}</button>
    </nav>
  );
}

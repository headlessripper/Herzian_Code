import { useTick } from "@/lib/refresh";
import { usePersisted } from "@/lib/persist";
import { useEffect, useState } from "react";
import type { CortexRef, PermissionMode, SessionStatus, SessionSummary } from "@/contract/types";
import { env } from "@/lib/env";
import { Icon } from "@/lib/icons";
import { addProjectFolder, foldersList } from "@/native/folders";
import { useBackend } from "@/rpc/BackendProvider";
import { useSettings } from "@/store/settings";
import { MODES } from "@/session/Composer";
import { ModeMenu } from "@/session/ModeMenu";
import { Composer } from "@/session/Composer";
import { useSessions } from "@/store/sessions";
import { useUi } from "@/store/ui";

const DOT: Record<SessionStatus, string> = { running: "run", waiting: "wait", review: "wait", done: "done", failed: "fail", idle: "" };
const TINTS = ["var(--acc)", "var(--mind)", "var(--read)", "var(--good)"];
type Filter = "all" | "waiting" | "suggests";

export function greeting(hour: number) {
  return hour < 5 ? "Good evening" : hour < 12 ? "Good morning" : hour < 18 ? "Good afternoon" : "Good evening";
}

/** "step 41 of 200" -> 21 (percent), else null. */
function progress(detail?: string) {
  const m = detail?.match(/step (\d+) of (\d+)/);
  return m ? Math.round((Number(m[1]) / Number(m[2])) * 100) : null;
}

const base = (p: string) => p.split(/[\\/]/).filter(Boolean).pop() ?? p;
const key = (p: string) => p.replace(/[\\/]+$/, "").replace(/\\/g, "/").toLowerCase();

/** Projects: those with sessions, most used first, then the This PC folders that have none yet. Each keeps its
 *  full path (what a session starts in) and shows its folder name. */
export function projectsOf(list: SessionSummary[], folders: string[] = []) {
  const n = new Map<string, { path: string; count: number }>();
  for (const s of list) {
    if (s.archived) continue;
    const k = key(s.project);
    n.set(k, { path: n.get(k)?.path ?? s.project, count: (n.get(k)?.count ?? 0) + 1 });
  }
  const used = [...n.values()].sort((a, b) => b.count - a.count);
  const fresh = folders.filter(f => !n.has(key(f)) && (n.set(key(f), { path: f, count: 0 }), true)).map(path => ({ path, count: 0 }));
  return [...used, ...fresh].map(p => ({ ...p, name: base(p.path) }));
}

/** The new-session screen (Empty.dc.html): hero with the objective composer, projects on this PC, recent sessions. */
export function NewSession() {
  const c = useBackend();
  const list = useSessions(s => s.list);
  const proposals = useSessions(s => s.proposals);
  const go = useUi(s => s.go);
  const setUi = useUi(s => s.set);
  const [cortexes, setCortexes] = useState<CortexRef[]>([]);
  const [folders, setFolders] = useState<string[]>([]);
  const projects = projectsOf(list, folders);
  const [project, setProject] = usePersisted<string | null>("new.project", null);
  // The defaults Nate set in Settings, until he picks something else here.
  const defaults = useSettings(s => s.values);
  const [picked, setMode] = usePersisted<PermissionMode | null>("new.mode", null);
  const mode = picked ?? (MODES.some(([m]) => m === defaults["code.permissionMode"]) ? defaults["code.permissionMode"] as PermissionMode : "auto");
  // Menus open at the chip, fixed to the window: the hero card clips anything positioned inside it.
  type At = { left: number; top: number } | null;
  const [projectMenu, setProjectMenuAt] = useState<At>(null);
  const below = (el: HTMLElement) => { const r = el.getBoundingClientRect(); return { left: r.left, top: r.bottom + 6 }; };
  const setProjectMenu = (v: boolean) => setProjectMenuAt(v ? projectMenu : null);
  const [filter, setFilter] = useState<Filter>("all");
  const chosen = project ?? "";      // no folder unless one is picked: a conversation needs none
  const chosenName = chosen ? base(chosen) : "";
  const usable = cortexes.filter(x => x.available !== false);
  const cortex = usable.find(x => x.id === defaults["code.defaultCortex"]) ?? usable[0];
  // What Alpha remembers for the chosen project; Nate can drop one before starting.
  const [remembered, setRemembered] = useState<{ project: string; list: string[] } | null>(null);
  // Only the chosen project's own constraints count, never a slower answer for the project picked before.
  const constraints = remembered?.project === chosen ? remembered.list : [];
  const setConstraints = (f: (cs: string[]) => string[]) => setRemembered(r => (r ? { ...r, list: f(r.list) } : r));

  const tick = useTick();
  useEffect(() => { void c.call("cortex.list", {}).then(setCortexes).catch(() => setCortexes([])); }, [c, tick]);
  useEffect(() => { void useSettings.getState().load(c); }, [c]);
  const panel = useUi(s => s.panel);
  useEffect(() => { foldersList().then(f => setFolders(f.map(x => x.path))).catch(() => setFolders([])); }, [panel, tick]);
  useEffect(() => {
    if (!chosen) return;
    let live = true;
    void c.call("project.constraints", { project: chosen }).then(list => { if (live) setRemembered({ project: chosen, list }); }).catch(() => { if (live) setRemembered(null); });
    return () => { live = false; };
  }, [c, chosen]);

  // Pick a folder with the OS dialog and make it this session's project, in one step.
  const [folderErr, setFolderErr] = useState<string | null>(null);
  const addFolder = async (): Promise<string | null> => {
    setFolderErr(null);
    try {
      const p = await addProjectFolder();
      if (p) { setProject(p); setFolders(f => (f.some(x => key(x) === key(p)) ? f : [...f, p])); }
      return p;
    } catch (e) {
      setFolderErr(`Could not add that folder: ${e instanceof Error ? e.message : String(e)}`);
      return null;
    }
  };

  // Why Start cannot run yet, if it cannot. With no project yet, Start asks for a folder first.
  const blocked = !cortex ? "No cortex is reachable: load a model in Models, or switch to another cortex" : null;
  const start = async (objective: string, attachments: string[] = []) => {
    if (blocked) throw new Error(blocked);
    const project = chosen;            // "" = no folder: the backend gives the conversation a scratch folder
    const { id } = await c.call("session.create", { objective, project, cortexId: cortex.id, mode, ...(constraints.length ? { constraints } : {}), ...(attachments.length ? { attachments } : {}) });
    go({ view: "session", id });
  };

  const accept = async (id: string) => {
    const { sessionId } = await c.call("proposal.accept", { id });
    go({ view: "session", id: sessionId });
  };

  const chips = (
    <>
      <span style={{ position: "relative" }}>
        <button type="button" className="chip on" aria-label={`Choose project: ${chosenName || "none"}`} aria-expanded={!!projectMenu} onClick={e => setProjectMenuAt(projectMenu ? null : below(e.currentTarget))}>
          <Icon name="folder" size={14} /> {chosenName || "No folder"} <Icon name="down" size={12} />
        </button>
        {projectMenu && (
          <div className="menu" role="menu" style={projectMenu}>
            <button type="button" role="menuitem" onClick={() => { setProject(""); setProjectMenu(false); }}><Icon name="chat" size={14} /> No folder (just chat)</button>
            {projects.map(p => (
              <button key={p.path} type="button" role="menuitem" title={p.path} onClick={() => { setProject(p.path); setProjectMenu(false); }}><Icon name="folder" size={14} /> {p.name}</button>
            ))}
            <button type="button" role="menuitem" onClick={() => { setProjectMenu(false); void addFolder(); }}><Icon name="plus" size={14} /> Add a folder…</button>
            <button type="button" role="menuitem" onClick={() => { setProjectMenu(false); setUi({ panel: "pc" }); }}><Icon name="github" size={14} /> Clone from GitHub…</button>
          </div>
        )}
      </span>
      <ModeMenu mode={mode} className="chip" onPick={setMode} />
      <span className="chip"><Icon name="check" size={14} /> Done when: tests pass</span>
    </>
  );

  const live = list.filter(s => !s.archived);
  const recent = filter === "waiting" ? live.filter(s => s.status === "waiting" || s.status === "review") : live;

  return (
    <main className="col" style={{ height: "100%" }}>
      <header className="top">
        <button type="button" className="search" style={{ cursor: "text" }} onClick={() => (document.querySelector("input[aria-label='Find a session']") as HTMLInputElement | null)?.focus()}>
          <Icon name="search" size={16} /> Search sessions<span className="kbd">Ctrl K</span>
        </button>
        <div className="grow" />
        {cortex ? (
          <button type="button" className="pill" aria-label="Switch cortex" onClick={() => setUi({ overlay: "cortex" })}>
            <span className="c"><Icon name="zap" size={15} /></span>{cortex.label}<span className="dim">{cortex.where}</span>
          </button>
        ) : (
          <>
            <button type="button" className="pill" aria-label="Switch cortex" onClick={() => setUi({ overlay: "cortex" })}>
              <span className="c"><Icon name="zap" size={15} /></span>No cortex<span className="dim">switch</span>
            </button>
            <button type="button" className="btn pri" onClick={() => go({ view: "models", sessionId: "" })}><Icon name="play" size={15} /> Load a model</button>
          </>
        )}
        <button type="button" className="btn pri" onClick={() => setUi({ settingsTab: "appearance" })}><Icon name="palette" size={15} /> Themes</button>
      </header>
      <div className="col home-scroll" style={{ flex: 1, minHeight: 0, padding: "26px 32px", gap: 26, overflow: "auto" }}>
        <section className="hero">
          <div className="hero-l">
            <div className="col" style={{ gap: 8 }}>
              <span className="muted" style={{ fontSize: 14 }}>{greeting(new Date().getHours())}, {env.USER_NAME}</span>
              <h1>What should I work on?</h1>
            </div>
            <Composer variant="new" mode={mode} chips={chips} onSubmit={(t, files) => start(t, files)} blocked={blocked}
              blockedAction={!cortex ? <button type="button" className="btn sm pri" onClick={() => go({ view: "models", sessionId: "" })}><Icon name="play" size={13} /> Load a model</button> : undefined}
              placeholder={chosen ? "Describe the outcome. I'll keep it as the mission and check every step against it."
                : "Ask anything or describe what you want done. A folder is optional: pick one now or later."} />
            {folderErr && <span className="tag r" role="alert" style={{ whiteSpace: "normal" }}>{folderErr}</span>}
            {constraints.length > 0 && (
              <div className="row wrap" aria-label="Constraints">
                <span className="label">Constraints</span>
                {constraints.map(k => (
                  <span key={k} className="chip sm on">{k}
                    <button type="button" className="chip-x" aria-label={`Drop constraint: ${k}`} onClick={() => setConstraints(cs => cs.filter(x => x !== k))}><Icon name="x" size={11} /></button>
                  </span>
                ))}
                <span className="muted" style={{ fontSize: 12 }}>remembered for this project</span>
              </div>
            )}
          </div>
          <div className="orb-wrap" aria-hidden="true">
            <div className="orb-glow" />
            <div className="orbit" style={{ width: 300, height: 300 }} />
            <div className="orbit" style={{ width: 240, height: 240, transform: "translate(-50%,-50%) rotateX(70deg) rotateZ(40deg)" }} />
            <div className="orb" />
            <span className="sat" style={{ left: 62, top: 212 }} />
            <span className="sat" style={{ left: 268, top: 118, width: 7, height: 7, background: "var(--acc)" }} />
            {cortex && <span className="mono" style={{ position: "absolute", left: 0, right: 0, bottom: 22, textAlign: "center", fontSize: 11, color: "var(--text-3)" }}>{cortex.label}</span>}
          </div>
        </section>

        <div className="col" style={{ gap: 12 }}>
          <div className="row" style={{ justifyContent: "space-between" }}>
            <span className="h2">Projects on this PC</span>
            <button type="button" className="muted linkish" style={{ fontSize: 13 }} onClick={() => setUi({ panel: "pc" })}>This PC</button>
          </div>
          <div className="home-grid">
            {projects.slice(0, 3).map((p, i) => (
              <button key={p.path} type="button" className="pcard" aria-pressed={p.path === chosen} aria-label={`Project ${p.name}`} title={p.path}
                style={p.path === chosen ? { borderColor: "var(--acc)" } : undefined} onClick={() => setProject(p.path)}>
                <span className="ic" style={{ color: TINTS[i % TINTS.length] }}><Icon name="folder" size={18} /></span>
                <div className="col" style={{ gap: 2, alignItems: "flex-start" }}><b>{p.name}</b><span>{p.count} {p.count === 1 ? "session" : "sessions"}</span></div>
              </button>
            ))}
            <button type="button" className="pcard" onClick={() => void addFolder()}>
              <span className="ic" style={{ color: "var(--text-2)" }}><Icon name="plus" size={18} /></span>
              <div className="col" style={{ gap: 2, alignItems: "flex-start" }}><b>Open a folder</b><span>pick one on this PC to work in</span></div>
            </button>
            <button type="button" className="pcard" onClick={() => setUi({ panel: "pc" })}>
              <span className="ic" style={{ color: "var(--text-2)" }}><Icon name="github" size={18} /></span>
              <div className="col" style={{ gap: 2, alignItems: "flex-start" }}><b>Clone a repository</b><span>from GitHub, into a folder here</span></div>
            </button>
          </div>
        </div>

        <div className="col" style={{ gap: 12 }}>
          <div className="row" style={{ gap: 14 }}>
            <span className="h2">Recent</span>
            <nav className="seg" aria-label="Filter">
              <button type="button" className={filter === "all" ? "on" : ""} aria-pressed={filter === "all"} onClick={() => setFilter("all")}>All</button>
              <button type="button" className={filter === "waiting" ? "on" : ""} aria-pressed={filter === "waiting"} onClick={() => setFilter("waiting")}>Waiting</button>
              <button type="button" className={filter === "suggests" ? "on" : ""} aria-pressed={filter === "suggests"} onClick={() => setFilter("suggests")}>Alpha suggests {proposals.length > 0 && <span className="n">{proposals.length}</span>}</button>
            </nav>
          </div>
          <div className="home-grid">
            {filter === "suggests"
              ? proposals.slice(0, 4).map(p => (
                <button key={p.id} type="button" className="rcard" aria-label={`Start ${p.title}`} onClick={() => void accept(p.id)}>
                  <span className="th"><span className="dot idea" /></span>
                  <RcardText title={p.title} sub={p.why} />
                </button>
              ))
              : recent.slice(0, 4).map(s => {
                const pct = s.status === "running" ? progress(s.detail) : null;
                return (
                  <button key={s.id} type="button" className="rcard" onClick={() => go({ view: "session", id: s.id })}>
                    <span className="th"><span className={`dot ${DOT[s.status]}`} /></span>
                    <RcardText title={s.title} sub={s.detail ?? s.elapsed} pct={pct} />
                  </button>
                );
              })}
          </div>
          {(filter === "suggests" ? proposals.length === 0 : recent.length === 0) && (
            <div className="muted" style={{ fontSize: 13 }}>
              {filter === "suggests" ? "No suggestions yet. Alpha suggests follow-ups after it finishes work."
                : filter === "waiting" ? "Nothing is waiting on you." : "No sessions yet. Describe an outcome above and press Start."}
            </div>
          )}
        </div>
      </div>
    </main>
  );
}

function RcardText({ title, sub, pct }: { title: string; sub: string; pct?: number | null }) {
  return (
    <div className="col" style={{ gap: 3, flex: 1, minWidth: 0, alignItems: "stretch", textAlign: "left" }}>
      <b style={{ fontSize: 13.5, fontWeight: 600, whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis" }}>{title}</b>
      <span className="muted" style={{ fontSize: 12, whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis" }}>{sub}</span>
      {pct != null && <div className="bar"><i style={{ width: `${pct}%` }} /></div>}
    </div>
  );
}

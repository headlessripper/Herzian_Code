import { useCallback, useEffect, useState } from "react";
import type { ProjectInfo } from "@/contract/types";
import { env } from "@/lib/env";
import { Icon } from "@/lib/icons";
import { bridgeHardware } from "@/native/hw";
import { foldersAdd, foldersList, foldersRemove, foldersSetAccess, type Access, type Folder } from "@/native/folders";
import { DesktopOnly } from "@/native/tauri";
import { Confirm } from "@/overlays/Confirm";
import { useBackend } from "@/rpc/BackendProvider";
import { useSessions } from "@/store/sessions";
import { useUi } from "@/store/ui";
import { ago, usePoll } from "./live";
import { PanelFrame } from "./PanelFrame";

const RANK: Record<Access, number> = { read: 0, edit: 1, run: 2 };
const base = (p: string) => p.replace(/[\\/]+$/, "").split(/[\\/]/).pop() || p;
const same = (a: string, b: string) => a.replace(/[\\/]+$/, "").toLowerCase() === b.replace(/[\\/]+$/, "").toLowerCase()
  || base(a).toLowerCase() === base(b).toLowerCase();

/** Bubble.dc.html "This PC": the projects Alpha works in (branch, uncommitted files, last commit, sessions and their
 *  worktrees), the folders Alpha Code may use with each one's access, and stale worktrees to prune. Run asks first. */
export function ThisPcPanel({ side, top, onClose }: { side: "left" | "right"; top: number; onClose: () => void }) {
  const c = useBackend();
  const go = useUi(s => s.go);
  const list = useSessions(s => s.list);
  const { data: projects, error } = usePoll(() => c.call("projects.overview", {}), env.PROJECTS_POLL_MS);
  const [folders, setFolders] = useState<Folder[] | null>(null);
  const [desktopOnly, setDesktopOnly] = useState(false);
  const [host, setHost] = useState("This PC");
  const [asking, setAsking] = useState<Folder | null>(null);
  const [pruning, setPruning] = useState(false);
  const [note, setNote] = useState("");
  const [tab, setTab] = useState<"projects" | "folders">("projects");

  const fail = useCallback((e: unknown) => { if (e instanceof DesktopOnly) setDesktopOnly(true); }, []);
  useEffect(() => {
    foldersList().then(setFolders).catch(fail);
    bridgeHardware().then(h => setHost(h.host)).catch(() => {});
  }, [fail]);

  const setAccess = (f: Folder, access: Access) => {
    if (RANK[access] > RANK[f.access] && access === "run") { setAsking(f); return; }
    foldersSetAccess(f.path, access).then(setFolders).catch(fail);
  };
  const stale = (projects ?? []).flatMap(p => p.worktrees.filter(w => w.stale && w.exists));
  const live = (projects ?? []).reduce((n, p) => n + p.worktrees.filter(w => w.exists && !w.stale).length, 0);
  const openProject = (p: ProjectInfo) => {
    const s = list.find(x => !x.archived && same(x.project, p.path));
    go(s ? { view: "session", id: s.id } : { view: "new" });
    onClose();
  };
  const prune = async () => {
    setPruning(false);
    const r = await c.call("worktrees.prune", {});
    setNote(`Removed ${r.removed} stale ${r.removed === 1 ? "worktree" : "worktrees"}`);
  };
  const accessOf = (p: ProjectInfo) => folders?.find(f => same(f.path, p.path))?.access;

  return (
    <PanelFrame label="This PC" icon="monitor" color="var(--acc)" side={side} top={top} onClose={onClose}
      meta={`${host} · ${projects?.length ?? 0} ${projects?.length === 1 ? "project" : "projects"}`}>
      <nav className="seg sm" aria-label="This PC view">
        <button type="button" className={tab === "projects" ? "on" : ""} aria-pressed={tab === "projects"} onClick={() => setTab("projects")}>Projects</button>
        <button type="button" className={tab === "folders" ? "on" : ""} aria-pressed={tab === "folders"} onClick={() => setTab("folders")}>Folders &amp; access</button>
      </nav>

      {tab === "projects" && (
        <>
          {error && !projects && <div className="tag r">{error}</div>}
          {projects?.length === 0 && <div className="muted" style={{ fontSize: 12.5 }}>No projects yet. Start a session in a folder and it shows here.</div>}
          {projects?.map(p => (
            <div key={p.path} className="proj" data-project={p.name}>
              <div className="proj-h">
                <span className={p.running ? "dot run" : p.waiting ? "dot wait" : "dot"} />
                <button type="button" className="n linkish" onClick={() => openProject(p)} title={p.path}>{p.name}</button>
                {p.branch && <span className="cx mono"><Icon name="branch" size={11} style={{ display: "inline", verticalAlign: -1 }} /> {p.branch}</span>}
                {accessOf(p) && <span className="cx">{accessOf(p)}</span>}
              </div>
              {p.missing ? <div className="tag r">Folder is gone</div> : (
                <>
                  {p.lastCommit && <div className="proj-c mono" title={p.lastCommit}>{p.lastCommit}</div>}
                  <div className="proj-s">
                    <span>{p.sessions} {p.sessions === 1 ? "session" : "sessions"}</span>
                    {p.running > 0 && <span className="ok">{p.running} running</span>}
                    {p.waiting > 0 && <span className="warn">{p.waiting} waiting on you</span>}
                    {(p.dirty ?? 0) > 0 && <span>{p.dirty} uncommitted</span>}
                    <span className="dim">{ago(p.lastActive)}</span>
                  </div>
                  {p.worktrees.length > 0 && (
                    <div className="wt-list">
                      {p.worktrees.map(w => (
                        <button key={w.sessionId} type="button" className={w.stale ? "wt stale" : "wt"} title={w.path}
                          onClick={() => { go({ view: "session", id: w.sessionId }); onClose(); }}>
                          <Icon name="branch" size={11} /> {w.title}{!w.exists ? " · gone" : w.stale ? " · stale" : ""}
                        </button>
                      ))}
                    </div>
                  )}
                </>
              )}
            </div>
          ))}
          <div className="row muted" style={{ fontSize: 12 }}>
            {live} active {live === 1 ? "worktree" : "worktrees"}
            {stale.length > 0 && <> · <button type="button" className="linkish" style={{ color: "var(--acc-3)" }} onClick={() => setPruning(true)}>
              prune {stale.length} stale</button></>}
            {note && <span style={{ marginLeft: "auto" }}>{note}</span>}
          </div>
        </>
      )}

      {tab === "folders" && (
        <>
          {desktopOnly && <div className="muted" style={{ fontSize: 12.5 }}>Folders open in the desktop app only.</div>}
          {folders?.map(f => (
            <div key={f.path} className="si" title={f.path}>
              <span className={list.some(s => s.status === "running" && same(s.project, f.path)) ? "dot run" : "dot"} />
              <span className="n">{base(f.path)}<span className="mono dim" style={{ display: "block", fontSize: 11 }}>{f.path}</span></span>
              <select className="field" style={{ height: 26, fontSize: 12 }} aria-label={`Access for ${base(f.path)}`} value={f.access}
                onChange={e => setAccess(f, e.target.value as Access)}>
                <option value="read">read</option><option value="edit">edit</option><option value="run">run</option>
              </select>
              <button type="button" className="ib" aria-label={`Remove ${base(f.path)}`} onClick={() => foldersRemove(f.path).then(setFolders).catch(fail)}><Icon name="x" size={13} /></button>
            </div>
          ))}
          {folders?.length === 0 && <div className="muted" style={{ fontSize: 12.5 }}>No folders yet. Alpha only touches folders you add here.</div>}
          <div className="muted" style={{ fontSize: 12 }}>Read: Alpha may look. Edit: may change files. Run: may also run commands there.</div>
        </>
      )}

      <div className="row">
        <button className="btn sm" type="button" onClick={() => foldersAdd("", "read").then(f => { setFolders(f); setTab("folders"); }).catch(fail)}><Icon name="folder" size={14} /> Open a folder</button>
        <button className="btn sm" type="button" onClick={() => { go({ view: "new" }); onClose(); }}><Icon name="github" size={14} /> Clone</button>
      </div>
      {asking && (
        <Confirm title={`Let Alpha run commands in ${base(asking.path)}?`} confirmLabel="Allow running"
          onCancel={() => setAsking(null)}
          onConfirm={() => { const f = asking; setAsking(null); foldersSetAccess(f.path, "run").then(setFolders).catch(fail); }}
          body={<>Alpha may then run shells, tests and scripts inside <span className="mono">{asking.path}</span>, and nowhere else. Every run still shows in the terminal.</>} />
      )}
      {pruning && (
        <Confirm title={`Remove ${stale.length} stale ${stale.length === 1 ? "worktree" : "worktrees"}?`} confirmLabel="Prune" onCancel={() => setPruning(false)}
          onConfirm={() => void prune()}
          body={<>These belong to sessions that were archived or already put on the ground. Their branches stay; only the extra folders go.</>} />
      )}
    </PanelFrame>
  );
}

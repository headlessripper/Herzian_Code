import { useCallback, useEffect, useState } from "react";
import { Icon } from "@/lib/icons";
import { bridgeHardware } from "@/native/hw";
import { foldersAdd, foldersList, foldersSetAccess, type Access, type Folder } from "@/native/folders";
import { DesktopOnly } from "@/native/tauri";
import { Confirm } from "@/overlays/Confirm";
import { useBackend } from "@/rpc/BackendProvider";
import { useSessions } from "@/store/sessions";
import { useUi } from "@/store/ui";
import { PanelFrame } from "./PanelFrame";

const RANK: Record<Access, number> = { read: 0, edit: 1, run: 2 };
const base = (p: string) => p.replace(/[\\/]+$/, "").split(/[\\/]/).pop() || p;

/** Bubble.dc.html "This PC": the folders Alpha Code may use, each with its access. Widening to Run asks first. */
export function ThisPcPanel({ side, top, onClose }: { side: "left" | "right"; top: number; onClose: () => void }) {
  const c = useBackend();
  const go = useUi(s => s.go);
  const list = useSessions(s => s.list);
  const proposals = useSessions(s => s.proposals);
  const [folders, setFolders] = useState<Folder[] | null>(null);
  const [desktopOnly, setDesktopOnly] = useState(false);
  const [host, setHost] = useState("This PC");
  const [asking, setAsking] = useState<Folder | null>(null);

  const fail = useCallback((e: unknown) => { if (e instanceof DesktopOnly) setDesktopOnly(true); }, []);
  useEffect(() => {
    foldersList().then(setFolders).catch(fail);
    bridgeHardware().then(h => setHost(h.host)).catch(() => {});
  }, [fail]);

  const setAccess = (f: Folder, access: Access) => {
    if (RANK[access] > RANK[f.access] && access === "run") { setAsking(f); return; }
    foldersSetAccess(f.path, access).then(setFolders).catch(fail);
  };
  const worktrees = list.filter(s => !s.archived).length;
  const prune = proposals.find(p => /^prune/i.test(p.title));
  const running = (f: Folder) => list.some(s => s.status === "running" && s.project.toLowerCase() === base(f.path).toLowerCase());
  const openFolder = (f: Folder) => {
    const s = list.find(x => !x.archived && x.project.toLowerCase() === base(f.path).toLowerCase());
    go(s ? { view: "session", id: s.id } : { view: "new" });
    onClose();
  };

  return (
    <PanelFrame label="This PC" icon="monitor" color="var(--acc)" side={side} top={top} onClose={onClose}
      meta={`${host} · ${folders?.length ?? 0} ${folders?.length === 1 ? "project" : "projects"}`}>
      {desktopOnly && <div className="muted" style={{ fontSize: 12.5 }}>Folders open in the desktop app only.</div>}
      {folders?.map(f => (
        <div key={f.path} className="si" title={f.path}>
          <span className={running(f) ? "dot run" : "dot"} />
          <button type="button" className="n linkish" onClick={() => openFolder(f)}>{base(f.path)}</button>
          <select className="field" style={{ height: 26, fontSize: 12 }} aria-label={`Access for ${base(f.path)}`} value={f.access}
            onChange={e => setAccess(f, e.target.value as Access)}>
            <option value="read">read</option><option value="edit">edit</option><option value="run">run</option>
          </select>
        </div>
      ))}
      {folders?.length === 0 && <div className="muted" style={{ fontSize: 12.5 }}>No folders yet. Alpha only touches folders you add here.</div>}
      <div className="row muted" style={{ fontSize: 12, padding: "2px 10px" }}>
        {worktrees} worktrees{prune && <> · <button type="button" className="linkish" style={{ color: "var(--acc-3)" }}
          onClick={() => void c.call("proposal.accept", { id: prune.id }).then(r => { go({ view: "session", id: r.sessionId }); onClose(); })}>prune stale</button></>}
      </div>
      <div className="row">
        <button className="btn sm" type="button" onClick={() => foldersAdd("", "read").then(setFolders).catch(fail)}><Icon name="folder" size={14} /> Open a folder</button>
        <button className="btn sm" type="button" onClick={() => { go({ view: "new" }); onClose(); }}><Icon name="github" size={14} /> Clone</button>
      </div>
      {asking && (
        <Confirm title={`Let Alpha run commands in ${base(asking.path)}?`} confirmLabel="Allow running"
          onCancel={() => setAsking(null)}
          onConfirm={() => { const f = asking; setAsking(null); foldersSetAccess(f.path, "run").then(setFolders).catch(fail); }}
          body={<>Alpha may then run shells, tests and scripts inside <span className="mono">{asking.path}</span>, and nowhere else. Every run still shows in the terminal.</>} />
      )}
    </PanelFrame>
  );
}

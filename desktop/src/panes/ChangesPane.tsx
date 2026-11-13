import { useCallback, useEffect, useState } from "react";
import type { DiffLine, FileChange, Hunk, PrState } from "@/contract/types";
import { Icon } from "@/lib/icons";
import { Confirm } from "@/overlays/Confirm";
import { useBackend } from "@/rpc/BackendProvider";
import { RED_NOTE, testsRed } from "@/session/landing";
import { useSessions } from "@/store/sessions";
import { useSettings } from "@/store/settings";

type View = "unified" | "split";
type Ask = "push" | "pr" | "land" | null;
const CLS: Record<DiffLine["t"], string> = { " ": "", "+": "ad", "-": "de" };
const CI: Record<NonNullable<NonNullable<PrState>["ci"]>, [string, string]> = { pending: ["a", "CI pending"], pass: ["l", "CI passing"], fail: ["r", "CI failing"] };

/** Pairs a hunk's lines for the split view: each run of removals sits beside the run of additions after it. */
export function pairLines(lines: DiffLine[]): [DiffLine | null, DiffLine | null][] {
  const out: [DiffLine | null, DiffLine | null][] = [];
  for (let i = 0; i < lines.length;) {
    if (lines[i].t === " ") { out.push([lines[i], lines[i]]); i++; continue; }
    const del: DiffLine[] = [], add: DiffLine[] = [];
    while (i < lines.length && lines[i].t === "-") del.push(lines[i++]);
    while (i < lines.length && lines[i].t === "+") add.push(lines[i++]);
    for (let k = 0; k < Math.max(del.length, add.length); k++) out.push([del[k] ?? null, add[k] ?? null]);
  }
  return out;
}

function HunkView({ h, view, selected, onSelect }: { h: Hunk; view: View; selected: boolean; onSelect: () => void }) {
  const dim = h.state === "reverted" ? { opacity: 0.45, textDecoration: "line-through" } : undefined;
  return (
    <>
      <div className="hk row" style={{ gap: 8, cursor: "pointer", outline: selected ? "1px solid var(--acc-line)" : undefined }} onClick={onSelect} aria-current={selected || undefined}>
        <span style={{ flex: 1, overflow: "hidden", textOverflow: "ellipsis" }}>{h.header}</span>
        {h.state !== "pending" && <span className={`tag ${h.state === "accepted" ? "l" : "r"}`}>{h.state}</span>}
      </div>
      {view === "unified"
        ? h.lines.map((l, i) => <div key={i} className={CLS[l.t]} style={dim}>{l.t === " " ? " " : l.t}{l.s}</div>)
        : pairLines(h.lines).map(([a, b], i) => (
          <div key={i} style={{ display: "grid", gridTemplateColumns: "1fr 1fr", padding: 0, ...dim }}>
            <div className={a && a.t === "-" ? "de" : ""} style={{ overflow: "hidden", padding: "0 8px 0 16px" }}>{a?.s ?? ""}</div>
            <div className={b && b.t === "+" ? "ad" : ""} style={{ overflow: "hidden", padding: "0 16px 0 8px", borderLeft: "1px solid var(--line)" }}>{b?.s ?? ""}</div>
          </div>
        ))}
    </>
  );
}

/** Changes.dc.html: files, the diff (unified or split), per-hunk accept/revert, commit, push and PR (both ask first), land. */
export function ChangesPane({ sessionId }: { sessionId: string }) {
  const c = useBackend();
  const branch = useSessions(s => s.open[sessionId]?.branch);
  const red = useSessions(s => { const x = s.open[sessionId]; return x ? testsRed(x) : false; });
  const [files, setFiles] = useState<FileChange[]>([]);
  const [pr, setPr] = useState<PrState>(null);
  const [repo, setRepo] = useState("");
  const [base, setBase] = useState("");
  const [git, setGit] = useState(true);
  const [path, setPath] = useState<string | null>(null);
  const [hunkId, setHunkId] = useState<string | null>(null);
  const [view, setView] = useState<View>("unified");
  const [message, setMessage] = useState("");
  const [note, setNote] = useState("");
  const [ask, setAsk] = useState<Ask>(null);
  const [draft, setDraft] = useState(false);

  const load = useCallback(async () => {
    const r = await c.call("changes.list", { sessionId });
    setFiles(r.files); setPr(r.pr); setRepo(r.repo); setBase(r.base); setGit(r.git !== false);
  }, [c, sessionId]);

  useEffect(() => {
    void load().catch(() => {});
    return c.onEvent(e => { if (e.type === "changes" && e.sessionId === sessionId) void load().catch(() => {}); });
  }, [c, sessionId, load]);

  const file = files.find(f => f.path === path) ?? files[0];
  const hunk = file?.hunks.find(h => h.id === hunkId) ?? file?.hunks.find(h => h.state === "pending");
  const add = files.reduce((n, f) => n + f.add, 0), del = files.reduce((n, f) => n + f.del, 0);

  const act = (action: "accept" | "revert") => {
    if (!file || !hunk) return;
    void c.call("changes.hunk", { sessionId, path: file.path, hunkId: hunk.id, action });
  };
  const commit = async () => {
    const m = message.trim();
    if (!m) return;
    const { sha } = await c.call("changes.commit", { sessionId, message: m });
    setMessage(""); setNote(`Committed ${sha}`);
  };
  const confirm = async () => {
    const what = ask;
    setAsk(null);
    if (what === "push") { await c.call("changes.push", { sessionId }); setNote("Pushed"); }
    if (what === "pr") { await c.call("changes.pr", { sessionId, draft }); await load(); }
    if (what === "land") { await c.call("changes.land", { sessionId }); setNote("Put on the ground"); }
  };

  return (
    <>
      <div className="dock-sub">
        <Icon name="branch" size={14} /><span className="mono" style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{branch} &rarr; {base}</span>
        <span className="grow" />
        <span className="tag l">+{add} &minus;{del}</span>
        <nav className="seg" aria-label="Diff view">
          <button type="button" className={view === "unified" ? "on" : ""} aria-pressed={view === "unified"} onClick={() => setView("unified")}>Unified</button>
          <button type="button" className={view === "split" ? "on" : ""} aria-pressed={view === "split"} onClick={() => setView("split")}>Split</button>
        </nav>
      </div>
      {!git && (
        <div className="row no-git" role="note">
          <Icon name="branch" size={14} />
          <span className="grow">This folder is not a git repository. Alpha still tracks every file it changes here, so you can see and undo them, but you cannot commit or push until it is one.</span>
          <button type="button" className="btn sm" onClick={() => void c.call("changes.init", { sessionId }).then(load).catch(e => setNote(String(e)))}>Make it a git repo</button>
        </div>
      )}
      <div className="files" role="list" aria-label="Changed files">
        {files.map(f => (
          <div key={f.path} role="listitem"><button type="button" className={f === file ? "file on" : "file"} style={{ width: "100%", border: 0, background: f === file ? undefined : "none", cursor: "pointer" }}
            onClick={() => { setPath(f.path); setHunkId(null); }}>
            <span className="s" style={f.status === "D" ? { color: "var(--bad)" } : undefined}>{f.status}</span>{f.path}
            <span className="n ok">+{f.add} &minus;{f.del}</span>
          </button></div>
        ))}
        {files.length === 0 && <div className="muted" style={{ padding: 10, fontSize: 12.5 }}>No changes yet.</div>}
      </div>
      {file && (
        <div className="diff" role="region" aria-label={`Diff of ${file.path}`} style={{ overflow: "auto" }}>
          {file.hunks.map(h => <HunkView key={h.id} h={h} view={view} selected={h === hunk} onSelect={() => setHunkId(h.id)} />)}
        </div>
      )}
      <div className="dock-foot">
        <div className="row">
          <button className="btn sm" type="button" disabled={!hunk || hunk.state !== "pending"} onClick={() => act("revert")}>Revert hunk</button>
          <button className="btn sm" type="button" disabled={!hunk || hunk.state !== "pending"} onClick={() => act("accept")}>Accept hunk</button>
          <span className="muted" style={{ fontSize: 12, marginLeft: "auto" }}><Icon name="github" size={13} style={{ display: "inline", verticalAlign: -2 }} /> {repo}</span>
        </div>
        <div className="row">
          <input className="field" style={{ flex: 1, minWidth: 0 }} aria-label="Commit message" placeholder="Commit message" value={message}
            onChange={e => setMessage(e.target.value)} onKeyDown={e => { if (e.key === "Enter") void commit(); }} />
          <button className="btn" type="button" disabled={!message.trim()} onClick={() => void commit()}>Commit</button>
        </div>
        <div className="row wrap">
          {!red && <button className="btn pri" type="button" onClick={() => setAsk("land")}><Icon name="check" size={16} /> Put on the ground</button>}
          <button className="btn" type="button" onClick={() => setAsk("push")}>Push</button>
          <button className="btn" type="button" onClick={() => { setDraft(useSettings.getState().values["code.prDraft"] === true); setAsk("pr"); }}><Icon name="pr" size={15} /> Open PR</button>
          {pr?.ci && <span className={`tag ${CI[pr.ci][0]}`}>{CI[pr.ci][1]}{pr.draft ? " · draft" : ""}</span>}
        </div>
        <div className="muted" style={{ fontSize: 12 }}>
          {red ? `${RED_NOTE} ` : ""}{note ? `${note}. ` : ""}Put on the ground applies these changes to your checkout of <span className="mono">{base}</span>. Push and PR always ask first.
        </div>
      </div>
      {ask === "push" && (
        <Confirm title="Push this branch?" confirmLabel="Push" onCancel={() => setAsk(null)} onConfirm={() => void confirm()}
          body={<>Pushes <span className="mono">{branch}</span> to <span className="mono">{repo}</span>.</>} />
      )}
      {ask === "pr" && (
        <Confirm title="Open a pull request?" confirmLabel="Open PR" onCancel={() => setAsk(null)} onConfirm={() => void confirm()}
          body={<>Pushes <span className="mono">{branch}</span> and opens a PR into <span className="mono">{base}</span> on <span className="mono">{repo}</span>.</>}>
          <div className="row" style={{ marginTop: 10 }}>
            <span style={{ flex: 1 }}>Draft</span>
            <button type="button" role="switch" aria-checked={draft} aria-label="Draft" className={draft ? "switch on" : "switch"} onClick={() => setDraft(d => !d)} />
          </div>
        </Confirm>
      )}
      {ask === "land" && (
        <Confirm title="Put these changes on the ground?" confirmLabel="Put on the ground" onCancel={() => setAsk(null)} onConfirm={() => void confirm()}
          body={<>Applies the worktree&rsquo;s changes on <span className="mono">{branch}</span> to your checkout. Nothing is pushed.</>} />
      )}
    </>
  );
}

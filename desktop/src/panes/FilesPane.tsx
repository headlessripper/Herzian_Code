import hljs from "highlight.js/lib/common";
import { useEffect, useMemo, useRef, useState } from "react";
import type { FileChange } from "@/contract/types";
import { env } from "@/lib/env";
import { Icon } from "@/lib/icons";
import { type Entry, type FileView, fsRead, fsReveal, fsTree, fsWrite } from "@/native/fs";
import { DesktopOnly } from "@/native/tauri";
import { useBackend } from "@/rpc/BackendProvider";
import { useSessions } from "@/store/sessions";

const MARK_COLOR: Record<FileChange["status"], string> = { M: "var(--acc)", A: "var(--ok)", D: "var(--bad)" };
const LANG: Record<string, string> = {
  py: "python", ts: "typescript", tsx: "typescript", js: "javascript", jsx: "javascript", rs: "rust", json: "json", md: "markdown",
  toml: "ini", ini: "ini", yml: "yaml", yaml: "yaml", css: "css", html: "xml", xml: "xml", sh: "bash", ps1: "powershell", go: "go", c: "c", cpp: "cpp", java: "java",
};

const norm = (p: string) => p.replace(/\\/g, "/");
const relOf = (root: string, p: string) => { const r = norm(root).replace(/\/$/, ""), n = norm(p); return n.toLowerCase().startsWith(r.toLowerCase() + "/") ? n.slice(r.length + 1) : n; };

/** Subsequence match on the file name ("tqn" finds test_quoted_newlines.py). */
export function fuzzy(q: string, name: string) {
  const s = name.toLowerCase();
  let i = 0;
  for (const ch of q.toLowerCase()) { i = s.indexOf(ch, i); if (i < 0) return false; i++; }
  return true;
}

function highlight(text: string, rel: string) {
  const lang = LANG[rel.split(".").pop()?.toLowerCase() ?? ""];
  try { return lang ? hljs.highlight(text, { language: lang }).value : hljs.highlightAuto(text).value; }
  catch { return text.replace(/[&<>]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;" })[c]!); }
}

function Viewer({ path, rel, mark }: { path: string; rel: string; mark?: FileChange["status"] }) {
  const [view, setView] = useState<FileView | null>(null);
  const [err, setErr] = useState("");
  useEffect(() => {
    let live = true;
    setView(null); setErr("");
    fsRead(path, env.FILE_VIEW_MAX_BYTES).then(v => { if (live) setView(v); }).catch(e => { if (live) setErr(String((e as Error).message ?? e)); });
    return () => { live = false; };
  }, [path]);
  // The file is edited in place: a transparent textarea over the highlighted text, Ctrl+S saves.
  const [text, setText] = useState<string | null>(null);
  const [saved, setSaved] = useState<string | null>(null);
  const [saveErr, setSaveErr] = useState("");
  useEffect(() => { setText(view?.text ?? null); setSaved(view?.text ?? null); setSaveErr(""); }, [view]);
  const dirty = text != null && text !== saved;
  const save = async () => {
    if (text == null || !dirty) return;
    try { await fsWrite(path, text); setSaved(text); setSaveErr(""); }
    catch (e) { setSaveErr(String((e as Error).message ?? e)); }
  };
  const back = useRef<HTMLPreElement>(null);
  const gutter = useRef<HTMLPreElement>(null);
  const html = useMemo(() => (text != null ? highlight(text, rel) + "\n" : ""), [text, rel]);
  const lines = text != null ? text.split("\n").length : 0;
  const onKey = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "s") { e.preventDefault(); void save(); return; }
    if (e.key === "Tab") {
      e.preventDefault();
      const t = e.currentTarget, a = t.selectionStart, b = t.selectionEnd, v = t.value;
      const next = v.slice(0, a) + "  " + v.slice(b);
      setText(next);
      requestAnimationFrame(() => { t.selectionStart = t.selectionEnd = a + 2; });
    }
  };
  const sync = (e: React.UIEvent<HTMLTextAreaElement>) => {
    const { scrollTop, scrollLeft } = e.currentTarget;
    if (back.current) { back.current.scrollTop = scrollTop; back.current.scrollLeft = scrollLeft; }
    if (gutter.current) gutter.current.scrollTop = scrollTop;
  };
  return (
    <>
      <div className="dock-sub" style={{ borderTop: "1px solid var(--line)" }}>
        <Icon name="file" size={14} /><span className="mono" style={{ color: "var(--text)", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{rel}</span>
        <span className="grow" />
        {mark && <span className="tag a">{mark === "A" ? "added by Alpha" : "edited by Alpha"}</span>}
        {saveErr && <span className="tag r" title={saveErr}>not saved</span>}
        {text != null && <button type="button" className={dirty ? "btn sm pri" : "btn sm ghost"} disabled={!dirty} onClick={() => void save()}
          title="Save (Ctrl+S)">{dirty ? "Save" : "Saved"}</button>}
      </div>
      {err ? <div className="placeholder">{err}</div>
        : !view ? <div className="placeholder">Opening&hellip;</div>
        : view.tooLarge ? (
          <div className="placeholder col" style={{ gap: 10 }}>
            <span>Too large to show here</span>
            <span className="muted mono" style={{ fontSize: 12 }}>{(view.size / 1048576).toFixed(1)} MB</span>
            <button type="button" className="btn sm" onClick={() => void fsReveal(path)}><Icon name="folder" size={14} /> Reveal</button>
          </div>
        ) : view.binary ? <div className="placeholder">Binary file</div>
        : (
          <div className="term code-view code-edit" role="region" aria-label={`Contents of ${rel}`}>
            <pre ref={gutter} className="dim ce-gutter" aria-hidden="true">{Array.from({ length: lines }, (_, i) => i + 1).join("\n")}</pre>
            <div className="ce-body">
              <pre ref={back} className="ce-hl" aria-hidden="true" dangerouslySetInnerHTML={{ __html: html }} />
              <textarea className="ce-input" aria-label={`Edit ${rel}`} spellCheck={false} autoCapitalize="off" autoComplete="off" wrap="off"
                value={text ?? ""} onChange={e => setText(e.target.value)} onKeyDown={onKey} onScroll={sync} />
            </div>
          </div>
        )}
    </>
  );
}

/** Files.dc.html: the worktree's tree with this job's changes marked, quick open (Ctrl P), and a read-only viewer. */
export function FilesPane({ sessionId }: { sessionId: string }) {
  const c = useBackend();
  const root = useSessions(s => s.open[sessionId]?.worktree);
  const [tree, setTree] = useState<Entry[] | null>(null);
  const [err, setErr] = useState("");
  const [changed, setChanged] = useState<Map<string, FileChange["status"]>>(new Map());
  const [query, setQuery] = useState("");
  const [only, setOnly] = useState(false);
  const [closed, setClosed] = useState<Set<string>>(new Set());
  const [open, setOpen] = useState<Entry | null>(null);
  const find = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (!root) return;
    let live = true;
    fsTree(root, env.FILE_TREE_DEPTH).then(t => { if (live) setTree(t); })
      .catch(e => { if (live) setErr(e instanceof DesktopOnly ? "The Files pane reads your disk: desktop app only." : String((e as Error).message ?? e)); });
    return () => { live = false; };
  }, [root]);

  useEffect(() => {
    const load = () => void c.call("changes.list", { sessionId }).then(r => setChanged(new Map(r.files.map(f => [f.path, f.status])))).catch(() => {});
    load();
    return c.onEvent(e => { if (e.type === "changes" && e.sessionId === sessionId) load(); });
  }, [c, sessionId]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "p") { e.preventDefault(); find.current?.focus(); find.current?.select(); }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  if (err) return <div className="placeholder">{err}</div>;
  if (!root || !tree) return <div className="placeholder">Reading the worktree&hellip;</div>;

  const rows = tree.filter(e => e.path).map(e => ({ e, rel: relOf(root, e.path) }));
  const hidden = (rel: string) => [...closed].some(d => rel.startsWith(d + "/"));
  const q = query.trim();
  const shown = q ? rows.filter(r => !r.e.dir && fuzzy(q, r.e.name))
    : only ? rows.filter(r => !r.e.dir && changed.has(r.rel))
    : rows.filter(r => !hidden(r.rel));
  const capped = tree.length > 0 && !tree[tree.length - 1].path;

  return (
    <>
      <div className="dock-sub">
        <label className="field row" style={{ flex: 1, height: 30, fontSize: 12.5, color: "var(--text-3)", gap: 8 }}>
          <Icon name="search" size={14} />
          <input ref={find} type="search" aria-label="Find a file" placeholder="Find a file" value={query} onChange={e => setQuery(e.target.value)}
            onKeyDown={e => { if (e.key === "Enter" && shown[0]) { setOpen(shown[0].e); } if (e.key === "Escape") setQuery(""); }}
            style={{ flex: 1, minWidth: 0, border: 0, outline: "none", background: "none", color: "var(--text)", font: "inherit" }} />
          <span className="kbd">Ctrl P</span>
        </label>
        <nav className="seg" aria-label="Show">
          <button type="button" className={only ? "" : "on"} aria-pressed={!only} onClick={() => setOnly(false)}>All</button>
          <button type="button" className={only ? "on" : ""} aria-pressed={only} onClick={() => setOnly(true)}>Changed {changed.size > 0 && <span className="n">{changed.size}</span>}</button>
        </nav>
      </div>
      <div className="files" role="list" aria-label="Files" style={{ flex: open ? "none" : 1, maxHeight: open ? "40%" : undefined, overflow: "auto", padding: "6px 6px 10px" }}>
        {shown.map(({ e, rel }) => {
          const depth = q || only ? 0 : rel.split("/").length - 1;
          const mark = changed.get(rel);
          return (
            <div key={e.path} role="listitem"><button type="button" aria-label={rel} title={rel} className={open?.path === e.path ? "file on" : "file"}
              style={{ width: "100%", border: 0, background: open?.path === e.path ? undefined : "none", cursor: "pointer", paddingLeft: 10 + depth * 16 }}
              onClick={() => e.dir ? setClosed(s => { const n = new Set(s); if (n.has(rel)) n.delete(rel); else n.add(rel); return n; }) : setOpen(e)}>
              <Icon name={e.dir ? "folder" : "file"} size={14} style={{ color: "var(--text-3)" }} />
              <span style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{q || only ? rel : e.name}</span>
              {mark && <span className="n" style={{ color: MARK_COLOR[mark] }}>{mark}</span>}
            </button></div>
          );
        })}
        {shown.length === 0 && <div className="muted" style={{ padding: 10, fontSize: 12.5 }}>{q ? "No file matches." : "Nothing here."}</div>}
        {capped && !q && !only && <div className="muted" style={{ padding: 10, fontSize: 12 }}>Showing the first 5,000 entries.</div>}
      </div>
      {open && <Viewer path={open.path} rel={relOf(root, open.path)} mark={changed.get(relOf(root, open.path))} />}
    </>
  );
}

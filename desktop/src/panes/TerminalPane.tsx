import "@xterm/xterm/css/xterm.css";
import { FitAddon } from "@xterm/addon-fit";
import { Terminal } from "@xterm/xterm";
import { useEffect, useRef, useState } from "react";
import { env } from "@/lib/env";
import { Icon } from "@/lib/icons";
import { openPty, type PtyHandle, type Shell } from "@/native/pty";
import { DesktopOnly } from "@/native/tauri";
import { useBackend } from "@/rpc/BackendProvider";
import { useSessions } from "@/store/sessions";

const SHELL_LABEL: Record<Shell, string> = { powershell: "PowerShell", gitbash: "Git Bash" };
interface Tab { key: number; shell: Shell }

/** The line written into the terminal when Alpha runs a command, so its work shows where yours does. */
export const banner = (command: string) => `\r\n\x1b[2m▸ Alpha ran: ${command}\x1b[0m\r\n`;

function cssVar(name: string, fallback: string) {
  const v = getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  return v || fallback;
}

/** One shell: an xterm bound to a PTY. The first tab also carries Alpha's commands. */
function TermTab({ sessionId, cwd, shell, active, first }: { sessionId: string; cwd: string; shell: Shell; active: boolean; first: boolean }) {
  const c = useBackend();
  const box = useRef<HTMLDivElement>(null);
  const [note, setNote] = useState("");

  useEffect(() => {
    const term = new Terminal({
      scrollback: env.TERM_SCROLLBACK, fontFamily: cssVar("--mono", "monospace"), fontSize: 12.5, cursorBlink: true,
      theme: { background: cssVar("--term", "#0b0b0e"), foreground: cssVar("--text-2", "#c8c8d0"), cursor: cssVar("--mind", "#8b5cf6") },
    });
    const fit = new FitAddon();
    term.loadAddon(fit);
    if (box.current) term.open(box.current);
    try { fit.fit(); } catch { /* not laid out yet */ }

    let pty: PtyHandle | null = null;
    let closed = false;
    openPty({ cwd, shell, cols: term.cols, rows: term.rows }).then(h => {
      if (closed) { h.close(); return; }
      pty = h;
      h.onData(s => term.write(s));
      h.onExit(code => term.write(`\r\n\x1b[2m[exited ${code}]\x1b[0m\r\n`));
    }).catch(e => setNote(e instanceof DesktopOnly
      ? "Terminals run in the desktop app only. Alpha's commands still show here."
      : String((e as Error).message ?? e)));
    const typing = term.onData(s => pty?.write(s));

    const offEvents = first ? c.onEvent(e => {
      if (e.type === "terminal.command" && e.sessionId === sessionId) term.write(banner(e.command));
    }) : () => {};

    const ro = typeof ResizeObserver !== "undefined" ? new ResizeObserver(() => {
      try { fit.fit(); pty?.resize(term.cols, term.rows); } catch { /* hidden */ }
    }) : null;
    if (box.current && ro) ro.observe(box.current);

    return () => { closed = true; ro?.disconnect(); offEvents(); typing.dispose(); pty?.close(); term.dispose(); };
  }, [c, sessionId, cwd, shell, first]);

  return (
    <div className="col" style={{ flex: 1, minHeight: 0, display: active ? "flex" : "none", background: "var(--term)" }}>
      {note && <div className="dock-sub" role="status"><Icon name="monitor" size={14} /> {note}</div>}
      <div ref={box} className="term" style={{ padding: "8px 10px" }} />
    </div>
  );
}

/** Main.dc.html's terminal: shell tabs in the session's worktree, with Alpha's commands written inline. */
export function TerminalPane({ sessionId }: { sessionId: string }) {
  const s = useSessions(st => st.open[sessionId]);
  const [tabs, setTabs] = useState<Tab[]>([{ key: 1, shell: "powershell" }]);
  const [active, setActive] = useState(1);
  const [menu, setMenu] = useState(false);
  const next = useRef(2);
  if (!s) return <div className="placeholder">Opening&hellip;</div>;

  const add = (shell: Shell) => {
    const key = next.current++;
    setTabs(t => [...t, { key, shell }]);
    setActive(key);
    setMenu(false);
  };
  const close = (key: number) => {
    const rest = tabs.filter(x => x.key !== key);
    if (!rest.length) return;
    setTabs(rest);
    if (active === key) setActive(rest[rest.length - 1].key);
  };

  return (
    <>
      <div className="dock-sub" style={{ gap: 6 }}>
        <nav className="row" aria-label="Shells" style={{ gap: 6, minWidth: 0, overflow: "hidden" }}>
          {tabs.map(t => (
            <span key={t.key} className={t.key === active ? "chip sm on" : "chip sm"}>
              <button type="button" style={{ color: "inherit", border: 0, background: "none", padding: 0, font: "inherit", cursor: "pointer" }}
                aria-current={t.key === active || undefined} onClick={() => setActive(t.key)}>
                <span className="dot run" style={{ display: "inline-block", marginRight: 6 }} />{SHELL_LABEL[t.shell]}
              </button>
              {tabs.length > 1 && <button type="button" className="chip-x" aria-label={`Close ${SHELL_LABEL[t.shell]}`} onClick={() => close(t.key)}><Icon name="x" size={11} /></button>}
            </span>
          ))}
        </nav>
        <span className="mono" style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>&middot; {s.branch}</span>
        <span className="grow" />
        <span style={{ position: "relative" }}>
          <button className="ib sm" type="button" aria-label="New terminal" aria-expanded={menu} onClick={() => setMenu(m => !m)}><Icon name="plus" size={15} /></button>
          {menu && (
            <div className="menu" role="menu" style={{ position: "absolute", right: 0, top: "calc(100% + 6px)" }}>
              <button type="button" role="menuitem" onClick={() => add("powershell")}>PowerShell</button>
              <button type="button" role="menuitem" onClick={() => add("gitbash")}>Git Bash</button>
            </div>
          )}
        </span>
      </div>
      {tabs.map((t, i) => (
        <TermTab key={t.key} sessionId={sessionId} cwd={s.worktree} shell={t.shell} active={t.key === active} first={i === 0} />
      ))}
    </>
  );
}

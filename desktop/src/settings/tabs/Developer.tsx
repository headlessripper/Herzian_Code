import { useEffect, useRef, useState } from "react";
import type { DevConfig, DevRequest, DevStatus } from "@/contract/types";
import { Icon } from "@/lib/icons";
import { useTick } from "@/lib/refresh";
import { useBackend } from "@/rpc/BackendProvider";
import { Sec, Switch } from "../Rows";

const LOG_POLL_MS = 2000;
const ago = (t: number | null) => {
  if (!t) return "never";
  const s = Math.max(0, Date.now() / 1000 - t);
  return s < 60 ? "just now" : s < 3600 ? `${Math.round(s / 60)} min ago` : s < 86400 ? `${Math.round(s / 3600)} h ago` : `${Math.round(s / 86400)} d ago`;
};

function Copy({ text, label }: { text: string; label: string }) {
  const [done, setDone] = useState(false);
  return (
    <button type="button" className="btn sm ghost" aria-label={label} onClick={() => { void navigator.clipboard?.writeText(text).catch(() => {}); setDone(true); setTimeout(() => setDone(false), 1200); }}>
      <Icon name={done ? "check" : "clip"} size={13} /> {done ? "Copied" : "Copy"}
    </button>
  );
}

function Row({ title, hint, children }: { title: string; hint?: string; children: React.ReactNode }) {
  return <div className="sr"><div className="t"><div>{title}</div>{hint && <div>{hint}</div>}</div>{children}</div>;
}

/** A text field that saves on Enter or when you leave it. */
function Field({ label, value, onSave, width = 160, placeholder, type = "text" }: { label: string; value: string; onSave: (v: string) => void; width?: number; placeholder?: string; type?: string }) {
  const [v, setV] = useState(value);
  const [was, setWas] = useState(value);
  if (value !== was) { setWas(value); setV(value); }
  const commit = () => { if (v !== value) onSave(v); };
  return <input className="field" aria-label={label} type={type} value={v} placeholder={placeholder} style={{ width }} onChange={e => setV(e.target.value)} onBlur={commit} onKeyDown={e => { if (e.key === "Enter") commit(); }} />;
}

/** Settings > Developer: Alpha served to other apps and devices (Alpha_Code/server/devserver.py). */
export function DeveloperTab() {
  const c = useBackend();
  const tick = useTick();
  const [st, setSt] = useState<DevStatus | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [newKey, setNewKey] = useState<{ name: string; key: string } | null>(null);
  const [keyName, setKeyName] = useState("");
  const [log, setLog] = useState<DevRequest[]>([]);
  const next = useRef(0);
  useEffect(() => { void c.call("dev.status", {}).then(setSt).catch(e => setErr(String(e?.message ?? e))); }, [c, tick]);
  useEffect(() => c.onEvent(e => { if (e.type === "dev.status") setSt(e.status); }), [c]);
  useEffect(() => {
    if (!st?.running) return;
    const pull = () => void c.call("dev.logs", { since: next.current }).then(r => { next.current = r.next; if (r.items.length) setLog(l => [...r.items.reverse(), ...l].slice(0, 100)); }).catch(() => {});
    pull();
    const t = setInterval(pull, LOG_POLL_MS);
    return () => clearInterval(t);
  }, [c, st?.running]);

  const act = async <T,>(f: () => Promise<T>) => {
    setErr(null);
    try { return await f(); } catch (e) { setErr(e instanceof Error ? e.message : String(e)); return undefined; }
  };
  const conf = (patch: Partial<DevConfig>) => void act(() => c.call("dev.configure", { patch }).then(setSt));
  if (!st) return err ? <div className="tag r" role="alert">{err}</div> : <div className="muted">Reading the developer server…</div>;
  const cfg = st.config;
  const base = st.tunnel || st.domain || st.lan[0] || st.local;
  const curl = `curl ${base}/v1/chat/completions \\\n  -H "Authorization: Bearer YOUR_KEY" -H "Content-Type: application/json" \\\n  -d '{"model": "alpha", "messages": [{"role": "user", "content": "Hello Alpha"}]}'`;
  const py = `from openai import OpenAI\nclient = OpenAI(base_url="${base}/v1", api_key="YOUR_KEY")\nr = client.chat.completions.create(model="alpha", messages=[{"role": "user", "content": "Hello Alpha"}])\nprint(r.choices[0].message.content)`;

  return (
    <>
      <Sec title="Server" action={<span className="row" style={{ gap: 8 }}>
        <span className={`tag ${st.running ? "g" : ""}`} role="status" aria-label={st.running ? "Server running" : "Server stopped"}>
          <span className={st.running ? "dot run" : "dot"} /> {st.running ? `Running on :${cfg.port}` : "Stopped"}
        </span>
        <Switch label="Run the developer server" on={st.running} onChange={on => conf({ enabled: on })} />
      </span>}>
        <div className="muted" style={{ fontSize: 12.5, lineHeight: 1.55 }}>
          An OpenAI-compatible API any chat app, SDK or tool can use. The model <span className="mono">alpha</span> is Alpha itself, with its memory;
          {st.model ? <> the loaded model <span className="mono">{st.model}</span> is served as-is.</> : " load a model in Models to serve it as-is too."}
        </div>
        {err && <div className="tag r" role="alert" style={{ whiteSpace: "normal", alignSelf: "flex-start" }}>{err}</div>}
        {st.error && <div className="tag r" role="alert" style={{ whiteSpace: "normal", alignSelf: "flex-start" }}>{st.error}</div>}
        <Row title="Port" hint="Where the API and web chat listen."><Field label="Port" value={String(cfg.port)} width={90} onSave={v => conf({ port: Number(v) })} /></Row>
        <Row title="Serve on the local network" hint="Other devices on your Wi-Fi or LAN can reach Alpha. They always need an API key (or the web chat passcode).">
          <Switch label="Serve on the local network" on={cfg.lan} onChange={on => conf({ lan: on })} />
        </Row>
        <Row title="Require an API key on this computer too" hint="Off lets apps on this PC call without a key; other devices always need one.">
          <Switch label="Require an API key on this computer too" on={cfg.requireKey} onChange={on => conf({ requireKey: on })} />
        </Row>
        <Row title="Your domain" hint="Point a domain at this computer (a reverse proxy or a port forward to this port) and Alpha answers there.">
          <Field label="Domain" value={cfg.domain} width={220} placeholder="alpha.example.com" onSave={v => conf({ domain: v.trim() })} />
        </Row>
        <Row title="Public link with Cloudflare" hint={st.tunnelAvailable ? "A temporary https address on the internet, no domain or router setup needed." : "Install cloudflared to get a temporary public https address without a domain."}>
          <Switch label="Public link with Cloudflare" on={!!st.tunnel} disabled={!st.tunnelAvailable || !st.running} onChange={on => void act(() => c.call("dev.tunnel", { on }).then(setSt))} />
        </Row>
        {st.tunnelError && <div className="tag a" style={{ alignSelf: "flex-start" }}>{st.tunnelError}</div>}
        {st.running && (
          <div className="col" style={{ gap: 6 }} aria-label="Addresses">
            {[...st.lan.map(u => ["Local network (any device on your Wi-Fi)", u]), ["This computer", st.local], ...(st.domain ? [["Your domain", st.domain]] : []), ...(st.tunnel ? [["Public link", st.tunnel]] : [])].map(([k, u]) => (
              <div key={u} className="row dev-url"><span className="dim" style={{ width: 110, fontSize: 12 }}>{k}</span><span className="mono grow" style={{ fontSize: 12.5 }}>{u}/v1</span><Copy text={`${u}/v1`} label={`Copy ${k} address`} /></div>
            ))}
          </div>
        )}
      </Sec>

      <Sec title="Web chat">
        <Row title="Expose Web UI" hint="A chat page at the server's address where people on your network (or your domain) talk with Alpha.">
          <Switch label="Expose Web UI" on={cfg.webui} onChange={on => conf({ webui: on })} />
        </Row>
        <Row title="Passcode" hint={st.passcode ? "Visitors enter it once; leave blank and save to open the chat to anyone who can reach it." : "No passcode: anyone who can reach the address can chat."}>
          <Field label="Web chat passcode" type="password" value="" width={170} placeholder={st.passcode ? "•••••• (type to change)" : "none"} onSave={v => void act(() => c.call("dev.passcode", { value: v }).then(setSt))} />
        </Row>
        {cfg.webui && st.running && (
          <div className="row" style={{ gap: 8 }}><span className="mono grow" style={{ fontSize: 12.5 }}>{base}/</span><Copy text={`${base}/`} label="Copy web chat address" />
            <a className="btn sm" href={`${st.lan[0] || st.local}/`} target="_blank" rel="noreferrer"><Icon name="upright" size={13} /> Open</a></div>
        )}
      </Sec>

      <Sec title="API keys" action={
        <form className="row" style={{ gap: 6 }} onSubmit={e => { e.preventDefault(); void act(() => c.call("dev.keyCreate", { name: keyName || "key" })).then(k => { if (k) { setNewKey({ name: k.name, key: k.key }); setKeyName(""); void c.call("dev.status", {}).then(setSt); } }); }}>
          <input className="field" aria-label="New key name" placeholder="Name: my phone, Open WebUI…" value={keyName} onChange={e => setKeyName(e.target.value)} style={{ width: 200 }} />
          <button type="submit" className="btn sm pri"><Icon name="key" size={13} /> Create key</button>
        </form>}>
        {newKey && (
          <div className="card col" role="status" aria-label="New API key" style={{ padding: "10px 12px", gap: 6 }}>
            <b style={{ fontSize: 13 }}>Key "{newKey.name}" created. Copy it now: it is not shown again.</b>
            <div className="row" style={{ gap: 8 }}><span className="mono grow" style={{ fontSize: 12.5, overflowWrap: "anywhere" }}>{newKey.key}</span><Copy text={newKey.key} label="Copy the new key" />
              <button type="button" className="btn sm ghost" onClick={() => setNewKey(null)}>Done</button></div>
          </div>
        )}
        {st.keys.length === 0 && <div className="muted" style={{ fontSize: 12.5 }}>No keys yet. Create one for each app or device so you can revoke it alone.</div>}
        {st.keys.map(k => (
          <div key={k.id} className="sr" role="listitem" aria-label={`Key ${k.name}`}>
            <div className="t"><div>{k.name} <span className="mono dim" style={{ fontSize: 12 }}>{k.prefix}</span></div>
              <div>{k.requests} requests · {k.tokens.toLocaleString()} tokens · last used {ago(k.lastUsed)}</div></div>
            <button type="button" className="btn sm ghost" aria-label={`Revoke ${k.name}`} onClick={() => void act(() => c.call("dev.keyRevoke", { id: k.id }).then(setSt))}>Revoke</button>
          </div>
        ))}
      </Sec>

      <Sec title="Limits and memory">
        <Row title="Requests a minute" hint="Per key, or per device for the web chat. 0 means no limit."><Field label="Requests a minute" value={String(cfg.rate)} width={90} onSave={v => conf({ rate: Number(v) })} /></Row>
        <Row title="Allowed origins (CORS)" hint="Web pages that may call the API from a browser: * for any, or a comma-separated list. Blank allows none.">
          <Field label="Allowed origins" value={cfg.cors} width={220} onSave={v => conf({ cors: v.trim() })} />
        </Row>
        <Row title="Alpha remembers API chats" hint="What people tell Alpha through the API and web chat becomes told memory, like a session.">
          <Switch label="Alpha remembers API chats" on={cfg.remember} onChange={on => conf({ remember: on })} />
        </Row>
      </Sec>

      <Sec title="Use it from your app">
        <div className="muted" style={{ fontSize: 12.5 }}>Any OpenAI client works: set the base URL to the address above with <span className="mono">/v1</span>, the key you created, and the model <span className="mono">alpha</span>.</div>
        <div className="row" style={{ justifyContent: "space-between" }}><span className="label">curl</span><Copy text={curl} label="Copy curl example" /></div>
        <pre className="mdl-card" aria-label="curl example">{curl}</pre>
        <div className="row" style={{ justifyContent: "space-between" }}><span className="label">Python</span><Copy text={py} label="Copy Python example" /></div>
        <pre className="mdl-card" aria-label="Python example">{py}</pre>
      </Sec>

      <Sec title="Requests">
        {!st.running && <div className="muted" style={{ fontSize: 12.5 }}>Start the server to see requests here.</div>}
        {st.running && log.length === 0 && <div className="muted" style={{ fontSize: 12.5 }}>No requests yet.</div>}
        {log.length > 0 && (
          <div className="dev-log" role="table" aria-label="Request log">
            {log.map((r, i) => (
              <div key={`${r.at}-${i}`} role="row" className="row dev-log-row">
                <span className="dim mono">{new Date(r.at * 1000).toLocaleTimeString()}</span>
                <span className={`tag ${r.status < 300 ? "g" : r.status < 500 ? "a" : "r"}`}>{r.status}</span>
                <span className="mono grow" style={{ overflow: "hidden", textOverflow: "ellipsis" }}>{r.method} {r.path}{r.model ? ` · ${r.model}` : ""}</span>
                <span className="dim">{r.who || r.ip}</span>
                <span className="dim mono">{r.ms} ms{r.tokens ? ` · ${r.tokens} tok` : ""}</span>
              </div>
            ))}
          </div>
        )}
      </Sec>
    </>
  );
}

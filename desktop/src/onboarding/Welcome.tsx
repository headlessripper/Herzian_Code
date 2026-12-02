import { useEffect, useRef, useState } from "react";
import { Icon } from "@/lib/icons";
import { useBackend } from "@/rpc/BackendProvider";
import { useProfile } from "@/store/profile";
import { useUi } from "@/store/ui";

/** First run: who is using Herzian Code. Everything stays on this computer; skipping keeps the Windows account's name. */
export function Welcome() {
  const c = useBackend();
  const p = useProfile(s => s.p);
  const put = useProfile(s => s.put);
  const [name, setName] = useState(p?.name ?? "");
  const [callMe, setCallMe] = useState("");
  const [email, setEmail] = useState("");
  const [role, setRole] = useState("");
  const [busy, setBusy] = useState(false);
  const first = useRef<HTMLInputElement>(null);
  useEffect(() => {
    first.current?.focus();
    useUi.setState(s => ({ modals: s.modals + 1 }));
    return () => useUi.setState(s => ({ modals: Math.max(0, s.modals - 1) }));
  }, []);
  if (!p) return null;
  const words = name.trim().split(/[\s._-]+/).filter(Boolean);
  const letters = words.length ? (words[0][0] + (words.length > 1 ? words[words.length - 1][0] : "")).toUpperCase() : "?";
  const finish = async (skip: boolean) => {
    setBusy(true);
    try {
      put(await c.call("profile.set", skip ? { onboarded: true }
        : { patch: { name: name.trim(), callMe: callMe.trim() || words[0] || "", email: email.trim(), role: role.trim() }, onboarded: true }));
    } finally { setBusy(false); }
  };
  return (
    <>
      <div className="scrim confirm-scrim" aria-hidden />
      <form className="confirm welcome" role="dialog" aria-modal="true" aria-label="Welcome to Herzian Code"
        onSubmit={e => { e.preventDefault(); if (name.trim()) void finish(false); }}>
        <div className="row" style={{ gap: 14, alignItems: "center" }}>
          <span className="me welcome-me" aria-label={`Your initials ${letters}`}>{letters}</span>
          <div className="col" style={{ gap: 2 }}>
            <h3 style={{ margin: 0 }}>Welcome to Herzian Code</h3>
            <span className="muted" style={{ fontSize: 13 }}>Tell Herzian who you are. This stays on this computer.</span>
          </div>
        </div>
        <label className="welcome-f">Your name
          <input ref={first} className="field" value={name} onChange={e => setName(e.target.value)} placeholder={p.systemName || "Your name"} required />
        </label>
        <label className="welcome-f">What should Herzian call you? <span className="muted">(optional)</span>
          <input className="field" value={callMe} onChange={e => setCallMe(e.target.value)} placeholder={words[0] || "First name"} />
        </label>
        <label className="welcome-f">Email <span className="muted">(optional, for your own records and commits)</span>
          <input className="field" type="email" value={email} onChange={e => setEmail(e.target.value)} placeholder="you@example.com" />
        </label>
        <label className="welcome-f">What do you mostly work on? <span className="muted">(optional)</span>
          <input className="field" value={role} onChange={e => setRole(e.target.value)} placeholder="Web apps, research, 3D, data…" />
        </label>
        <div className="row" style={{ justifyContent: "space-between", marginTop: 18 }}>
          <button type="button" className="btn ghost" disabled={busy} onClick={() => void finish(true)}>Skip, use {p.systemName || "my account"}</button>
          <button type="submit" className="btn pri" disabled={busy || !name.trim()}><Icon name="check" size={15} /> Get started</button>
        </div>
      </form>
    </>
  );
}

"""The web chat the developer server shows at / when "Expose Web UI" is on: one self-contained page where people
talk with Alpha, in Herzian Code's own look (the Ember theme, the serif alpha mark, the mind's teal ring). It needs no
CDN: the fonts load from Google when the internet is there and fall back to the system's otherwise.
Conversations stay in the visitor's browser.

It runs on the same runtime as the app: attachments (files, images, paste, drop) go to the server, which reads them
with the app's digest (window-sized, big documents read in parts, images described by the vision specialist when the
model cannot see), and voice uses the browser's own speech recognition (talk) and speech synthesis (read replies
aloud), so it works on a phone without installing anything."""

PAGE = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="theme-color" content="#09090B">
<title>Alpha</title>
<link rel="icon" href="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 64 64'%3E%3Cdefs%3E%3ClinearGradient id='g' x1='0' y1='0' x2='1' y2='1'%3E%3Cstop offset='0' stop-color='%23F5B544'/%3E%3Cstop offset='1' stop-color='%23F97362'/%3E%3C/linearGradient%3E%3C/defs%3E%3Crect width='64' height='64' rx='16' fill='url(%23g)'/%3E%3Ctext x='32' y='45' font-family='Georgia,serif' font-size='40' text-anchor='middle' fill='%23140B05'%3E%CE%B1%3C/text%3E%3C/svg%3E">
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Instrument+Sans:wght@400;500;600&family=Instrument+Serif&family=JetBrains+Mono:wght@400;500&display=swap">
<style>
:root {
  --page:#050507; --bg:#09090B; --rail:#0C0C0F; --panel:#0E0E11; --card:#141418; --field:#121216; --raised:#18181D; --hover:#1A1A1F; --well:#0B0B0E;
  --line:#18181D; --line-2:#1E1E24; --line-3:#2A2A31; --text:#F4F4F5; --text-2:#A1A1AA; --text-3:#71717A;
  --acc:#F5B544; --acc-2:#F7C66E; --acc-3:#FAD7A0; --acc-bg:#2A2012; --acc-line:#3A2C17; --grad:linear-gradient(135deg,#F5B544,#F97362); --on-acc:#140B05;
  --mind:#2DD4BF; --mind-bg:#0E2A27; --bad:#FB7185; --bad-bg:#2A1418; --hero-tint:#2E1D10; --seg:#1E1E24;
  --sans:'Instrument Sans',system-ui,-apple-system,'Segoe UI',sans-serif; --serif:'Instrument Serif',Georgia,serif; --mono:'JetBrains Mono',ui-monospace,Consolas,monospace;
  --glow:0 0 0 4px color-mix(in srgb,var(--acc) 9%,transparent);
}
@media (prefers-color-scheme: light) { :root {
  --page:#E9E7E2; --bg:#F7F6F3; --rail:#EFEEEA; --panel:#FBFAF8; --card:#FFFFFF; --field:#F2F1ED; --raised:#EAE8E3; --hover:#E7E5DF; --well:#FFFFFF;
  --line:#E6E4DE; --line-2:#DEDBD4; --line-3:#CFCBC2; --text:#18181B; --text-2:#52525B; --text-3:#71717A;
  --acc:#D9861C; --acc-2:#C47A16; --acc-3:#8F5208; --acc-bg:#FBEBD3; --acc-line:#F1D3A6; --grad:linear-gradient(135deg,#F2A93B,#F2705E); --on-acc:#1C0F04;
  --mind:#0F9E8E; --mind-bg:#D7F3EF; --bad:#E11D48; --bad-bg:#FDE7EA; --hero-tint:#FCE3C4; --seg:#E2DFD8;
} }
* { box-sizing: border-box; }
html, body { height: 100%; margin: 0; }
body { background: var(--bg); color: var(--text); font: 15px/1.6 var(--sans); -webkit-font-smoothing: antialiased; display: flex; overflow: hidden; }
button { font: inherit; color: inherit; cursor: pointer; }
a { color: var(--acc-2); }
.logo { width: 34px; height: 34px; border-radius: 10px; background: var(--grad); color: var(--on-acc); display: grid; place-items: center; font: 400 24px/1 var(--serif); padding-bottom: 3px; flex: none; }

/* the rail of chats */
aside { width: 272px; flex: none; background: var(--rail); border-right: 1px solid var(--line); display: flex; flex-direction: column; padding: 16px 12px 14px; gap: 14px; z-index: 5; }
.brand { display: flex; align-items: center; gap: 11px; padding: 0 4px; }
.brand b { display: block; font: 400 22px/1 var(--serif); letter-spacing: .01em; }
.brand span.sub { display: block; font-size: 11.5px; color: var(--text-3); letter-spacing: .04em; text-transform: uppercase; margin-top: 3px; }
.new { display: flex; align-items: center; gap: 8px; border: 1px solid var(--acc-line); background: var(--acc-bg); color: var(--acc-3); border-radius: 11px; padding: 10px 12px; font-weight: 500; }
.new:hover { border-color: var(--acc); }
.new svg { width: 16px; height: 16px; }
.label { font-size: 11px; color: var(--text-3); text-transform: uppercase; letter-spacing: .06em; padding: 0 8px; }
.list { flex: 1; overflow: auto; display: flex; flex-direction: column; gap: 2px; margin: -6px -4px 0; padding: 0 4px; }
.item { position: relative; border: 0; background: none; text-align: left; padding: 8px 30px 8px 10px; border-radius: 9px; color: var(--text-2); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-size: 13.5px; }
.item:hover { background: var(--hover); color: var(--text); }
.item.on { background: var(--raised); color: var(--text); }
.item .x { position: absolute; right: 6px; top: 50%; transform: translateY(-50%); width: 20px; height: 20px; border-radius: 6px; display: none; place-items: center; color: var(--text-3); }
.item:hover .x, .item.on .x { display: grid; }
.item .x:hover { background: var(--line-3); color: var(--text); }
.foot { display: flex; gap: 10px; align-items: center; color: var(--text-3); font-size: 12px; line-height: 1.45; padding: 10px 8px 0; border-top: 1px solid var(--line); }
.mind-dot { width: 8px; height: 8px; border-radius: 50%; background: var(--mind); box-shadow: 0 0 0 4px var(--mind-bg); flex: none; }

/* the conversation */
main { flex: 1; display: flex; flex-direction: column; min-width: 0; background: var(--bg); position: relative; }
header { display: none; padding: 10px 14px; border-bottom: 1px solid var(--line); align-items: center; gap: 10px; background: var(--rail); }
header b { font: 400 20px/1 var(--serif); }
.ib { border: 0; background: none; width: 34px; height: 34px; border-radius: 9px; display: grid; place-items: center; color: var(--text-2); }
.ib:hover { background: var(--hover); color: var(--text); }
.ib svg { width: 18px; height: 18px; }
#log { flex: 1; overflow-y: auto; overflow-x: hidden; padding: 34px 18px 16px; scroll-behavior: smooth; }
.wrap { max-width: 800px; margin: 0 auto; display: flex; flex-direction: column; gap: 26px; }
.msg { display: flex; gap: 14px; animation: rise .22s ease-out; }
@keyframes rise { from { opacity: 0; transform: translateY(6px); } }
.av { position: relative; width: 32px; height: 32px; flex: none; border-radius: 50%; display: grid; place-items: center; background: var(--panel); border: 1px solid var(--line-2); font: 400 19px/1 var(--serif); color: var(--acc-2); padding-bottom: 2px; }
.av::before { content: ""; position: absolute; inset: -4px; border-radius: 50%; background: conic-gradient(var(--mind) 0 72%, var(--seg) 72% 100%);
  -webkit-mask: radial-gradient(farthest-side, transparent calc(100% - 2px), #000 calc(100% - 2px)); mask: radial-gradient(farthest-side, transparent calc(100% - 2px), #000 calc(100% - 2px)); }
.av.think::before { animation: spin 1.1s linear infinite; }
@keyframes spin { to { transform: rotate(360deg); } }
.msg .body { min-width: 0; flex: 1; padding-top: 4px; overflow-wrap: anywhere; }
.who { font-size: 12px; color: var(--text-3); margin-bottom: 4px; display: flex; gap: 8px; align-items: center; }
.who b { color: var(--text-2); font-weight: 600; }
.msg.user { justify-content: flex-end; }
.msg.user .body { flex: 0 1 auto; max-width: 82%; background: var(--card); border: 1px solid var(--line-2); padding: 10px 15px; border-radius: 16px 16px 4px 16px; padding-top: 10px; }
.body > :first-child { margin-top: 0; } .body > :last-child { margin-bottom: 0; }
.body p { margin: .65em 0; }
.body h1, .body h2, .body h3 { line-height: 1.3; margin: 1.2em 0 .5em; font-weight: 600; }
.body h1 { font: 400 28px/1.2 var(--serif); } .body h2 { font-size: 1.2em; } .body h3 { font-size: 1.05em; }
.body ul, .body ol { padding-left: 1.4em; margin: .6em 0; } .body li { margin: .2em 0; }
.body blockquote { margin: .8em 0; padding: .4em 1em; border-left: 3px solid var(--acc-line); color: var(--text-2); background: color-mix(in srgb, var(--acc) 5%, transparent); border-radius: 0 8px 8px 0; }
.body table { border-collapse: collapse; font-size: 14px; margin: .8em 0; display: block; overflow-x: auto; }
.body th, .body td { border: 1px solid var(--line-2); padding: 6px 11px; text-align: left; } .body th { background: var(--field); font-weight: 600; }
code { font: .88em var(--mono); background: var(--field); border: 1px solid var(--line-2); padding: 1px 6px; border-radius: 6px; }
.code { position: relative; margin: .8em 0; border: 1px solid var(--line-2); border-radius: 12px; background: var(--well); overflow: hidden; }
.code .bar { display: flex; align-items: center; justify-content: space-between; padding: 6px 8px 6px 14px; border-bottom: 1px solid var(--line); font: 11.5px var(--mono); color: var(--text-3); background: var(--panel); }
.code .bar button { border: 0; background: none; color: var(--text-3); font: 11.5px var(--sans); padding: 3px 8px; border-radius: 6px; }
.code .bar button:hover { background: var(--hover); color: var(--text); }
.code pre { margin: 0; padding: 13px 15px; overflow: auto; font: 13px/1.6 var(--mono); }
.code pre code { background: none; border: 0; padding: 0; font-size: inherit; }
.err { color: var(--bad); background: var(--bad-bg); border-radius: 10px; padding: 8px 12px; }
.typing { display: inline-flex; gap: 5px; padding: 8px 0; } .typing i { width: 7px; height: 7px; border-radius: 50%; background: var(--mind); animation: blink 1.2s infinite; }
.typing i:nth-child(2) { animation-delay: .15s; } .typing i:nth-child(3) { animation-delay: .3s; }
@keyframes blink { 0%, 80%, 100% { opacity: .2; transform: scale(.8); } 40% { opacity: 1; transform: none; } }

/* the empty state: Alpha's hero */
.hero { position: relative; margin: 9vh auto 0; max-width: 680px; text-align: center; display: flex; flex-direction: column; align-items: center; gap: 14px; }
.hero::before { content: ""; position: absolute; inset: -120px -200px auto; height: 360px; z-index: -1; pointer-events: none;
  background: radial-gradient(50% 60% at 50% 40%, color-mix(in srgb, var(--hero-tint) 90%, transparent), transparent 70%); }
.hero .mark { position: relative; width: 68px; height: 68px; border-radius: 50%; display: grid; place-items: center; background: var(--panel); border: 1px solid var(--line-2);
  box-shadow: 0 20px 50px rgba(0,0,0,.35), 0 0 40px color-mix(in srgb, var(--acc) 22%, transparent); font: 400 40px/1 var(--serif); color: var(--acc-2); padding-bottom: 4px; }
.hero .mark::before { content: ""; position: absolute; inset: -6px; border-radius: 50%; background: conic-gradient(var(--mind) 0 64%, var(--seg) 64% 100%);
  -webkit-mask: radial-gradient(farthest-side, transparent calc(100% - 3px), #000 calc(100% - 3px)); mask: radial-gradient(farthest-side, transparent calc(100% - 3px), #000 calc(100% - 3px)); }
.hero h1 { margin: 10px 0 0; font: 400 clamp(32px, 5vw, 44px)/1.1 var(--serif); letter-spacing: -.01em; }
.hero p { margin: 0; color: var(--text-2); max-width: 470px; }
.ideas { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 10px; width: 100%; margin-top: 18px; }
.idea { text-align: left; border: 1px solid var(--line-2); background: var(--panel); border-radius: 13px; padding: 12px 14px; color: var(--text-2); font-size: 13.5px; line-height: 1.45; transition: border-color .15s, transform .15s; }
.idea b { display: block; color: var(--text); font-weight: 500; margin-bottom: 2px; }
.idea:hover { border-color: var(--acc-line); transform: translateY(-1px); }

/* the composer: as in the app */
form { padding: 10px 18px calc(16px + env(safe-area-inset-bottom)); }
.box { max-width: 800px; margin: 0 auto; display: flex; flex-direction: column; gap: 10px; background: var(--well); border: 1px solid var(--line-3); border-radius: 18px; padding: 12px 12px 10px 16px; transition: border-color .15s, box-shadow .15s; }
.box:focus-within { border-color: var(--acc-line); box-shadow: var(--glow); }
textarea { width: 100%; border: 0; outline: 0; resize: none; background: transparent; color: var(--text); font: 15px/1.5 var(--sans); max-height: 220px; padding: 2px 0; }
textarea::placeholder { color: var(--text-3); }
.row { display: flex; align-items: center; gap: 8px; }
.hint { font-size: 11.5px; color: var(--text-3); }
.send { margin-left: auto; border: 0; background: var(--grad); color: var(--on-acc); border-radius: 11px; height: 36px; padding: 0 14px; font-weight: 600; display: inline-flex; align-items: center; gap: 6px; }
.send svg { width: 16px; height: 16px; }
.send:disabled { opacity: .45; cursor: default; }
.send.stop { background: var(--raised); color: var(--text); border: 1px solid var(--line-3); }
.ib.on { color: var(--acc); background: var(--acc-bg); }
.ib.rec { color: var(--bad); background: var(--bad-bg); animation: pulse 1.2s infinite; }
@keyframes pulse { 50% { opacity: .55; } }
.chips { display: flex; flex-wrap: wrap; gap: 6px; }
.chips:empty { display: none; }
.chip { display: inline-flex; align-items: center; gap: 6px; background: var(--raised); border: 1px solid var(--line-3); border-radius: 9px; padding: 3px 6px 3px 8px; font-size: 12.5px; max-width: 240px; }
.chip span { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.chip img { width: 22px; height: 22px; object-fit: cover; border-radius: 5px; }
.chip button { border: 0; background: none; color: var(--text-3); padding: 0 2px; }
.att { font-size: 12px; color: var(--text-3); margin-top: 4px; }
main.drag .box { border-color: var(--acc); box-shadow: var(--glow); }

/* the passcode gate */
.gate { position: fixed; inset: 0; z-index: 20; background: var(--bg); display: grid; place-items: center; padding: 20px; }
.gate .card { background: var(--panel); border: 1px solid var(--line-2); border-radius: 18px; padding: 28px; width: min(360px, 100%); display: flex; flex-direction: column; gap: 14px; box-shadow: 0 40px 120px rgba(0,0,0,.45); }
.gate input { font: inherit; padding: 11px 13px; border-radius: 11px; border: 1px solid var(--line-3); background: var(--field); color: var(--text); outline: 0; }
.gate input:focus { border-color: var(--acc-line); box-shadow: var(--glow); }
.gate .send { margin: 0; justify-content: center; height: 42px; }
.gate .muted { color: var(--text-2); font-size: 14px; }

.scrim { display: none; }
@media (max-width: 760px) {
  aside { position: fixed; inset: 0 auto 0 0; transform: translateX(-100%); transition: transform .2s ease; box-shadow: 0 0 60px rgba(0,0,0,.5); }
  body.drawer aside { transform: none; }
  body.drawer .scrim { display: block; position: fixed; inset: 0; background: rgba(0,0,0,.45); z-index: 4; }
  header { display: flex; }
  .ideas { grid-template-columns: 1fr; }
  #log { padding: 22px 14px 10px; }
  .msg.user .body { max-width: 90%; }
  .hint { display: none; }
}
</style>
</head>
<body>
<aside>
  <div class="brand"><span class="logo">&#945;</span><span><b>Alpha</b><span class="sub">a synthetic mind</span></span></div>
  <button class="new" id="new"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><path d="M12 5v14M5 12h14"/></svg>New chat</button>
  <span class="label">Chats</span>
  <div class="list" id="list"></div>
  <div class="foot"><span class="mind-dot"></span><span id="foot">Chats stay in this browser. Alpha remembers what it is told.</span></div>
</aside>
<div class="scrim" id="scrim"></div>
<main>
  <header>
    <button class="ib" id="menu" aria-label="Chats"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><path d="M4 7h16M4 12h16M4 17h10"/></svg></button>
    <span class="logo" style="width:28px;height:28px;font-size:20px;border-radius:8px">&#945;</span><b>Alpha</b><span style="flex:1"></span>
    <button class="ib" id="new2" aria-label="New chat"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><path d="M12 5v14M5 12h14"/></svg></button>
  </header>
  <div id="log"><div class="wrap" id="msgs"></div></div>
  <form id="f"><div class="box">
    <div class="chips" id="chips"></div>
    <textarea id="t" rows="1" placeholder="Message Alpha" autofocus></textarea>
    <div class="row">
      <input type="file" id="file" multiple hidden>
      <button class="ib" id="attach" type="button" aria-label="Attach files" title="Attach files (or paste, or drop)"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" width="18" height="18"><path d="M21 12.5l-8.5 8.5a5 5 0 01-7-7l9-9a3.5 3.5 0 015 5l-9 9a2 2 0 01-3-3l8.5-8.5"/></svg></button>
      <button class="ib" id="mic" type="button" aria-label="Talk" title="Talk (speech to text)"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" width="18" height="18"><rect x="9" y="3" width="6" height="11" rx="3"/><path d="M5 11a7 7 0 0014 0M12 18v3"/></svg></button>
      <button class="ib" id="speak" type="button" aria-label="Read replies aloud" title="Read replies aloud"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" width="18" height="18"><path d="M11 5L6 9H3v6h3l5 4zM15.5 8.5a5 5 0 010 7M18.5 5.5a9 9 0 010 13"/></svg></button>
      <span class="hint">Enter to send &middot; Shift+Enter for a new line</span>
      <button class="send" id="s" type="submit">Send <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 19V5M5 12l7-7 7 7"/></svg></button></div>
  </div></form>
</main>
<script>
(() => {
  const $ = id => document.getElementById(id);
  const store = { get(k, d) { try { const v = localStorage.getItem(k); return v == null ? d : JSON.parse(v); } catch { return d; } },
                  set(k, v) { try { localStorage.setItem(k, JSON.stringify(v)); } catch {} } };
  let chats = store.get("alpha.chats", []), cur = store.get("alpha.cur", null), code = store.get("alpha.code", ""), busy = false, ctl = null;
  let pending = [], speak = store.get("alpha.speak", false), rec = null;
  const MAX_MB = 20;
  function chips() {
    const c = $("chips"); c.innerHTML = "";
    pending.forEach((f, k) => {
      const d = document.createElement("span"); d.className = "chip";
      d.innerHTML = (f.data.startsWith("data:image/") ? '<img alt="" src="' + f.data + '">' : "") + "<span>" + esc(f.name) + '</span><button type="button" aria-label="Remove">&times;</button>';
      d.querySelector("button").onclick = () => { pending.splice(k, 1); chips(); }; c.appendChild(d);
    });
  }
  function addFiles(list) {
    [...list].forEach(file => {
      if (file.size > MAX_MB * 1048576) { alert(file.name + " is over " + MAX_MB + " MB"); return; }
      const r = new FileReader(); r.onload = () => { pending.push({ name: file.name || "pasted.png", data: r.result }); chips(); }; r.readAsDataURL(file);
    });
  }
  function say(text) {
    if (!speak || !window.speechSynthesis || !text) return;
    speechSynthesis.cancel();
    const plain = text.replace(/```[\s\S]*?```/g, " (code) ").replace(/[*_`#>|]/g, "");
    speechSynthesis.speak(new SpeechSynthesisUtterance(plain.slice(0, 4000)));
  }
  const chat = () => chats.find(c => c.id === cur);
  const save = () => { store.set("alpha.chats", chats.slice(0, 50)); store.set("alpha.cur", cur); };
  const esc = s => s.replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  const IDEAS = [["Think something through", "Help me decide between two job offers"], ["Explain", "How does memory consolidation work during sleep?"],
                 ["Write", "Draft a short, warm note thanking a mentor"], ["Code", "Write an animated analog clock in one HTML file"]];

  // Markdown, safely: everything is escaped first; only the marks below become tags.
  function inline(s) {
    return s.replace(/`([^`]+)`/g, (_, c) => "<code>" + c + "</code>")
      .replace(/\*\*([^*]+)\*\*/g, "<b>$1</b>").replace(/(^|[^*])\*([^*\n]+)\*/g, "$1<i>$2</i>")
      .replace(/\[([^\]]+)\]\((https?:\/\/[^)\s]+)\)/g, '<a href="$2" target="_blank" rel="noopener noreferrer">$1</a>');
  }
  function blocks(text) {
    const out = [], lines = text.split("\n");
    for (let i = 0; i < lines.length;) {
      const l = lines[i];
      if (!l.trim()) { i++; continue; }
      let m;
      if ((m = /^(#{1,3})\s+(.*)$/.exec(l))) { out.push("<h" + m[1].length + ">" + inline(m[2]) + "</h" + m[1].length + ">"); i++; continue; }
      if (/^>\s?/.test(l)) { const q = []; while (i < lines.length && /^>\s?/.test(lines[i])) q.push(lines[i++].replace(/^>\s?/, "")); out.push("<blockquote>" + blocks(q.join("\n")) + "</blockquote>"); continue; }
      if (/^\s*([-*+]|\d+[.)])\s+/.test(l)) {
        const ordered = /^\s*\d/.test(l), items = [];
        while (i < lines.length && /^\s*([-*+]|\d+[.)])\s+/.test(lines[i])) items.push(lines[i++].replace(/^\s*([-*+]|\d+[.)])\s+/, ""));
        out.push((ordered ? "<ol>" : "<ul>") + items.map(x => "<li>" + inline(x) + "</li>").join("") + (ordered ? "</ol>" : "</ul>")); continue;
      }
      if (l.includes("|") && i + 1 < lines.length && /^\s*\|?\s*:?-{2,}/.test(lines[i + 1])) {
        const cells = r => r.trim().replace(/^\||\|$/g, "").split("|").map(c => inline(c.trim()));
        const head = cells(l); i += 2; const rows = [];
        while (i < lines.length && lines[i].includes("|")) rows.push(cells(lines[i++]));
        out.push("<table><tr>" + head.map(h => "<th>" + h + "</th>").join("") + "</tr>" + rows.map(r => "<tr>" + r.map(c => "<td>" + c + "</td>").join("") + "</tr>").join("") + "</table>"); continue;
      }
      const p = []; while (i < lines.length && lines[i].trim() && !/^(#{1,3}\s|>|\s*([-*+]|\d+[.)])\s)/.test(lines[i])) p.push(lines[i++]);
      out.push("<p>" + inline(p.join("<br>")) + "</p>");
    }
    return out.join("");
  }
  function md(s) {
    const parts = s.split(/```([\w+#.-]*)\n?([\s\S]*?)(?:```|$)/g); let out = "";
    for (let i = 0; i < parts.length; i += 3) {
      out += blocks(esc(parts[i]));
      if (i + 2 < parts.length) out += '<div class="code"><div class="bar"><span>' + (esc(parts[i + 1]) || "code") + '</span><button type="button" data-copy>Copy</button></div><pre><code>' + esc(parts[i + 2]) + "</code></pre></div>";
    }
    return out;
  }
  function render() {
    const list = $("list"); list.innerHTML = "";
    chats.forEach(c => {
      const b = document.createElement("button"); b.className = "item" + (c.id === cur ? " on" : ""); b.textContent = c.title || "New chat";
      b.onclick = () => { cur = c.id; save(); render(); document.body.classList.remove("drawer"); };
      const x = document.createElement("span"); x.className = "x"; x.title = "Delete"; x.innerHTML = "&times;";
      x.onclick = e => { e.stopPropagation(); chats = chats.filter(y => y.id !== c.id); if (cur === c.id) cur = chats[0] ? chats[0].id : null; save(); render(); };
      b.appendChild(x); list.appendChild(b);
    });
    const c = chat(), m = $("msgs");
    if (!c || !c.messages.length) {
      const h = new Date().getHours(), hi = h < 5 ? "Still up?" : h < 12 ? "Good morning" : h < 18 ? "Good afternoon" : "Good evening";
      m.innerHTML = '<div class="hero"><span class="mark">&#945;</span><h1>' + hi + '. What\'s on your mind?</h1><p>Alpha is a synthetic mind with its own memory: it learns from what you tell it and remembers it next time.</p><div class="ideas">' +
        IDEAS.map(([t, q]) => '<button type="button" class="idea" data-q="' + esc(q) + '"><b>' + t + "</b>" + esc(q) + "</button>").join("") + "</div></div>";
      return;
    }
    m.innerHTML = c.messages.map((x, k) => {
      if (x.role === "user") return '<div class="msg user"><div class="body">' + md(x.content) + (x.files && x.files.length ? '<div class="att">&#128206; ' + x.files.map(esc).join(", ") + "</div>" : "") + "</div></div>";
      const last = k === c.messages.length - 1, thinking = busy && last;
      return '<div class="msg alpha"><span class="av' + (thinking ? " think" : "") + '">&#945;</span><div class="body"><div class="who"><b>Alpha</b></div>' +
        (x.error ? '<div class="err">' + esc(x.content) + "</div>" : x.content ? md(x.content) : '<span class="typing"><i></i><i></i><i></i></span>') + "</div></div>";
    }).join("");
    const log = $("log"); log.scrollTop = log.scrollHeight;
  }
  function fresh() { const c = { id: Date.now().toString(36), title: "", messages: [] }; chats.unshift(c); cur = c.id; save(); render(); $("t").focus(); document.body.classList.remove("drawer"); }
  function setBusy(on) {
    busy = on; const s = $("s");
    s.classList.toggle("stop", on);
    s.innerHTML = on ? "Stop" : 'Send <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 19V5M5 12l7-7 7 7"/></svg>';
  }
  async function send(text) {
    if (!chat()) fresh();
    const files = pending; pending = []; chips();
    const c = chat(); c.messages.push({ role: "user", content: text, files: files.map(f => f.name) }); if (!c.title) c.title = text.slice(0, 48);
    const a = { role: "assistant", content: "" }; c.messages.push(a); setBusy(true); save(); render();
    ctl = new AbortController();
    try {
      const r = await fetch("/ui/chat", { method: "POST", signal: ctl.signal, headers: { "Content-Type": "application/json", "X-Alpha-Passcode": code },
        body: JSON.stringify({ stream: true, attachments: files, messages: c.messages.filter(x => !x.error && x !== a).map(x => ({ role: x.role, content: x.content })) }) });
      if (r.status === 401) { c.messages.splice(-2, 2); save(); setBusy(false); render(); gate(true); return; }
      if (!r.ok) { const j = await r.json().catch(() => ({})); throw new Error((j.error && j.error.message) || r.statusText); }
      const rd = r.body.getReader(), dec = new TextDecoder(); let buf = "";
      for (;;) {
        const { value, done } = await rd.read(); if (done) break;
        buf += dec.decode(value, { stream: true }); const lines = buf.split("\n"); buf = lines.pop();
        for (const l of lines) { if (!l.startsWith("data: ") || l === "data: [DONE]") continue;
          try { const d = JSON.parse(l.slice(6)).choices[0].delta; if (d.content) { a.content += d.content; render(); } } catch {} }
      }
    } catch (e) {
      if (e.name === "AbortError") { if (!a.content) a.content = "(stopped)"; }
      else { a.content = "Alpha could not answer: " + e.message; a.error = true; }
    }
    finally { ctl = null; setBusy(false); save(); render(); if (!a.error) say(a.content); }
  }
  function gate(wrong) {
    const g = document.createElement("div"); g.className = "gate";
    g.innerHTML = '<div class="card"><div class="brand"><span class="logo">&#945;</span><span><b>Alpha</b><span class="sub">a synthetic mind</span></span></div><span class="muted">' +
      (wrong ? "That passcode did not work. Try again." : "This chat is private. Enter the passcode its owner gave you.") +
      '</span><input type="password" placeholder="Passcode" autofocus><button class="send" type="button">Enter</button></div>';
    document.body.appendChild(g); const i = g.querySelector("input"); i.focus();
    const go = () => { code = i.value; store.set("alpha.code", code); g.remove(); }; g.querySelector("button").onclick = go; i.onkeydown = e => { if (e.key === "Enter") go(); };
  }
  $("msgs").onclick = e => {
    const idea = e.target.closest("[data-q]"); if (idea) { $("t").value = idea.dataset.q; $("t").focus(); $("t").oninput(); return; }
    const cp = e.target.closest("[data-copy]"); if (cp) { const t = cp.closest(".code").querySelector("code").textContent;
      (navigator.clipboard ? navigator.clipboard.writeText(t) : Promise.reject()).then(() => { cp.textContent = "Copied"; setTimeout(() => cp.textContent = "Copy", 1200); }).catch(() => {}); }
  };
  $("attach").onclick = () => $("file").click();
  $("file").onchange = e => { addFiles(e.target.files); e.target.value = ""; };
  $("t").onpaste = e => { const fs = [...(e.clipboardData || {}).files || []]; if (fs.length) { e.preventDefault(); addFiles(fs); } };
  const mainEl = document.querySelector("main");
  mainEl.ondragover = e => { e.preventDefault(); mainEl.classList.add("drag"); };
  mainEl.ondragleave = () => mainEl.classList.remove("drag");
  mainEl.ondrop = e => { e.preventDefault(); mainEl.classList.remove("drag"); addFiles(e.dataTransfer.files); };
  const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (!SR) $("mic").style.display = "none";
  $("mic").onclick = () => {
    if (rec) { rec.stop(); return; }
    rec = new SR(); rec.interimResults = true; rec.continuous = false; rec.lang = navigator.language || "en-US";
    const base = $("t").value ? $("t").value + " " : "";
    rec.onresult = ev => { let t = ""; for (const r of ev.results) t += r[0].transcript; $("t").value = base + t; $("t").oninput();
      if (ev.results[ev.results.length - 1].isFinal && store.get("alpha.voiceSend", true)) { rec.stop(); setTimeout(() => $("f").requestSubmit(), 150); } };
    rec.onend = () => { rec = null; $("mic").classList.remove("rec"); };
    rec.onerror = () => { rec = null; $("mic").classList.remove("rec"); };
    $("mic").classList.add("rec"); rec.start();
  };
  if (!window.speechSynthesis) $("speak").style.display = "none";
  $("speak").classList.toggle("on", speak);
  $("speak").onclick = () => { speak = !speak; store.set("alpha.speak", speak); $("speak").classList.toggle("on", speak); if (!speak && window.speechSynthesis) speechSynthesis.cancel(); };
  $("f").onsubmit = e => { e.preventDefault(); if (busy) { if (ctl) ctl.abort(); return; } const v = $("t").value.trim() || (pending.length ? "(see the attached)" : ""); if (!v) return; $("t").value = ""; $("t").style.height = ""; send(v); };
  $("t").onkeydown = e => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); if (!busy) $("f").requestSubmit(); } };
  $("t").oninput = () => { $("t").style.height = ""; $("t").style.height = Math.min(220, $("t").scrollHeight) + "px"; };
  $("new").onclick = fresh; $("new2").onclick = fresh;
  $("menu").onclick = () => document.body.classList.toggle("drawer"); $("scrim").onclick = () => document.body.classList.remove("drawer");
  fetch("/ui/info").then(r => r.json()).then(i => { if (i.passcode && !code) gate(false); if (i.model) $("foot").textContent = "Thinking with " + i.model + ". Chats stay in this browser."; }).catch(() => {});
  render();
})();
</script>
</body>
</html>
"""

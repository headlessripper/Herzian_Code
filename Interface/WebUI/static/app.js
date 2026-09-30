// Alpha's interface: subscribe to the mind's event stream, build the conversation,
// and let the header reflect state (bars) and mood (accent color).
function assembleReply(deltas, done) {
  // The reply_done payload is authoritative; deltas are the live-typing preview.
  return (done != null && done !== "") ? done : deltas.join("");
}

if (typeof document !== "undefined") {
(function () {
  const stream = document.getElementById("stream");
  const root = document.documentElement;
  const app = document.getElementById("app");
  const stateEl = document.getElementById("state");
  const moodEl = document.getElementById("mood");

  let openReply = null;   // the Alpha turn currently being streamed, or null

  function scrollToBottom() {
    stream.scrollTo({
      top: stream.scrollHeight,
      behavior: "smooth"
    });
  }

  function turn(who) {
    const t = document.createElement("div"); t.className = "turn";
    const m = document.createElement("div"); m.className = "margin";
    const c = document.createElement("div");
    c.innerHTML = '<div class="who"></div><div class="body"></div>';
    c.querySelector(".who").textContent = who;
    t.appendChild(m); t.appendChild(c);
    stream.appendChild(t);
    scrollToBottom();
    return { row: t, margin: m, body: c.querySelector(".body") };
  }

  function youSaid(text) {
    const t = turn("You"); t.body.classList.add("you"); t.body.textContent = text;
  }

  function ensureOpenReply() {
    if (!openReply) {
      openReply = turn("Alpha");
      openReply.cursor = document.createElement("span");
      openReply.cursor.className = "cursor";
      openReply.body.appendChild(openReply.cursor);
      openReply.acc = [];
    }
    return openReply;
  }

  function appendDelta(tok) {
    const r = ensureOpenReply();
    r.acc.push(tok);
    r.cursor.insertAdjacentText("beforebegin", tok);
    scrollToBottom();
  }

  function appendReasoning(tok) {
    // The model's live chain-of-thought, streamed into a single growing note in
    // the current turn's margin (the side panel) distinct from discrete thoughts
    // and never mixed into the spoken reply.
    const r = ensureOpenReply();
    if (!r.thinkNote) {
      r.thinkNote = document.createElement("div");
      r.thinkNote.className = "note thinking";
      r.margin.appendChild(r.thinkNote);
      r.thinkAcc = [];
    }
    r.thinkAcc.push(tok);
    r.thinkNote.textContent = r.thinkAcc.join("");
    scrollToBottom();
  }

  function finishReply(finalText) {
    const r = ensureOpenReply();
    r.body.textContent = assembleReply(r.acc, finalText);   // authoritative
    openReply = null;
    scrollToBottom();
  }

  function wholeLine(text) {   // an unsolicited 'said' (background musing)
    const t = turn("Alpha"); t.body.textContent = text;
  }

  function marginNote(text, tick) {
    // attach to the open reply's margin if any, else the last Alpha turn
    const target = openReply ? openReply.margin
      : (function () {
          const rows = stream.querySelectorAll(".turn");
          return rows.length ? rows[rows.length - 1].querySelector(".margin") : null;
        })();
    if (!target) return;
    const n = document.createElement("div");
    n.className = "note" + (tick ? " tick" : "");
    n.textContent = text;
    target.appendChild(n);
    scrollToBottom();
  }

  function updateAccent(hex) {
    root.style.setProperty("--acc", hex);
    // Convert HEX to RGBA for smooth CSS radial glows & soft accents
    if (hex.startsWith("#") && hex.length === 7) {
      const r = parseInt(hex.slice(1, 3), 16);
      const g = parseInt(hex.slice(3, 5), 16);
      const b = parseInt(hex.slice(5, 7), 16);
      root.style.setProperty("--acc-glow", `rgba(${r}, ${g}, ${b}, 0.25)`);
      root.style.setProperty("--acc-subtle", `rgba(${r}, ${g}, ${b}, 0.08)`);
    }
  }

  const es = new EventSource("/stream");
  es.addEventListener("reply_delta", e => appendDelta(JSON.parse(e.data)));
  es.addEventListener("reply_done", e => finishReply(JSON.parse(e.data)));
  es.addEventListener("said", e => wholeLine(JSON.parse(e.data)));
  es.addEventListener("thought", e => marginNote(JSON.parse(e.data), false));
  es.addEventListener("reasoning", e => appendReasoning(JSON.parse(e.data)));
  es.addEventListener("feeling", e => {
    const word = JSON.parse(e.data);
    const hex = accentFor(word);
    updateAccent(hex);
    moodEl.textContent = String(word).toUpperCase();
  });
  es.addEventListener("state", e => {
    const s = JSON.parse(e.data);
    app.className = stateClassFor(s);
    stateEl.textContent = String(s).toUpperCase();
  });

  const form = document.getElementById("composer");
  const input = document.getElementById("msg");
  form.addEventListener("submit", async ev => {
    ev.preventDefault();
    const msg = input.value.trim();
    if (!msg) return;
    youSaid(msg); input.value = "";
    const resp = await fetch("/send", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ message: msg })
    });
    if (resp.status === 409) {   // busy restore the text, mark the composer
      input.value = msg; form.classList.add("busy");
      setTimeout(() => form.classList.remove("busy"), 800);
    }
  });

  // Give Alpha a document: it lands in the library and is read in Alpha's own time.
  const attach = document.getElementById("attach");
  document.getElementById("attach-btn").addEventListener("click", () => attach.click());
  attach.addEventListener("change", async () => {
    const f = attach.files[0];
    if (!f) return;
    const body = new FormData();
    body.append("file", f);
    const resp = await fetch("/upload", { method: "POST", body });
    attach.value = "";
    if (resp.ok) {
      youSaid("(shared a document: " + (await resp.json()).saved + ")");
    } else {
      input.placeholder = "Could not share that: " + await resp.text();
      setTimeout(() => { input.placeholder = "Say something to Alpha…"; }, 4000);
    }
  });

  // Web learning: off keeps Alpha offline; on lets it look things up on Wikipedia.
  const webBtn = document.getElementById("web-toggle");
  const showWeb = on => { webBtn.setAttribute("aria-pressed", String(on)); webBtn.textContent = on ? "WEB ON" : "WEB OFF"; };
  fetch("/api/lookup").then(r => r.json()).then(d => showWeb(!!d.enabled)).catch(() => {});
  webBtn.addEventListener("click", async () => {
    const on = webBtn.getAttribute("aria-pressed") !== "true";
    const resp = await fetch("/api/lookup", { method: "POST",
      headers: { "Content-Type": "application/json" }, body: JSON.stringify({ enabled: on }) });
    if (resp.ok) showWeb((await resp.json()).enabled);
  });
})();
}
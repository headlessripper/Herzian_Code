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

  function turn(who) {
    const t = document.createElement("div"); t.className = "turn";
    const m = document.createElement("div"); m.className = "margin";
    const c = document.createElement("div");
    c.innerHTML = '<div class="who"></div><div class="body"></div>';
    c.querySelector(".who").textContent = who;
    t.appendChild(m); t.appendChild(c);
    stream.appendChild(t);
    window.scrollTo(0, document.body.scrollHeight);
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
    window.scrollTo(0, document.body.scrollHeight);
  }
  function finishReply(finalText) {
    const r = ensureOpenReply();
    r.body.textContent = assembleReply(r.acc, finalText);   // authoritative
    openReply = null;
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
  }

  const es = new EventSource("/stream");
  es.addEventListener("reply_delta", e => appendDelta(JSON.parse(e.data)));
  es.addEventListener("reply_done", e => finishReply(JSON.parse(e.data)));
  es.addEventListener("said", e => wholeLine(JSON.parse(e.data)));
  es.addEventListener("thought", e => marginNote(JSON.parse(e.data), false));
  es.addEventListener("feeling", e => {
    const word = JSON.parse(e.data);
    root.style.setProperty("--acc", accentFor(word));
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
    if (resp.status === 409) {   // busy — restore the text, mark the composer
      input.value = msg; form.classList.add("busy");
      setTimeout(() => form.classList.remove("busy"), 800);
    }
  });
})();
}

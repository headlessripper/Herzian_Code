/* Alpha Mind Console: scorecard, mind state, runs and training. */
(function () {
  "use strict";
  const C = window.AlphaCharts;
  const $ = s => document.querySelector(s);
  const esc = s => String(s ?? "").replace(/[&<>"']/g, c =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const CONFIG_ORDER = ["full", "bare_llm", "-appraiser", "-predictor", "-affect", "-graph_recall", "-hierarchy",
                        "-reading", "-lookup", "pc_v1", "pc_v2_user", "pc_v2", "organs"];
  const MIND_CONFIGS = CONFIG_ORDER.slice(0, 9);
  const ORGANS = ["appraiser", "predictor", "affect", "graph_recall", "hierarchy", "reading", "lookup"];

  async function api(path, opts) {
    const r = await fetch(path, opts);
    const text = await r.text();
    let body = null;
    try { body = text ? JSON.parse(text) : null; } catch (e) { body = text; }
    if (!r.ok) throw new Error((body && body.error) || body || r.statusText);
    return body;
  }
  const post = (path, data) => api(path, { method: "POST",
    headers: { "Content-Type": "application/json" }, body: JSON.stringify(data || {}) });
  const when = ts => ts ? new Date(ts * 1000).toLocaleString() : "—";
  const signed = v => v === null || v === undefined ? "—" : (v > 0 ? "+" : "") + v.toFixed(2);

  // ---------------------------------------------------------------- tabs
  const loaded = {};
  function showTab(name) {
    document.querySelectorAll(".tabs button").forEach(b =>
      b.setAttribute("aria-selected", String(b.dataset.tab === name)));
    document.querySelectorAll(".tab").forEach(t => { t.hidden = t.id !== "tab-" + name; });
    try { localStorage.setItem("alpha.console.tab", name); } catch (e) {}
    if (!loaded[name]) { loaded[name] = true; LOADERS[name](); }
  }
  document.querySelectorAll(".tabs button").forEach(b =>
    b.addEventListener("click", () => showTab(b.dataset.tab)));

  // ---------------------------------------------------------------- scorecard
  let runsCache = [];
  async function loadScorecard() {
    runsCache = await api("/api/console/runs?limit=100");
    renderSelfBench(runsCache);
    const runs = runsCache.slice().reverse();     // oldest first for the chart
    const latest = runsCache[0];
    const kp = $("#kpis");
    if (!latest) {
      kp.innerHTML = '<div class="kpi"><div class="k">No runs yet</div><div class="d">Launch one from the Runs tab, or run <span class="mono">python -m ProvingGround run --tier smoke</span>.</div></div>';
      C.lineChart($("#value-chart"), [], { empty: "No finished runs yet." });
      $("#heat").innerHTML = ""; return;
    }
    const mv = latest.mind_value;
    const full = latest.config_means.full;
    const bare = latest.config_means.bare_llm;
    let prevRegs = 0;
    try { prevRegs = (await api("/api/console/runs/" + latest.run_id)).regressions.length; } catch (e) {}
    kp.innerHTML = [
      kpi("Mind value, latest run", signed(mv), mv === null ? "" : (mv > 0 ? "pos" : mv < 0 ? "neg" : ""),
          latest.mind_checks + " checks both could attempt"),
      kpi("Full mind pass rate", full === undefined ? "—" : Math.round(full * 100) + "%", "",
          bare === undefined ? "bare cortex not in this run" : "bare cortex: " + Math.round(bare * 100) + "%"),
      kpi("Regressions", String(prevRegs), prevRegs ? "neg" : "", "vs previous comparable run"),
      kpi("Runs recorded", String(runsCache.length), "",
          "latest " + esc(latest.tier) + " · " + esc(latest.git_commit) + (latest.git_dirty ? " (dirty)" : "")),
    ].join("");
    const labels = runs.map(r => "#" + r.run_id);
    const series = [{ name: "mind (vs bare)", values: runs.map(r => r.mind_value) }]
      .concat(ORGANS.filter(o => runs.some(r => r.organ_value[o] !== undefined))
        .map(o => ({ name: o, values: runs.map(r => r.organ_value[o] ?? null) })));
    C.lineChart($("#value-chart"), series, {
      labels, digits: 2, yMin: -0.1, yMax: 0.1,
      tipTitle: i => "run #" + runs[i].run_id + " · " + esc(runs[i].git_commit) + " · " + esc(runs[i].tier),
      aria: "Mind and organ value per run",
    });
    const sel = $("#run-select");
    sel.innerHTML = runsCache.map(r => `<option value="${r.run_id}">#${r.run_id} · ${esc(r.tier)} · ${esc(r.git_commit)}${r.fork ? " · fork " + esc(r.fork) : ""} · ${when(r.finished)}</option>`).join("");
    sel.onchange = () => loadHeat(+sel.value);
    loadHeat(latest.run_id);
  }
  function kpi(k, v, cls, d) {
    return `<div class="kpi"><div class="k">${k}</div><div class="v ${cls}">${v}</div><div class="d">${d}</div></div>`;
  }

  async function loadHeat(runId) {
    const d = await api("/api/console/runs/" + runId);
    const configs = CONFIG_ORDER.filter(c => d.run.configs.includes(c))
      .concat(d.run.configs.filter(c => !CONFIG_ORDER.includes(c)));
    const rows = {};
    d.cells.forEach(c => { (rows[c.scenario + "\u0000" + c.check] ||= {})[c.config] = c; });
    const keys = Object.keys(rows).sort();
    const regs = $("#regressions");
    if (d.previous === null) regs.innerHTML = '<div class="ok-line">No earlier comparable run to compare against.</div>';
    else if (!d.regressions.length) regs.innerHTML = `<div class="ok-line">No regressions vs run #${d.previous}.</div>`;
    else regs.innerHTML = `<div class="regs"><b>${d.regressions.length} regression(s)</b> vs run #${d.previous}: ` +
      d.regressions.map(r => `${esc(r.scenario)} / ${esc(r.check)} ${r.was.toFixed(2)} → ${r.now.toFixed(2)}`).join("; ") + "</div>";
    let html = "<thead><tr><th></th>" + configs.map(c => `<th scope="col">${esc(c)}</th>`).join("") + "</tr></thead><tbody>";
    keys.forEach(k => {
      const [scen, check] = k.split("\u0000");
      html += `<tr><th class="rowh" scope="row" title="${esc(scen)} / ${esc(check)}">${esc(scen)}<small>${esc(check)}</small></th>`;
      configs.forEach(cfg => {
        const cell = rows[k][cfg];
        if (!cell) { html += '<td class="na" title="not applicable">—</td>'; return; }
        html += `<td style="background:${C.rateColor(cell.rate)};color:${C.rateInk(cell.rate)}"
          data-s="${esc(scen)}" data-c="${esc(check)}" data-f="${esc(cfg)}"
          title="${esc(cfg)}: ${cell.rate.toFixed(2)} over ${cell.n} trial(s)${cell.errors ? ", " + cell.errors + " errored" : ""}">${cell.rate.toFixed(2)}${cell.errors ? "!" : ""}</td>`;
      });
      html += "</tr>";
    });
    $("#heat").innerHTML = html + "</tbody>";
    $("#heat").onclick = ev => {
      const td = ev.target.closest("td[data-s]");
      if (td) loadTrials(runId, td.dataset.s, td.dataset.c, td.dataset.f);
    };
  }

  async function loadTrials(runId, s, c, f) {
    const q = new URLSearchParams({ scenario: s, check: c, config: f });
    const rows = await api(`/api/console/runs/${runId}/trials?${q}`);
    $("#trial-title").textContent = `${s} / ${c} · ${f}`;
    $("#trials").innerHTML = rows.map(r => {
      const d = r.detail || {};
      return `<div class="trial"><span class="o ${esc(r.outcome)}">${esc(r.outcome.toUpperCase())}</span>
        trial ${r.trial} · ${Math.round(r.latency_ms)} ms${r.value !== null ? " · value " + r.value : ""}
        ${d.detail ? `<div class="prose">${esc(d.detail)}</div>` : ""}
        ${d.user ? `<pre>you: ${esc(d.user)}\n\nalpha: ${esc(d.reply || "")}</pre>` : ""}
        ${d.recalled && d.recalled.length ? `<pre>recalled:\n- ${d.recalled.map(esc).join("\n- ")}</pre>` : ""}</div>`;
    }).join("") || '<div class="empty">No trials.</div>';
    $("#trial-card").hidden = false;
    $("#trial-card").scrollIntoView({ behavior: "smooth", block: "nearest" });
  }
  $("#trial-close").onclick = () => { $("#trial-card").hidden = true; };

  // ---------------------------------------------------------------- mind
  async function loadMind() {
    const src = $("#mind-source").value || "live";
    const m = await api("/api/console/mind?source=" + encodeURIComponent(src));
    const g = m.graph || {}, pc = m.pc || {}, t = m.telemetry || { series: {} };
    const ents = g.entities || {};
    const card = (title, body) => `<div class="card"><div class="card-h"><h2>${title}</h2></div>${body}</div>`;
    const dl = pairs => `<dl class="stat-list">${pairs.map(([k, v]) => `<dt>${k}</dt><dd>${v}</dd>`).join("")}</dl>`;
    const id = m.identity || {};
    const drives = Object.entries(m.drives || {});
    $("#mind-grid").innerHTML = [
      card(esc(id.name || "Identity"), `<div class="prose">${esc(id.tagline || "")}</div>` +
        (id.self_narrative ? `<p class="prose">${esc(id.self_narrative).slice(0, 600)}</p>` : "") +
        dl([["autobiography chapters", m.autobiography_chapters], ["born", when(id.born_at)]])),
      card("Memory", dl([
        ["observations", g.observations ?? "—"], ["concepts", ents.concept ?? 0],
        ["category parents", ents.category ?? 0], ["hierarchy depth", g.hierarchy_depth ?? 0],
        ["relations", Object.values(g.relations || {}).reduce((a, b) => a + b, 0)],
      ]) + `<div class="chips">${(g.hubs || []).slice(0, 14).map(h => `<span class="chip">${esc(h.name)}<b>${h.degree}</b></span>`).join("")}</div>`),
      card("Learning signals", dl([
        ["turns logged", t.turns ?? 0],
        ["recall judged useful", t.useful_rate === null || t.useful_rate === undefined ? "—" : Math.round(t.useful_rate * 100) + "%"],
        ...Object.entries(m.thresholds || {}).map(([k, v]) => [k + " threshold", C.fmt(v)]),
      ])),
      card("Predictive organ", pc.sizes ? dl([
        ["layers", esc((pc.sizes || []).join(" → "))], ["checkpoint", "v" + (pc.version || 1)],
        ["learning rate", pc.eta ?? "—"], ["weight norms", (pc.weight_norms || []).map(v => C.fmt(v, 1)).join(" · ")],
        ["replay buffer", pc.replay_len !== undefined ? pc.replay_len + (pc.replay_heldout ? ` (${pc.replay_heldout} held out)` : "") : "none"],
        ["anchor (last vs average)", pc.anchor_weight !== undefined ? C.fmt(pc.anchor_weight) + " last" : "—"],
        ["transitions seen", pc.n_seen ?? "—"],
        ["last saved", when(pc.file_mtime)],
      ]) : '<div class="empty">No checkpoint yet.</div>'),
      card("Drives", drives.length ? `<div class="bars">${drives.map(([k, v]) =>
        `<div class="barrow"><span>${esc(k)}</span><span class="track"><i style="width:${Math.round(v * 100)}%"></i></span><span>${C.fmt(v)}</span></div>`).join("")}</div>`
        : '<div class="empty">No drives saved.</div>'),
      card("What it knows about you", (m.user_facts || []).length
        ? `<ul class="prose">${m.user_facts.map(f => `<li>${esc(f)}</li>`).join("")}</ul>` : '<div class="empty">Nothing yet.</div>'),
    ].join("");
    const s = t.series || {};
    const labels = (t.ts || []).map(ts => new Date(ts * 1000).toLocaleDateString());
    const tipTitle = i => "turn " + (i + 1) + " · " + (t.ts && t.ts[i] ? when(t.ts[i]) : "");
    C.lineChart($("#skill-chart"), [
      { name: "vs same-as-last", values: s.skill_copy || [] },
      { name: "vs average turn", values: s.skill_mean || [] },
    ], { labels, tipTitle, yMin: -0.2, yMax: 0.2, empty: "No turns with the new telemetry yet. Chat a little, then refresh." });
    C.lineChart($("#surprise-chart"), [{ name: "surprise", values: s.surprise || [] }],
      { labels, tipTitle, yMin: 0, yMax: 1, empty: "No surprise readings yet." });
    C.lineChart($("#thr-chart"), [
      { name: "recall", values: s.thr_recall || [] }, { name: "encode", values: s.thr_encode || [] },
      { name: "bridge", values: s.thr_bridge || [] },
    ], { labels, tipTitle, empty: "No threshold readings yet." });
    C.lineChart($("#affect-chart"), [
      { name: "valence", values: s.valence || [] }, { name: "arousal", values: s.arousal || [] },
    ], { labels, tipTitle, yMin: -1, yMax: 1, empty: "No affect readings yet." });
    const cons = (t.consolidations || []).slice(-8).reverse();
    $("#consolidations").innerHTML = cons.length ? `<table class="list"><tr><th>when</th><th>merged</th><th>parents</th><th>facts</th><th>pruned</th></tr>` +
      cons.map(c => `<tr><td>${when(c.ts)}</td><td class="num">${c.merged ?? "—"}</td><td class="num">${c.parents ?? "—"}</td><td class="num">${c.facts ?? "—"}</td><td class="num">${c.pruned ?? "—"}</td></tr>`).join("") + "</table>"
      : '<div class="empty">No sleep cycles logged yet.</div>';
    loadReading().catch(showErr);
  }
  async function loadReading() {
    const rd = await api("/api/console/reading");
    const items = rd.items || [];
    $("#read-now").textContent = rd.session ? "Stop reading" : "Read now";
    $("#read-msg").textContent = rd.session ? "reading through the library…" : "";
    $("#reading").innerHTML = items.length
      ? `<table class="list"><tr><th>document</th><th>status</th><th>passages</th><th>last read</th></tr>` +
        items.map(i => `<tr><td>${esc(i.title)}</td><td>${esc(i.status)}</td><td class="num">${i.next_passage}/${i.n_passages ?? "?"}</td><td>${when(i.updated)}</td></tr>`).join("") + "</table>"
      : '<div class="empty">Nothing to read yet. Put .txt, .md or .pdf files in library/, or attach one in the chat.</div>';
    const web = await api("/api/lookup");
    $("#web-toggle-c").textContent = "Web learning: " + (web.enabled ? "on" : "off");
    $("#web-toggle-c").dataset.on = String(!!web.enabled);
    const qs = (await api("/api/console/inquiries")).items || [];
    $("#inquiries").innerHTML = qs.length
      ? `<table class="list"><tr><th>question</th><th>why</th><th>status</th><th>note</th><th>updated</th></tr>` +
        qs.map(i => `<tr><td>${esc(i.question)}</td><td>${esc(i.origin)}${i.depth ? " · depth " + i.depth : ""}</td><td>${esc(i.status)}</td><td>${esc(i.note)}</td><td>${when(i.updated)}</td></tr>`).join("") + "</table>"
      : '<div class="empty">No questions yet. With web learning on, what Alpha wonders about shows up here.</div>';
  }
  $("#web-toggle-c").onclick = () => post("/api/lookup", { enabled: $("#web-toggle-c").dataset.on !== "true" })
    .then(() => loadReading()).catch(showErr);
  $("#read-now").onclick = () => post("/api/console/reading/read")
    .then(() => loadReading())
    .catch(e => { $("#read-msg").textContent = e.message; });
  $("#mind-refresh").onclick = () => loadMind().catch(showErr);
  $("#mind-source").onchange = () => loadMind().catch(showErr);

  // ---------------------------------------------------------------- runs
  async function loadRuns() {
    const [scen, forks] = await Promise.all([api("/api/console/scenarios"), api("/api/console/forks")]);
    $("#run-configs").innerHTML = "<legend>Configs (the pc tier always compares its own three organs)</legend>" + MIND_CONFIGS.map(c =>
      `<label><input type="checkbox" name="configs" value="${c}" checked> ${c}</label>`).join("");
    $("#run-fork").innerHTML = '<option value="">blank state</option>' +
      forks.forks.map(f => `<option value="${esc(f.name)}">fork: ${esc(f.name)}</option>`).join("");
    $("#scenario-table").innerHTML = "<tr><th>scenario</th><th>tier</th><th>sessions</th><th>checks</th><th>tests</th></tr>" +
      scen.map(s => `<tr><td class="mono">${esc(s.id)}</td><td>${esc(s.tier)}</td><td class="num">${s.sessions}</td><td class="num">${s.checks}</td><td>${esc(s.tests)}</td></tr>`).join("");
    const runs = await api("/api/console/runs?limit=50");
    $("#run-table").innerHTML = "<tr><th>run</th><th>tier</th><th>commit</th><th>start</th><th>mind value</th><th>full</th><th>notes</th></tr>" +
      (runs.map(r => `<tr><td class="mono">#${r.run_id}</td><td>${esc(r.tier)}</td><td class="mono">${esc(r.git_commit)}${r.git_dirty ? "*" : ""}</td>
        <td>${r.fork ? "fork " + esc(r.fork) : "blank"}</td><td class="num">${signed(r.mind_value)}</td>
        <td class="num">${r.config_means.full !== undefined ? Math.round(r.config_means.full * 100) + "%" : "—"}</td><td>${esc(r.notes || "")}</td></tr>`).join("")
        || '<tr><td colspan="7" class="empty">No runs yet.</td></tr>');
  }
  $("#run-form").addEventListener("submit", async ev => {
    ev.preventDefault();
    const f = new FormData(ev.target);
    const body = { tier: f.get("tier"), configs: f.getAll("configs"), notes: f.get("notes"),
      fork: f.get("fork") || null };
    if (f.get("trials")) body.trials = +f.get("trials");
    setMsg("#run-msg", "starting…");
    try { await post("/api/console/run", body); setMsg("#run-msg", "running. Progress is in the header."); pollJob(); }
    catch (e) { setMsg("#run-msg", e.message, true); }
  });

  // ---------------------------------------------------------------- training
  async function loadTraining() {
    const [forks, curr] = await Promise.all([api("/api/console/forks"), api("/api/console/curricula")]);
    const locked = forks.live_locked_by;
    $("#lockline").innerHTML = `<span class="dotst" style="background:${locked ? "var(--warning)" : "var(--good)"}"></span>` +
      (locked ? `Live mind running (pid ${locked}). Promotion is disabled until it stops.` : "No live mind holds the state. Promotion allowed.");
    const opts = curr.map(c => `<option value="${esc(c.id)}">${esc(c.id)} (${c.turns} turns)</option>`).join("");
    $("#fork-table").innerHTML = "<tr><th>fork</th><th>created</th><th>grow</th><th>train</th><th>evaluate</th><th>promote</th><th></th></tr>" +
      (forks.forks.map(f => `<tr data-fork="${esc(f.name)}"><td class="mono">${esc(f.name)}</td><td>${when(f.created)}</td>
        <td><div class="rowactions"><input class="stages" type="number" min="1" max="20" value="1" aria-label="stages"><button class="ghost" data-act="grow">Grow</button><button class="ghost" data-act="stages">Stages</button></div></td>
        <td><div class="rowactions">${curr.length ? `<select class="cur">${opts}</select><button class="ghost" data-act="train">Train</button>` : '<span class="msg">no curricula in ProvingGround/curricula</span>'}</div></td>
        <td><div class="rowactions"><select class="tier"><option>smoke</option><option>full</option><option>pc</option></select><button class="ghost" data-act="eval">Evaluate</button></div></td>
        <td><div class="rowactions"><input class="confirm" placeholder="type name to confirm" size="16"><button class="danger" data-act="promote" ${locked ? "disabled" : ""}>Promote</button></div></td>
        <td><div class="rowactions"><button class="ghost" data-act="view">Inspect</button><button class="ghost" data-act="delete">Delete</button></div></td></tr>`).join("")
        || '<tr><td colspan="7" class="empty">No forks yet.</td></tr>');
    for (const sel of ["#mind-source", "#brain-source"]) {
      const src = $(sel), keep = src.value;
      src.innerHTML = '<option value="live">live</option>' + forks.forks.map(f => `<option value="${esc(f.name)}">fork: ${esc(f.name)}</option>`).join("");
      if ([...src.options].some(o => o.value === keep)) src.value = keep;
    }
  }
  $("#fork-table").addEventListener("click", async ev => {
    const btn = ev.target.closest("button[data-act]");
    if (!btn) return;
    const tr = btn.closest("tr"), name = tr.dataset.fork, act = btn.dataset.act;
    try {
      if (act === "grow") { await post(`/api/console/forks/${encodeURIComponent(name)}/grow`, { stages: parseInt(tr.querySelector(".stages").value, 10) || 1 }); pollJob(); showGrowth(name); }
      else if (act === "stages") { await showGrowth(name); return; }
      else if (act === "train") { await post(`/api/console/forks/${encodeURIComponent(name)}/train`, { curriculum: tr.querySelector(".cur").value }); pollJob(); }
      else if (act === "eval") { await post("/api/console/run", { tier: tr.querySelector(".tier").value, fork: name, configs: ["full", "bare_llm"], notes: "evaluate fork " + name }); pollJob(); }
      else if (act === "promote") {
        const r = await post(`/api/console/forks/${encodeURIComponent(name)}/promote`, { confirm: tr.querySelector(".confirm").value });
        alert("Promoted. Live state was backed up to:\n" + r.backup);
      } else if (act === "delete") {
        if (!confirm(`Delete fork ${name}? This cannot be undone.`)) return;
        await api(`/api/console/forks/${encodeURIComponent(name)}`, { method: "DELETE" });
      } else if (act === "view") { $("#mind-source").value = name; showTab("mind"); loadMind(); return; }
      loadTraining();
    } catch (e) { alert(e.message); }
  });
  async function showGrowth(name) {
    const st = (await api(`/api/console/forks/${encodeURIComponent(name)}/curriculum`)).stages || [];
    const pct = v => v === null || v === undefined ? "—" : Math.round(v * 100) + "%";
    $("#growth-title").textContent = "Growth: " + name;
    $("#growth").innerHTML = st.length
      ? `<table class="list"><tr><th>stage</th><th>topics</th><th>facts</th><th>quiz</th><th>retention</th><th>status</th></tr>` +
        st.map(s => `<tr><td>${esc(s.name)}</td><td>${esc((s.topics || []).join(", "))}</td><td class="num">${s.facts ?? "—"}</td><td class="num">${pct(s.quiz_score)}</td><td class="num">${pct(s.retention)}</td><td>${esc(s.status)}</td></tr>`).join("") + "</table>"
      : '<div class="empty">No curriculum stages yet. Grow this fork to let Alpha plan, read and quiz itself.</div>';
  }
  $("#fork-form").addEventListener("submit", async ev => {
    ev.preventDefault();
    const name = new FormData(ev.target).get("name");
    setMsg("#fork-msg", "copying…");
    try { await post("/api/console/forks", { name }); setMsg("#fork-msg", "forked " + name); ev.target.reset(); loadTraining(); }
    catch (e) { setMsg("#fork-msg", e.message, true); }
  });

  // ---------------------------------------------------------------- library
  let libCache = [];
  async function loadLibrary() {
    libCache = await api("/api/console/commands");
    renderLibrary();
  }
  function tagClass(t) {
    if (t === "read-only") return "tag safe";
    if (/live state|slow|language model/.test(t)) return "tag warn";
    return "tag";
  }
  function renderLibrary() {
    const q = ($("#lib-search").value || "").trim().toLowerCase();
    const hits = libCache.filter(c => !q || [c.group, c.title, c.cmd, c.desc, (c.tags || []).join(" ")]
      .join(" ").toLowerCase().includes(q));
    const groups = [];
    hits.forEach(c => { let g = groups.find(x => x.name === c.group);
      if (!g) groups.push(g = { name: c.group, items: [] }); g.items.push(c); });
    $("#library").innerHTML = groups.map(g => `<div class="card lib-group"><div class="card-h"><h2>${esc(g.name)}</h2></div>` +
      g.items.map(c => `<div class="cmd">
        <div class="cmd-h"><b>${esc(c.title)}</b>${(c.tags || []).map(t => `<span class="${tagClass(t)}">${esc(t)}</span>`).join("")}</div>
        <div class="prose">${esc(c.desc)}</div>
        <div class="cmd-line"><code>${esc(c.cmd)}</code><button class="ghost" data-copy="${esc(c.cmd)}">Copy</button></div>
        ${c.ps ? `<div class="alt">PowerShell:</div><div class="cmd-line"><code>${esc(c.ps)}</code><button class="ghost" data-copy="${esc(c.ps)}">Copy</button></div>` : ""}
      </div>`).join("") + "</div>").join("")
      || '<div class="card"><div class="empty">No command matches that search.</div></div>';
  }
  $("#lib-search").addEventListener("input", renderLibrary);
  $("#library").addEventListener("click", async ev => {
    const b = ev.target.closest("button[data-copy]");
    if (!b) return;
    const text = b.dataset.copy;
    try { await navigator.clipboard.writeText(text); }
    catch (e) {                                   // clipboard API blocked: select-and-copy fallback
      const ta = document.createElement("textarea"); ta.value = text; document.body.appendChild(ta);
      ta.select(); try { document.execCommand("copy"); } catch (e2) {} ta.remove();
    }
    const was = b.textContent; b.textContent = "Copied"; setTimeout(() => { b.textContent = was; }, 1200);
  });

  // ---------------------------------------------------------------- job + stream
  function setMsg(sel, text, err) { const m = $(sel); m.textContent = text; m.classList.toggle("err", !!err); }
  function showErr(e) { console.error(e); }
  function renderJob(j) {
    const box = $("#job");
    if (!j || !j.kind) { box.hidden = true; return; }
    box.hidden = false;
    const p = j.progress || {};
    const frac = p.total ? p.done / p.total : (j.running ? 0.05 : 1);
    $("#job-fill").style.width = Math.round(frac * 100) + "%";
    $("#job-label").textContent = j.running
      ? `${j.kind}${p.total ? ` ${p.done}/${p.total}` : ""}${p.scenario ? " · " + p.scenario + " · " + p.config : ""}${p.turns ? " · " + p.turns + " turns" : ""}`
      : (j.error ? `${j.kind} failed` : `${j.kind} done`);
  }
  let polling = null;
  async function pollJob() {
    clearTimeout(polling);
    const j = await api("/api/console/job").catch(() => null);
    renderJob(j);
    if (j && j.running) polling = setTimeout(pollJob, 3000);
  }
  try {
    const es = new EventSource("/stream");
    es.addEventListener("pg_progress", ev => {
      const p = JSON.parse(ev.data);
      if (p.event === "job_done") {
        pollJob();
        loaded.scorecard = loaded.runs = loaded.training = false;
        const active = document.querySelector(".tabs button[aria-selected=true]").dataset.tab;
        loaded[active] = true; LOADERS[active]();
      } else {
        renderJob({ kind: p.event === "train" ? "train" : "run", running: true, progress: p });
      }
    });
  } catch (e) { /* no stream: polling still works */ }

  // ---------------------------------------------------------------- self-benchmarks
  function renderSelfBench(runs) {
    const auto = runs.filter(r => (r.notes || "").startsWith("auto: ")).slice().reverse();   // oldest first
    const rate = r => { const v = Object.values(r.config_means || {}); return v.length ? v.reduce((a, b) => a + b, 0) / v.length : null; };
    const checks = [...new Set(auto.map(r => r.notes.slice(6)))];
    if (!auto.length) {
      $("#selfbench").innerHTML = '<div class="empty">No self-benchmarks yet. The live mind runs them on its own once a day while it is quiet.</div>';
      C.lineChart($("#selfbench-chart"), [], { empty: " " });
      return;
    }
    $("#selfbench").innerHTML = `<table class="list"><tr><th>check</th><th>last run</th><th>pass rate</th><th>vs previous</th><th>runs</th></tr>` +
      checks.map(c => {
        const rs = auto.filter(r => r.notes.slice(6) === c);
        const last = rs[rs.length - 1], prev = rs[rs.length - 2];
        const now = rate(last), was = prev ? rate(prev) : null;
        const delta = now !== null && was !== null ? now - was : null;
        return `<tr><td>${esc(c)}</td><td>${when(last.started)}</td><td class="num">${now === null ? "—" : Math.round(now * 100) + "%"}</td>
          <td class="num">${delta === null ? "—" : (delta > 0 ? "▲ " : delta < 0 ? "▼ " : "= ") + Math.round(Math.abs(delta) * 100) + " pts"}</td><td class="num">${rs.length}</td></tr>`;
      }).join("") + "</table>";
    C.lineChart($("#selfbench-chart"), checks.map(c => ({ name: c, values: auto.map(r => r.notes.slice(6) === c ? rate(r) : null) })),
      { labels: auto.map(r => new Date(r.started * 1000).toLocaleDateString()), tipTitle: i => when(auto[i].started) + " · " + auto[i].notes.slice(6), yMin: 0, yMax: 1, empty: "No self-benchmarks yet." });
  }

  // ---------------------------------------------------------------- brain
  function stackBars(host, hours, series) {
    host.innerHTML = "";
    const n = hours.length;
    const total = hours.map((_, i) => series.reduce((a, s) => a + (s.values[i] || 0), 0));
    if (!total.some(v => v > 0)) { host.innerHTML = '<div class="empty">No activity in this window yet.</div>'; return; }
    const max = Math.max(1, ...total);
    const lg = document.createElement("div");
    lg.className = "legend";
    lg.innerHTML = series.map((s, i) => `<span><i style="background:${C.seriesColor(i)}"></i>${esc(s.name)}</span>`).join("");
    host.appendChild(lg);
    const W = Math.max(320, host.clientWidth || 640), H = 170, M = { l: 30, r: 8, t: 8, b: 22 };
    const bw = (W - M.l - M.r) / n;
    let svg = `<svg width="${W}" height="${H}" viewBox="0 0 ${W} ${H}" role="img" aria-label="activity per hour">`;
    hours.forEach((h, i) => {
      let y = H - M.b;
      series.forEach((s, k) => {
        const v = s.values[i] || 0;
        if (!v) return;
        const hh = (H - M.t - M.b) * v / max;
        y -= hh;
        svg += `<rect x="${(M.l + i * bw + 1).toFixed(1)}" y="${y.toFixed(1)}" width="${Math.max(1, bw - 2).toFixed(1)}" height="${hh.toFixed(1)}" fill="${C.seriesColor(k)}"><title>${esc(new Date(h * 1000).toLocaleString())} · ${esc(s.name)}: ${v}</title></rect>`;
      });
    });
    const step = Math.max(1, Math.round(n / 8));
    hours.forEach((h, i) => {
      if (i % step === 0) svg += `<text x="${(M.l + i * bw).toFixed(1)}" y="${H - 6}" font-size="10" fill="currentColor" opacity="0.6">${esc(new Date(h * 1000).toLocaleString([], { weekday: "short", hour: "2-digit" }))}</text>`;
    });
    svg += `<text x="2" y="${M.t + 10}" font-size="10" fill="currentColor" opacity="0.6">${max}</text></svg>`;
    host.insertAdjacentHTML("beforeend", svg);
  }
  const barRows = (rows, label, value, right) => rows.length
    ? `<div class="bars wide">${rows.map(r => `<div class="barrow"><span title="${esc(label(r))}">${esc(label(r))}</span><span class="track"><i style="width:${Math.round(Math.max(0, Math.min(1, value(r))) * 100)}%"></i></span><span>${esc(right(r))}</span></div>`).join("")}</div>`
    : "";
  async function loadBrain() {
    const src = $("#brain-source").value || "live", hours = $("#brain-hours").value || 48;
    const b = await api(`/api/console/brain?source=${encodeURIComponent(src)}&hours=${encodeURIComponent(hours)}`);
    const t = b.timeline;
    stackBars($("#activity-chart"), t.hour, [
      { name: "talking", values: t.talk }, { name: "reading", values: t.read }, { name: "searching", values: t.search },
      { name: "sleeping", values: t.sleep }, { name: "dreaming", values: t.dream },
      { name: "benchmarking", values: t.bench || [] }]);
    const opts = (ts, extra) => Object.assign({
      labels: (ts || []).map(x => new Date(x * 1000).toLocaleString([], { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" })), tipTitle: i => (ts && ts[i]) ? when(ts[i]) : "" }, extra);
    const f = b.feeling;
    C.lineChart($("#feeling-chart"), [{ name: "valence", values: f.valence }, { name: "arousal", values: f.arousal },
      { name: "mood", values: f.mood }, { name: "volatility", values: f.volatility }],
      opts(f.ts, { yMin: -1, yMax: 1, empty: "No conversation in this window." }));
    const d = b.drives;
    C.lineChart($("#drives-chart"), [{ name: "curiosity", values: d.curiosity }, { name: "boredom", values: d.boredom },
      { name: "social", values: d.social }, { name: "interest", values: d.interest }],
      opts(d.ts, { yMin: 0, yMax: 1, empty: "No conversation in this window." }));
    $("#curious-now").textContent = b.curious_about
      ? `Curious now about: ${b.curious_about.subject} (interest ${C.fmt(b.curious_about.interest)}).`
      : "Not curious about any topic yet (it needs a few turns on one).";
    const p = b.predictor;
    C.lineChart($("#lessons-chart"), [{ name: "conversation", values: p.lessons_talk }, { name: "reading", values: p.lessons_reading },
      { name: "sleep replay", values: p.lessons_replay }], opts(p.ts, { yMin: 0, empty: "No predictor activity logged yet: it is logged as Alpha reads and sleeps." }));
    C.lineChart($("#pcskill-chart"), [{ name: "reading surprise", values: p.surprise_reading }, { name: "skill vs same-as-last", values: p.skill_copy }],
      opts(p.ts, { yMin: -0.5, yMax: 1, empty: "No predictor activity logged yet." }));
    const m = b.memory;
    C.lineChart($("#memory-chart"), [{ name: "moments", values: m.observations }, { name: "concepts", values: m.entities },
      { name: "links", values: m.relations }], opts(m.ts, { yMin: 0, empty: "No sleep in this window." }));
    C.lineChart($("#memory-source-chart"), [{ name: "lived", values: m.src_lived }, { name: "read", values: m.src_read },
      { name: "looked up", values: m.src_web }, { name: "daydreams", values: m.src_dream },
      { name: "worked out", values: m.src_general }], opts(m.ts, { yMin: 0, empty: "No sleep in this window." }));
    const pp = b.people || { known: [] };
    $("#people-now").textContent = pp.now ? `Talking with ${pp.now}` + (pp.sure != null ? ` (${Math.round(pp.sure * 100)}% sure)` : "") : "";
    $("#people-list").innerHTML = pp.known.length
      ? `<table class="list"><tr><th>who</th><th>relation</th><th>memories</th><th>writing samples</th><th>last seen</th></tr>` +
        pp.known.map(p => `<tr><td>${esc(p.name)}</td><td>${esc((p.relations || []).join(", "))}</td><td>${p.memories}</td>` +
          `<td>${p.style_n}</td><td>${p.last_seen ? new Date(p.last_seen * 1000).toLocaleString() : ""}</td></tr>`).join("") + "</table>"
      : '<div class="empty">Nobody yet.</div>';
    $("#fear-bars").innerHTML = barRows(b.fear, r => r.concept, r => r.fear, r => r.fear > 0 ? C.fmt(r.fear) : "faded")
      || '<div class="empty">Nothing has hurt yet.</div>';
    $("#reading-bars").innerHTML = barRows(b.reading, r => r.book, r => r.of ? r.read / r.of : 0,
      r => `${r.read}/${r.of ?? "?"}${r.status === "skipped" ? " skipped" : r.status === "done" ? " done" : ""}`)
      || '<div class="empty">Nothing in the library yet.</div>';
    $("#lookups").innerHTML = b.lookups.length
      ? `<table class="list"><tr><th>when</th><th>question</th><th>query</th><th>article</th><th>facts kept</th></tr>` +
        b.lookups.map(l => `<tr><td>${when(l.ts)}</td><td>${esc(l.question)}<div class="sub">${esc(l.origin)}${l.status && l.status !== "learned" ? " · " + esc(l.status) : ""}</div></td>
          <td class="mono">${esc(l.query)}</td>
          <td>${l.url ? `<a href="${esc(l.url)}" target="_blank" rel="noopener">${esc(l.title)}</a>` : esc(l.title || "—")}</td>
          <td>${(l.facts || []).length ? `<details class="lookup"><summary>${l.facts.length} facts</summary><ul class="lookup-facts">${l.facts.map(x => `<li>${esc(x)}</li>`).join("")}</ul></details>` : "—"}</td></tr>`).join("") + "</table>"
      : '<div class="empty">No web searches in this window. With web learning on, what Alpha looks up shows here.</div>';
  }
  $("#brain-refresh").onclick = () => loadBrain().catch(showErr);
  $("#brain-source").onchange = () => loadBrain().catch(showErr);
  $("#brain-hours").onchange = () => loadBrain().catch(showErr);

  const LOADERS = {
    scorecard: () => loadScorecard().catch(showErr),
    mind: () => loadTraining().then(loadMind).catch(showErr),
    brain: () => loadTraining().then(loadBrain).catch(showErr),
    runs: () => loadRuns().catch(showErr),
    training: () => loadTraining().catch(showErr),
    library: () => loadLibrary().catch(showErr),
  };
  let start = "scorecard";
  try { start = localStorage.getItem("alpha.console.tab") || "scorecard"; } catch (e) {}
  showTab(LOADERS[start] ? start : "scorecard");
  pollJob();
  window.addEventListener("resize", () => { clearTimeout(window.__rz); window.__rz = setTimeout(() => {
    const active = document.querySelector(".tabs button[aria-selected=true]").dataset.tab;
    if (active === "scorecard" || active === "mind" || active === "brain") LOADERS[active]();
  }, 250); });
})();

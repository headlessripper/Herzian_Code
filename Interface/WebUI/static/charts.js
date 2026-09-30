/* Tiny dependency-free SVG line charts for the Mind Console.
   One y-axis, 2px lines, recessive grid, zero baseline when the range crosses 0,
   crosshair + tooltip on hover, legend for >= 2 series, direct end labels for <= 4. */
(function (global) {
  "use strict";
  const NS = "http://www.w3.org/2000/svg";
  const SERIES = ["--s1", "--s2", "--s3", "--s4", "--s5", "--s6", "--s7", "--s8"];

  function cssVar(name) {
    return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  }
  function seriesColor(i) { return cssVar(SERIES[i % SERIES.length]); }
  function el(tag, attrs, parent) {
    const n = document.createElementNS(NS, tag);
    for (const k in attrs) n.setAttribute(k, attrs[k]);
    if (parent) parent.appendChild(n);
    return n;
  }
  function fmt(v, digits) {
    if (v === null || v === undefined || Number.isNaN(v)) return "—";
    return Number(v).toFixed(digits === undefined ? 2 : digits);
  }
  function niceTicks(lo, hi, n) {
    const span = hi - lo || 1;
    const step0 = span / Math.max(1, n);
    const mag = Math.pow(10, Math.floor(Math.log10(step0)));
    const step = [1, 2, 2.5, 5, 10].map(m => m * mag).find(s => s >= step0) || step0;
    const out = [];
    for (let v = Math.ceil(lo / step) * step; v <= hi + 1e-9; v += step) out.push(+v.toFixed(10));
    return out;
  }

  /* series: [{name, values:[number|null], color?}], opts: {labels:[x label per index],
     yMin, yMax, digits, height, colorIndex:[slot per series]} */
  function lineChart(host, series, opts) {
    opts = opts || {};
    host.innerHTML = "";
    const n = Math.max(0, ...series.map(s => s.values.length));
    const all = series.flatMap(s => s.values).filter(v => v !== null && v !== undefined && !Number.isNaN(v));
    if (!n || !all.length) {
      host.innerHTML = '<div class="empty">' + (opts.empty || "No data yet.") + "</div>";
      return;
    }
    const colors = series.map((s, i) => s.color || seriesColor(opts.colorIndex ? opts.colorIndex[i] : i));
    if (series.length >= 2) {
      const lg = document.createElement("div");
      lg.className = "legend";
      series.forEach((s, i) => {
        const sp = document.createElement("span");
        sp.innerHTML = '<i style="background:' + colors[i] + '"></i>' + s.name;
        lg.appendChild(sp);
      });
      host.appendChild(lg);
    }
    const W = Math.max(320, host.clientWidth || 640), H = opts.height || 220;
    const directLabels = series.length <= 4;
    const M = { l: 40, r: directLabels ? 86 : 14, t: 10, b: 26 };
    let lo = opts.yMin !== undefined ? Math.min(opts.yMin, ...all) : Math.min(...all);
    let hi = opts.yMax !== undefined ? Math.max(opts.yMax, ...all) : Math.max(...all);
    if (lo === hi) { lo -= 0.5; hi += 0.5; }
    const pad = (hi - lo) * 0.06; lo -= pad; hi += pad;
    const x = i => M.l + (n === 1 ? (W - M.l - M.r) / 2 : i * (W - M.l - M.r) / (n - 1));
    const y = v => M.t + (hi - v) * (H - M.t - M.b) / (hi - lo);
    const svg = el("svg", { viewBox: `0 0 ${W} ${H}`, role: "img",
      "aria-label": opts.aria || series.map(s => s.name).join(", ") });
    host.appendChild(svg);
    niceTicks(lo, hi, 4).forEach(t => {
      el("line", { x1: M.l, x2: W - M.r, y1: y(t), y2: y(t), class: t === 0 ? "zero" : "gridline" }, svg);
      const tx = el("text", { x: M.l - 8, y: y(t) + 4, "text-anchor": "end", class: "tick" }, svg);
      tx.textContent = fmt(t, Math.abs(t) < 10 ? (opts.tickDigits ?? 1) : 0);
    });
    if (lo < 0 && hi > 0) el("line", { x1: M.l, x2: W - M.r, y1: y(0), y2: y(0), class: "zero" }, svg);
    const labels = opts.labels || [];
    const every = Math.max(1, Math.ceil(n / 8));
    for (let i = 0; i < n; i += every) {
      const tx = el("text", { x: x(i), y: H - 6, "text-anchor": "middle", class: "tick" }, svg);
      tx.textContent = labels[i] !== undefined ? labels[i] : String(i + 1);
    }
    series.forEach((s, si) => {
      let d = "", pen = false, last = null;
      s.values.forEach((v, i) => {
        if (v === null || v === undefined || Number.isNaN(v)) { pen = false; return; }
        d += (pen ? "L" : "M") + x(i).toFixed(1) + " " + y(v).toFixed(1);
        pen = true; last = i;
      });
      el("path", { d, class: "series", stroke: colors[si] }, svg);
      if (last !== null) {
        el("circle", { cx: x(last), cy: y(s.values[last]), r: 4, fill: colors[si], class: "dot" }, svg);
        if (directLabels) {
          const t = el("text", { x: x(last) + 8, y: y(s.values[last]) + 4, class: "dlabel" }, svg);
          t.textContent = s.name.length > 12 ? s.name.slice(0, 11) + "…" : s.name;
        }
      }
    });
    // hover layer: crosshair + tooltip, hit area is the whole plot
    const cross = el("line", { x1: 0, x2: 0, y1: M.t, y2: H - M.b, class: "cross", visibility: "hidden" }, svg);
    const hit = el("rect", { x: M.l, y: M.t, width: W - M.l - M.r, height: H - M.t - M.b,
      fill: "transparent" }, svg);
    const tip = document.getElementById("tip");
    hit.addEventListener("mousemove", ev => {
      const r = svg.getBoundingClientRect();
      const px = (ev.clientX - r.left) * (W / r.width);
      const i = Math.max(0, Math.min(n - 1, Math.round((px - M.l) / ((W - M.l - M.r) / Math.max(1, n - 1)))));
      cross.setAttribute("x1", x(i)); cross.setAttribute("x2", x(i));
      cross.setAttribute("visibility", "visible");
      if (!tip) return;
      const title = (opts.tipTitle ? opts.tipTitle(i) : (labels[i] !== undefined ? labels[i] : "#" + (i + 1)));
      tip.innerHTML = '<div class="t">' + title + "</div>" + series.map((s, si) =>
        '<div class="r"><span><i style="background:' + colors[si] + '"></i>' + s.name +
        "</span><b>" + fmt(s.values[i], opts.digits) + "</b></div>").join("");
      tip.hidden = false;
      tip.style.left = Math.min(window.innerWidth - 330, ev.clientX + 14) + "px";
      tip.style.top = (ev.clientY + 14) + "px";
    });
    hit.addEventListener("mouseleave", () => {
      cross.setAttribute("visibility", "hidden");
      if (tip) tip.hidden = true;
    });
  }

  /* sequential blue ramp (light surface) for a 0..1 rate; near-zero recedes to the page */
  const RAMP = ["#f0efec", "#cde2fb", "#9ec5f4", "#6da7ec", "#3987e5", "#2a78d6", "#256abf", "#1c5cab", "#104281"];
  function rateColor(r) {
    const i = Math.max(0, Math.min(RAMP.length - 1, Math.round(r * (RAMP.length - 1))));
    return RAMP[i];
  }
  function rateInk(r) { return r >= 0.5 ? "#ffffff" : "#0b0b0b"; }

  global.AlphaCharts = { lineChart, seriesColor, rateColor, rateInk, fmt };
})(window);

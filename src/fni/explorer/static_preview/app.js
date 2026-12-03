/* Static preview of the Fraud Network Investigator explorer.
   Displays precomputed JSON only (data/*.json, written by `fni explorer-static`): no context selection,
   no limits and no financial calculation happen here. All URLs are relative to this page, so the site
   works under any path prefix; navigation uses the URL hash so a refresh keeps the current case. */
"use strict";
const $ = s => document.querySelector(s);
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
const cache = new Map();
let OV = null;
const revealed = new Map();   // "<case>-<view>" -> label payload, only after an explicit click
// Every navigation gets a new number. Asynchronous work (case data, label files) renders only if its
// navigation is still the current one, so a slow, older response can never overwrite a newer page.
let navSeq = 0;
const isCurrent = token => token === navSeq;

async function getJSON(url) {
  if (cache.has(url)) return cache.get(url);
  let r;
  try { r = await fetch(url, {cache: "no-cache"}); }
  catch (e) { throw new Error(`could not load ${url} (${e.message}). If you opened index.html directly from disk, serve the folder over HTTP instead.`); }
  if (!r.ok) throw new Error(`could not load ${url} (HTTP ${r.status})`);
  const j = await r.json();
  cache.set(url, j);
  return j;
}
function status(msg, isError) {
  const s = $("#status");
  s.textContent = msg || "";
  s.className = "status" + (isError ? " error" : "");
  s.hidden = !msg;
}
function focusMain() { window.scrollTo(0, 0); $("#main").focus({preventScroll: true}); }
const reducedMotion = () => matchMedia("(prefers-reduced-motion: reduce)").matches;

/* ---------------------------------------------------------------- shared pieces */
const SHORT = {"circular": "Circular transfers", "collection-hub": "Collection hub", "payroll-like": "Payroll-like distribution"};
const shortName = c => SHORT[c.id] || c.title;

// A transfer's line in the source CSV, printed like a banknote serial: No. 000123 (the padding is decoration only).
function serial(line, cls = "") {
  const s = String(line);
  return `<span class="serial ${cls}"><span aria-hidden="true">No. <span class="pad">${"0".repeat(Math.max(0, 6 - s.length))}</span></span>${s}</span>`;
}

// Engraved schematics of the authored structures (illustrations, not transaction data). The selected leg is red.
const SCHEMATICS = {
  "circular": {nodes: [[28, 22], [152, 22], [152, 88], [28, 88]], edges: [[0, 1], [1, 2], [2, 3]], sel: [3, 0], focus: [3, 0]},
  "collection-hub": {nodes: [[22, 16], [22, 55], [22, 94], [80, 100], [80, 10], [150, 55]], edges: [[0, 5], [2, 5], [3, 5], [4, 5]], sel: [1, 5], focus: [1, 5]},
  "payroll-like": {nodes: [[28, 55], [150, 14], [156, 42], [156, 70], [146, 98], [96, 104]], edges: [[0, 1], [0, 3], [0, 4], [0, 5]], sel: [0, 2], focus: [0, 2]},
};
function schematic(id) {
  const s = SCHEMATICS[id];
  if (!s) return "";
  const d = s.edges.map(([a, b]) => `M${s.nodes[a].join(" ")}L${s.nodes[b].join(" ")}`).join("");
  const [a, b] = s.sel;
  return `<svg class="schematic" viewBox="0 0 180 112" aria-hidden="true" focusable="false"><path class="eng" d="${d}"/><path class="eng-cut" d="${d}"/>` +
    `<path class="sel" d="M${s.nodes[a].join(" ")}L${s.nodes[b].join(" ")}"/>` +
    s.nodes.map((p, i) => `<circle cx="${p[0]}" cy="${p[1]}" r="${s.focus.includes(i) ? 6 : 4}"${s.focus.includes(i) ? ' class="focus"' : ""}/>`).join("") + "</svg>";
}

// Guilloche: overlapping hypotrochoids, the fine line work of security printing. Drawn once, decorative only.
let GUILLOCHE = null;
function guilloche() {
  if (GUILLOCHE) return GUILLOCHE;
  const paths = [];
  const curve = (R, r, d, turns, scale, rot) => {
    const pts = [], n = 720 * turns;
    for (let i = 0; i <= n; i++) {
      const t = i / n * 2 * Math.PI * turns;
      const x = (R - r) * Math.cos(t) + d * Math.cos((R - r) / r * t), y = (R - r) * Math.sin(t) - d * Math.sin((R - r) / r * t);
      const c = Math.cos(rot), s = Math.sin(rot);
      pts.push(`${(200 + scale * (x * c - y * s)).toFixed(1)} ${(200 + scale * (x * s + y * c)).toFixed(1)}`);
    }
    return "M" + pts.join("L");
  };
  for (let k = 0; k < 7; k++) paths.push(curve(96, 36, 38 + k * 6, 3, 1.55, k * 0.045));
  for (let k = 0; k < 4; k++) paths.push(curve(90, 30, 12 + k * 5, 1, 0.95, k * 0.11));
  GUILLOCHE = `<svg class="guilloche" viewBox="0 0 400 400" aria-hidden="true" focusable="false">${paths.map(p => `<path d="${p}"/>`).join("")}</svg>`;
  return GUILLOCHE;
}

// On narrow screens the case list scrolls sideways: keep the open case in view.
function revealCurrentCase() {
  const nav = document.querySelector(".rail-nav"), cur = nav && nav.querySelector('[aria-current="page"]');
  if (!cur || !cur.getBoundingClientRect || nav.scrollWidth <= nav.clientWidth) return;
  nav.scrollLeft += cur.getBoundingClientRect().left - nav.getBoundingClientRect().left - 16;
}
function shell(active, content) {
  return `<div class="shell">
  <header class="rail">
    <a class="brand" href="#/"><span class="brand-name">Fraud Network Investigator</span><span class="brand-sub">Browser demo on synthetic transactions. No model.</span></a>
    <nav class="rail-nav" aria-label="Guided cases">
      <a class="rail-link rail-home" href="#/"${active ? "" : ' aria-current="page"'}>All guided cases <span class="count">(${OV.cases.length})</span></a>
      <ul>${OV.cases.map(c => `<li><a class="rail-link" href="#/case/${encodeURIComponent(c.id)}/${c.default_view}"${active === c.id ? ' aria-current="page"' : ""}><span class="rail-case">${esc(shortName(c))}</span>${serial(c.event)}</a></li>`).join("")}</ul>
    </nav>
    <div class="rail-foot">
      <a href="${esc(OV.source_csv)}" download>Source CSV</a>
      <a href="${esc(OV.links.repository)}">Repository on GitHub</a>
      <a href="${esc(OV.links.local_app)}">Run the full explorer</a>
    </div>
  </header>
  <div class="page">${content}</div>
</div>`;
}

/* ---------------------------------------------------------------- introduction and case library */
function renderHome() {
  const ds = OV.dataset, views = OV.supported_views, first = OV.cases[0];
  document.title = "Fraud Network Investigator — static preview";
  const micro = "FNI SYNTHETIC DEMONSTRATION DATA   NOT IBM DATA   NO MODEL   ".repeat(14);
  $("#app").innerHTML = shell(null, `
  <section class="plate" aria-labelledby="intro-h">
    ${guilloche()}
    <div class="plate-body">
      <h1 id="intro-h">Inspect a transfer in the history that led to it</h1>
      <p class="lede">Each guided case selects one transaction from a synthetic CSV file and draws the earlier transfers
      of its payer and payee, within fixed limits. Every transfer keeps its line number in the source file, and every
      case downloads as a report. No model runs on this page.</p>
      <div class="plate-actions">
        <a class="btn primary" href="#/case/${encodeURIComponent(first.id)}/${first.default_view}">Open the first case</a>
        <a class="btn" href="${esc(OV.links.repository)}">Read the project on GitHub</a>
      </div>
    </div>
    <p class="microprint" aria-hidden="true">${micro}</p>
  </section>

  <section class="section" aria-labelledby="cases-h">
    <div class="section-head"><h2 id="cases-h">Guided cases</h2>
      <p>Authored examples of transaction structures, not detections. A structure alone does not establish wrongdoing.</p></div>
    <ul class="ledger">${OV.cases.map(c => `
      <li><a class="entry" href="#/case/${encodeURIComponent(c.id)}/${c.default_view}">
        <span class="entry-serial"><span class="serial-label">Source line</span>${serial(c.event)}</span>
        <span class="entry-main"><h3>${esc(c.title)}</h3><p>${esc(c.summary)}</p>
          <span class="entry-meta">Structure on lines ${c.structure.map(x => esc(x)).join(", ")}. ${c.views.filter(v => v.counts).map(v => `${v.hops === 1 ? "1 hop" : "2 hops"}: ${v.counts.accounts} accounts, ${v.counts.earlier_transfers} earlier transfers`).join(". ")}.</span></span>
        ${schematic(c.id)}
        <span class="entry-open">Open case</span>
      </a></li>`).join("")}
    </ul>
  </section>

  <section class="section" aria-labelledby="about-h">
    <div class="section-head"><h2 id="about-h">What this preview contains</h2></div>
    <div class="about">
      <div>
        <h3>What you can do here</h3>
        <ul>
          <li>Open the three guided cases, each in two precomputed views: ${views.map(v => `${esc(v.label)} (at most ${v.max_edges} earlier transfers and ${v.max_nodes} accounts)`).join("; ")}. Other limits and transactions need the local explorer.</li>
          <li>Read the transaction, a timeline of every drawn transfer, an interactive graph and per-currency totals.</li>
          <li>Download each case report as printable HTML or as JSON, without labels.</li>
          <li>Reveal the generator's designed labels for a view, retrospectively, with separate labelled reports. The labels are public teaching data; they stay out of the default views to keep the investigation honest, not because they are secret.</li>
        </ul>
        <p class="note">The full local explorer (any transaction, other limits, listing and filters) and the IBM machine-learning
        benchmark run on your machine: <a href="${esc(OV.links.local_app)}">read the instructions in the repository</a>.</p>
      </div>
      <div>
        <h3>Source data</h3>
        <dl class="fields">
          <dt>Dataset</dt><dd>${esc(ds.name)}</dd>
          <dt>Source file</dt><dd><a href="${esc(OV.source_csv)}" download>${esc(ds.source_file)}</a></dd>
          <dt>Rows</dt><dd>${ds.rows_read} read, ${ds.accepted} accepted, ${ds.rejected} intentionally invalid rows rejected</dd>
          <dt>Accounts</dt><dd>${OV.accounts} accounts, ${OV.transactions} transactions</dd>
          <dt>Period</dt><dd>${esc(ds.first)} to ${esc(ds.last)}</dd>
          <dt>Version</dt><dd>${esc(ds.version)}, seed ${esc(ds.seed)}</dd>
          <dt>License</dt><dd>${esc(ds.license.name)}</dd>
          <dt>SHA-256</dt><dd><code>${esc(ds.source_csv_sha256)}</code></dd>
        </dl>
      </div>
    </div>
  </section>`);
  revealCurrentCase();
}

/* ---------------------------------------------------------------- case page */
function money(x) { return Number(x).toLocaleString(undefined, {minimumFractionDigits: 2, maximumFractionDigits: 2}); }

async function renderCase(caseId, viewId, token) {
  const c = OV.cases.find(x => x.id === caseId);
  if (!c) throw new Error(`there is no guided case called "${caseId}" in this preview`);
  const v = c.views.find(x => x.id === viewId) || c.views.find(x => x.id === c.default_view);
  status(`Loading ${c.title} (${v.label})…`);
  const p = await getJSON(v.data);
  if (!isCurrent(token)) return false;
  const key = `${c.id}-${v.id}`, lab = revealed.get(key);
  const t = p.case.transaction, ctx = p.case.context, n = ctx.counts;
  document.title = `${c.title} — FNI static preview`;
  const timeline = [...ctx.edges].sort((a, b) => a.minute - b.minute || a.source_line - b.source_line);
  const summary = Object.entries(ctx.summary_of_shown_history).flatMap(([acct, s]) => [
    ...Object.entries(s.paid_out_by_payment_currency).map(([ccy, x]) => [acct, "paid out", ccy, x]),
    ...Object.entries(s.received_by_receiving_currency).map(([ccy, x]) => [acct, "received", ccy, x])]);
  const labelOf = sl => lab ? (sl === t.source_line ? lab.simulator_label.event_label : lab.simulator_label.context_labels[String(sl)]) : null;
  const sameAmount = e => e.amount_received === e.amount_paid && e.recv_ccy === e.pay_ccy;
  $("#app").innerHTML = shell(c.id, `
  <header class="case-head">
    <div><h1 id="case-h">${esc(c.title)}</h1><p>${esc(c.summary)}</p></div>
    <a class="case-serial" href="${esc(OV.source_csv)}" download><span class="serial-label">Source line of the selected transaction</span>${serial(t.source_line)}<span class="csv-note">Download the source CSV</span></a>
  </header>

  <div class="toolbar">
    <div class="seg" role="group" aria-label="Graph view">${c.views.map(x => `<a href="#/case/${encodeURIComponent(c.id)}/${x.id}"${x.id === v.id ? ' aria-current="page"' : ""}>${x.hops === 1 ? "1 hop" : "2 hops"}<span class="sr-only">: ${x.hops === 1 ? "payer and payee" : "payer, payee and their counterparties"}</span></a>`).join("")}</div>
    <div class="graph-tools" role="toolbar" aria-label="Graph controls"><button type="button" data-g="in" disabled>Zoom in</button><button type="button" data-g="out" disabled>Zoom out</button><button type="button" data-g="reset" disabled>Reset view</button><button type="button" data-g="png" disabled>Save image</button></div>
  </div>

  <div class="workspace"><div class="workspace-grid">
    <section class="sheet graph-sheet" aria-labelledby="ctx-h">
      <div class="graph-caption"><h2 id="ctx-h" class="sr-only">Earlier transfers</h2>
        <span><strong>${n.nodes_shown} accounts</strong>, ${n.history_edges_shown} earlier transfers and the selected transaction</span>
        <span>Hover or tap a dot on a line for its details.</span></div>
      <div id="graph" role="img" aria-label="Directed graph of this transaction and the earlier transfers listed in the timeline below"></div>
      <div class="graph-note"><p>History strictly before <strong>${esc(t.ts)}</strong>; other transfers in the same minute are excluded.</p>
        <details><summary>What is included</summary>
          <p>Earlier transfers are chosen by recency, within ${ctx.limits.max_edges} transfers and ${ctx.limits.max_nodes} accounts; the selected transaction is drawn in addition.
          Direct history: ${n.hop1_history_total} transfers, <strong>${n.hop1_history_omitted} not drawn</strong>${n.edges_skipped_by_node_budget ? `, ${n.edges_skipped_by_node_budget} skipped by the account limit` : ""}.${n.hop2.requested ? ` Hop 2: ${n.hop2.shown} transfers, at most ${n.hop2.per_account_limit} per account; totals are not counted.` : ""}</p>
        </details></div>
    </section>

    <aside class="sheet inspector" aria-labelledby="tx-h" data-source-line="${t.source_line}">
      <div>
        <h2 id="tx-h">Selected transaction</h2>
        <p class="amount"><span class="amount-value">${esc(t.amount_paid)}</span><span class="amount-ccy">${esc(t.pay_ccy)}</span></p>
        <dl class="fields">
          <dt>Payer</dt><dd><span class="who">${esc(t.src)}</span></dd>
          <dt>Payee</dt><dd><span class="who payee">${esc(t.dst)}</span>${t.src === t.dst ? ' <span class="chip">self-transfer</span>' : ""}</dd>
          <dt>Time</dt><dd>${esc(t.ts)}</dd>
          <dt>Received</dt><dd>${esc(t.amount_received)} ${esc(t.recv_ccy)}</dd>
          <dt>Format</dt><dd>${esc(t.fmt)}</dd>
          <dt>Source line</dt><dd>${serial(t.source_line)}</dd>
        </dl>
      </div>
      <section class="inspector-block" aria-labelledby="report-h">
        <h3 id="report-h">Case report</h3>
        <p>This view as a traceable report, without labels.</p>
        <div class="actions"><a class="btn" href="${esc(v.report_html)}" download>Download HTML</a><a class="btn" href="${esc(v.report_json)}" download>Download JSON</a></div>
      </section>
      <section class="inspector-block" aria-labelledby="lab-h">
        <h3 id="lab-h">Designed labels</h3>
        ${lab ? `<div class="retro"><p>${esc(lab.simulator_label.note)}</p>
          <dl class="fields"><dt>This transaction</dt><dd><strong>${esc(lab.simulator_label.event_label)}</strong></dd>
          <dt>Earlier transfers with label 1</dt><dd><strong>${lab.simulator_label.context_label_1_count}</strong> of ${Object.keys(lab.simulator_label.context_labels).length}</dd></dl>
          <div class="actions"><a class="btn" href="${esc(v.report_html_labels)}" download>HTML with labels</a><a class="btn" href="${esc(v.report_json_labels)}" download>JSON with labels</a><button type="button" id="hide-labels">Hide labels</button></div></div>`
        : `<p>Compare with the generator's designed labels after inspecting the case.</p>
          <div class="actions"><button type="button" id="reveal-labels">Reveal labels for this view</button></div>`}
        <p class="label-explanation">Retrospective teaching data, not a model prediction. Labels never change the graph, the timeline or the default reports.</p>
      </section>
    </aside>
  </div></div>

  <section class="guide" aria-labelledby="guide-h">
    <div><h2 id="guide-h">What to inspect</h2><p>The structure is on lines ${c.structure.map(x => x === t.source_line ? `<strong>${x}</strong>` : x).join(", ")}; the selected transaction is in bold.</p></div>
    <ul>${c.inspect.map(x => `<li>${esc(x)}</li>`).join("")}</ul>
  </section>
  <p class="caution"><strong>Context, not a conclusion.</strong> This is an authored example on invented data. No model was applied, and a network structure alone does not establish wrongdoing.</p>

  <section class="timeline-section" aria-labelledby="timeline-h">
    <div class="section-head"><h2 id="timeline-h">Timeline, oldest first</h2><p>Every transfer drawn in the graph. Select a line number to find the transfer in the graph.</p></div>
    <div class="table-wrap" role="region" tabindex="0" aria-label="Transaction timeline; scroll sideways for more columns"><table>
      <thead><tr><th scope="col">Line</th><th scope="col">Time</th><th scope="col">Context</th><th scope="col">Payer → payee</th><th scope="col" class="num">Paid</th><th scope="col" class="num">Received</th><th scope="col">Format</th>${lab ? '<th scope="col">Label</th>' : ""}</tr></thead>
      <tbody>${timeline.map(e => `<tr${e.role === "event" ? ' class="event"' : ""}>
        <td><button type="button" class="line-btn" data-line="${e.source_line}" aria-label="Show line ${e.source_line} in the graph">${serial(e.source_line)}</button></td>
        <td>${esc(e.ts)}</td>
        <td>${e.role === "event" ? "Selected" : (e.hop === 2 ? "Hop 2" : "Earlier")}</td>
        <td>${esc(e.src)} → ${esc(e.dst)}</td>
        <td class="num">${esc(e.amount_paid)} ${esc(e.pay_ccy)}</td>
        <td class="num">${sameAmount(e) ? '<span class="muted">same</span>' : `${esc(e.amount_received)} ${esc(e.recv_ccy)}`}</td>
        <td>${esc(e.fmt)}</td>${lab ? `<td class="label-cell">${esc(labelOf(e.source_line))}</td>` : ""}</tr>`).join("")}</tbody></table></div>
  </section>

  <details class="currency-section"><summary>Shown history per currency</summary>
    <p class="muted small" style="margin-top:8px">Totals cover the drawn history only. Currencies are never added together.</p>
    <div class="table-wrap" role="region" tabindex="0" aria-label="Currency totals; scroll sideways for more columns"><table>
      <thead><tr><th scope="col">Account</th><th scope="col">Direction</th><th scope="col">Currency</th><th scope="col" class="num">Transfers</th><th scope="col" class="num">Total</th></tr></thead>
      <tbody>${summary.map(([a, d, ccy, x]) => `<tr><td>${esc(a)}</td><td>${d}</td><td>${esc(ccy)}</td><td class="num">${x.transfers}</td><td class="num">${money(x.total)}</td></tr>`).join("") || '<tr><td colspan="5" class="muted">No earlier transfers.</td></tr>'}</tbody></table></div>
  </details>`);
  status("");
  revealCurrentCase();
  drawGraph(p.figure, `fni-graph-${key}`);
  wireTimeline();
  const rv = $("#reveal-labels");
  if (rv) rv.onclick = async () => {
    const mine = navSeq;                          // the page this reveal belongs to
    rv.disabled = true;
    status("Loading the retrospective labels…");
    try {
      const labels = await getJSON(v.labels);
      if (!isCurrent(mine)) return;               // navigated away: ignore the late response
      revealed.set(key, labels);
      await renderCase(c.id, v.id, mine);
    } catch (e) {
      if (!isCurrent(mine)) return;
      status("Labels could not be loaded: " + e.message, true);
      rv.disabled = false;
    }
  };
  const hd = $("#hide-labels");
  if (hd) hd.onclick = () => { revealed.delete(key); renderCase(c.id, v.id, navSeq); };
  return true;
}

// Timeline line numbers find their transfer in the graph: the graph scrolls into view and shows that transfer's details.
let timelineWired = false;
function wireTimeline() {
  const app = $("#app");
  if (timelineWired || !app || !app.addEventListener) return;
  timelineWired = true;                           // one delegated listener on #app serves every rendered case
  app.addEventListener("click", ev => {
    const b = ev.target.closest && ev.target.closest(".line-btn");
    if (!b) return;
    const el = $("#graph"), line = b.dataset.line;
    if (!el || !el.data || !window.Plotly || !Plotly.Fx) return;
    let hit = null;
    el.data.forEach((tr, i) => {
      if (!String(tr.meta || "").endsWith("-hover")) return;
      (tr.hovertext || []).forEach((h, j) => { if (String(h).startsWith(`<b>Line ${line}</b>`)) hit = {curveNumber: i, pointNumber: j}; });
    });
    if (!hit) return;
    el.scrollIntoView({behavior: reducedMotion() ? "auto" : "smooth", block: "center"});
    setTimeout(() => Plotly.Fx.hover(el, [hit]), reducedMotion() ? 0 : 350);
  });
}

/* ---- graph presentation (shared logic with the local explorer): theme, size and controls only.
   The figure's data (positions, transfers, hover text) is used exactly as exported. */
const GRAPH_DARK = {"edge-history": "#7f978e", "edge-hop2": "#5d7369", "edge-event": "#ff7d66", "node-payer": "#7aa2ff",
                    "node-payee": "#5ad1c0", "node-self": "#e0b062", "node-other": "#9db3aa"};
/* Returns a NEW, styled figure: the original (for example a cached case) is never modified, so drawing the same case
   again (label reveal or hide, revisit, resize) always starts from the exported figure. Plotly also writes into the
   objects it is given, which then belong to the copy only. */
function prepareFigure(original, width) {
  const fig = JSON.parse(JSON.stringify(original));
  const dark = matchMedia("(prefers-color-scheme: dark)").matches;
  const compact = width < 560;
  const L = fig.layout;
  L.font = {...(L.font || {}), color: dark ? "#e2ede7" : "#10241f", size: compact ? 11 : 12};
  L.legend = {...(L.legend || {}), font: {size: compact ? 11 : 12}};
  const aspect = (L.meta && L.meta.aspect) || 0.6;
  L.height = Math.round(Math.min(compact ? 520 : 640, Math.max(compact ? 330 : 400, width * aspect + 70)));
  L.dragmode = matchMedia("(pointer: coarse)").matches ? false : "pan";   // touch: keep page scrolling
  if (compact) {
    // narrow screens: smaller marks, role-only chips, and account names left to the tap/hover and the timeline
    for (const tr of fig.data) {
      const tag = String(tr.meta || "");
      if (tag.startsWith("node-")) {
        tr.mode = "markers";
        if (tr.marker) tr.marker = {...tr.marker, size: Math.round((tr.marker.size || 15) * 0.7)};
      }
      if (tr.line && tag.startsWith("edge-")) tr.line = {...tr.line, width: Math.max(1.2, tr.line.width * 0.8)};
    }
    for (const a of L.annotations || []) {
      if (String(a.name || "").startsWith("label-")) { a.text = String(a.text).split(" · ")[0]; a.yshift = a.yshift > 0 ? 22 : -22; a.font = {...(a.font || {}), size: 11}; }
      else if (a.standoff) { a.standoff = Math.round(a.standoff * 0.7); a.arrowwidth = Math.max(1.2, (a.arrowwidth || 1.6) * 0.8); }
    }
  }
  if (dark) {
    for (const tr of fig.data) {
      const c = GRAPH_DARK[String(tr.meta || "").replace(/-hover$/, "")];
      if (!c) continue;
      if (tr.line) tr.line = {...tr.line, color: c};
      if (tr.marker) tr.marker = {...tr.marker, color: c, line: tr.marker.line ? {...tr.marker.line, color: "#121d19"} : undefined};
    }
    for (const a of L.annotations || []) {
      if (GRAPH_DARK[a.name]) a.arrowcolor = GRAPH_DARK[a.name];
      const tag = String(a.name || "").replace(/^label-/, "");
      if (String(a.name || "").startsWith("label-")) {   // payer / payee chips
        a.bgcolor = "rgba(18,29,25,0.94)";
        a.bordercolor = GRAPH_DARK[tag] || a.bordercolor;
        a.font = {...(a.font || {}), color: "#e2ede7"};
      }
    }
    L.hoverlabel = {...(L.hoverlabel || {}), bgcolor: "#16241f", bordercolor: "#3a554c", font: {...((L.hoverlabel || {}).font || {}), color: "#e2ede7"}};
  }
  return fig;
}
function wireGraphControls(el, bar, fig, filename) {
  if (!bar) return;
  const m = fig.layout.meta || {};
  const zoom = f => {
    const xr = el.layout.xaxis.range, yr = el.layout.yaxis.range;
    const cx = (xr[0] + xr[1]) / 2, cy = (yr[0] + yr[1]) / 2, hx = (xr[1] - xr[0]) * f / 2, hy = (yr[1] - yr[0]) * f / 2;
    Plotly.relayout(el, {"xaxis.range": [cx - hx, cx + hx], "yaxis.range": [cy - hy, cy + hy]});
  };
  const act = {in: () => zoom(0.75), out: () => zoom(1 / 0.75),
               reset: () => Plotly.relayout(el, {"xaxis.range": m.x_range, "yaxis.range": m.y_range}),
               png: () => Plotly.downloadImage(el, {format: "png", filename, width: 1400, height: Math.round(1400 * (m.aspect || 0.6)) + 80, scale: 1})};
  for (const b of bar.querySelectorAll("button[data-g]")) { b.disabled = false; b.onclick = () => act[b.dataset.g](); }
}

function drawGraph(fig, filename) {
  const el = $("#graph");
  try {
    if (!window.Plotly) throw new Error("the plotly.js file did not load");
    const shown = prepareFigure(fig, el.clientWidth || 800);
    Plotly.newPlot(el, shown.data, shown.layout, {responsive: true, displaylogo: false, displayModeBar: false,
                                                  scrollZoom: false, doubleClick: "reset"});
    wireGraphControls(el, document.querySelector(".graph-tools"), shown, filename);
  } catch (e) {
    el.removeAttribute("role");
    const bar = document.querySelector(".graph-tools");
    if (bar) bar.hidden = true;
    el.innerHTML = `<p class="error">The graph could not be drawn (${esc(e.message)}). The timeline, the summaries and the reports on this page are complete without it.</p>`;
  }
}

/* ---------------------------------------------------------------- router */
function parseHash(hash) {
  try { return (hash || "#/").slice(2).split("/").map(decodeURIComponent); }
  catch (e) { throw new Error("this address is not valid (it contains a malformed %-encoding). Use the link below to return to the introduction."); }
}
async function route() {
  const token = ++navSeq;
  try {
    const parts = parseHash(location.hash);
    if (!OV) OV = await getJSON("data/overview.json");
    if (!isCurrent(token)) return;
    if (parts[0] === "case") { if (!(await renderCase(parts[1], parts[2], token))) return; }
    else renderHome();
    status("");
  } catch (e) {
    if (!isCurrent(token)) return;
    $("#app").innerHTML = '<p class="route-error"><a href="#/">Back to the guided cases</a></p>';
    document.title = "Error — FNI static preview";
    status("Something went wrong: " + e.message, true);
  }
  focusMain();
}
// "Skip to content" moves the keyboard focus to the main content without touching the hash (a hash
// change would be routed and would leave the current case).
document.querySelector(".skip").addEventListener("click", e => { e.preventDefault(); $("#main").focus(); });
addEventListener("hashchange", route);
route();

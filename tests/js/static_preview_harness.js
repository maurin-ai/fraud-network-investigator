// Client-side harness for the static preview (no dependencies; Node >= 18).
// Runs the REAL exported assets/app.js in an isolated vm context with:
//  * a minimal DOM: elements by id (static ones from index.html, dynamic ones looked up in #app's HTML),
//  * a fetch that serves the exported site's files and can HOLD any URL until the test releases it,
//  * a fake Plotly that records what was drawn.
//  * options per environment: the graph's width (phone or desktop) and the colour scheme.
// Usage: node static_preview_harness.js <site-dir> [<local-explorer-index.html>]
//   -> prints one JSON object with every scenario's result.
"use strict";
const fs = require("fs");
const path = require("path");
const vm = require("vm");

const SITE = path.resolve(process.argv[2]);
const APP = fs.readFileSync(path.join(SITE, "assets/app.js"), "utf8");
const LOCAL_INDEX = process.argv[3] ? fs.readFileSync(path.resolve(process.argv[3]), "utf8") : null;
const tick = () => new Promise(r => setImmediate(r));
async function settle(n = 20) { for (let i = 0; i < n; i++) await tick(); }

function makeEnv(opts = {}) {
  const held = new Map();                 // url -> {release}
  const holdSet = new Set();
  const requests = [];
  const plots = [];
  let focused = null;
  const listeners = {};
  const staticIds = {};
  let appHTML = "";
  let generation = 0;
  const dynamic = new Map();              // id -> element, reset when #app is re-rendered

  function el(id) {
    return {
      id, innerHTML: "", textContent: "", className: "", hidden: false, disabled: false, onclick: null,
      clientWidth: id === "graph" ? (opts.graphWidth || 0) : 0,
      _listeners: {}, attrs: {},
      focus() { focused = id; },
      removeAttribute(a) { delete this.attrs[a]; },
      setAttribute(a, v) { this.attrs[a] = v; },
      addEventListener(type, fn) { (this._listeners[type] = this._listeners[type] || []).push(fn); },
    };
  }
  for (const id of ["status", "main", "skip"]) staticIds[id] = el(id);
  const app = el("app");
  Object.defineProperty(app, "innerHTML", {
    get: () => appHTML,
    set: v => { appHTML = v; generation++; dynamic.clear(); },
  });
  staticIds.app = app;

  const document = {
    title: "",
    querySelector(sel) {
      if (sel === ".skip") return staticIds.skip;
      if (sel.startsWith("#")) {
        const id = sel.slice(1);
        if (staticIds[id]) return staticIds[id];
        if (!new RegExp(`id="${id}"`).test(appHTML)) return null;
        if (!dynamic.has(id)) dynamic.set(id, el(id));
        return dynamic.get(id);
      }
      if (sel === ".seg a[aria-current]") {
        const m = appHTML.match(/<a[^>]*aria-current="page"[^>]*>([^<]*)<\/a>/);
        return m ? {textContent: m[1]} : null;
      }
      return null;
    },
  };
  const location = {hash: "#/"};
  const win = {
    document, location, console,
    setTimeout, clearTimeout, Promise, JSON, Map, Set, Error, URIError, Number, String, Object, Array, encodeURIComponent, decodeURIComponent,
    matchMedia: q => ({matches: (/dark/.test(q) && !!opts.dark) || (/coarse/.test(q) && !!opts.coarse)}),
    scrollTo: () => {},
    addEventListener: (type, fn) => { (listeners[type] = listeners[type] || []).push(fn); },
    Plotly: {newPlot: (target, data, layout) => {
      plots.push({target: target.id, data: JSON.stringify(data), layout: JSON.stringify(layout)});
      // like plotly.js, write into the objects it was given (a cached figure must never receive these)
      for (const tr of data) tr.uid = tr.uid || "plotly-" + plots.length;
      layout.xaxis = {...(layout.xaxis || {}), autorange: false};
    }},
    fetch: url => {
      requests.push(url);
      const file = path.join(SITE, url.split("?")[0]);
      const respond = () => {
        if (!file.startsWith(SITE) || !fs.existsSync(file)) return {ok: false, status: 404, json: async () => ({})};
        const text = fs.readFileSync(file, "utf8");
        return {ok: true, status: 200, json: async () => JSON.parse(text)};
      };
      if (!holdSet.has(url)) return Promise.resolve(respond());
      return new Promise(resolve => held.set(url, {release: () => resolve(respond())}));
    },
  };
  win.window = win;
  const ctx = vm.createContext(win);
  return {
    ctx, location, document, requests, plots,
    get appHTML() { return appHTML; },
    get status() { return staticIds.status; },
    get focused() { return focused; },
    hold(url) { holdSet.add(url); },
    release(url) { holdSet.delete(url); const h = held.get(url); held.delete(url); if (h) h.release(); },
    navigate(hash) { location.hash = hash; for (const fn of listeners.hashchange || []) fn(); },
    start() { vm.runInContext(APP, ctx, {filename: "app.js"}); },
    click(id) { const e = document.querySelector("#" + id); return e && e.onclick ? e.onclick() : null; },
    skipClick() {
      const ev = {defaultPrevented: false, preventDefault() { this.defaultPrevented = true; }};
      for (const fn of staticIds.skip._listeners.click || []) fn(ev);
      return ev.defaultPrevented;
    },
  };
}

const read = rel => JSON.parse(fs.readFileSync(path.join(SITE, rel), "utf8"));
function pageState(env) {
  const h1 = (env.appHTML.match(/<h1[^>]*>([^<]*)<\/h1>/) || [])[1] || null;
  const tx = (env.appHTML.match(/data-source-line="(\d+)"/) || [])[1] || null;
  const reports = [...env.appHTML.matchAll(/href="(reports\/[^"]+)"/g)].map(m => m[1]);
  return {hash: env.location.hash, h1, title: env.document.title, transactionLine: tx ? Number(tx) : null,
          reports, hasRetro: /class="retro"/.test(env.appHTML), status: env.status.textContent,
          statusClass: env.status.className, lastPlot: env.plots.length ? env.plots[env.plots.length - 1].data : null};
}
const figureOf = key => JSON.stringify(read(`data/cases/${key}.json`).figure.data);

async function outOfOrderCases() {
  const env = makeEnv();
  env.start(); await settle();
  env.hold("data/cases/circular-hop2.json");
  env.navigate("#/case/circular/hop2"); await settle();          // request pending (held)
  env.navigate("#/case/payroll-like/hop1"); await settle();      // newer navigation completes first
  const beforeRelease = pageState(env);
  env.release("data/cases/circular-hop2.json"); await settle();  // the older response arrives last
  const after = pageState(env);
  return {beforeRelease, after, expectedPlot: after.lastPlot === figureOf("payroll-like-hop1"),
          requests: env.requests};
}

async function navigationDuringLabelRequest() {
  const env = makeEnv();
  env.start(); await settle();
  env.navigate("#/case/payroll-like/hop1"); await settle();
  env.hold("data/labels/payroll-like-hop1.json");
  const pending = env.click("reveal-labels"); await settle();    // label request pending
  env.navigate("#/case/circular/hop1"); await settle();
  const beforeRelease = pageState(env);
  env.release("data/labels/payroll-like-hop1.json"); await pending; await settle();
  const after = pageState(env);
  env.navigate("#/case/payroll-like/hop1"); await settle();      // the stale reveal was not applied
  const back = pageState(env);
  // a reveal that completes on the current page still works
  env.click("reveal-labels"); await settle();
  const revealedNow = pageState(env);
  return {beforeRelease, after, expectedPlot: after.lastPlot === figureOf("circular-hop1"), back, revealedNow};
}

async function skipLink() {
  const env = makeEnv();
  env.start(); await settle();
  env.navigate("#/case/collection-hub/hop2"); await settle();
  const before = pageState(env);
  const prevented = env.skipClick(); await settle();
  return {before, after: pageState(env), prevented, focused: env.focused};
}

async function malformedHashes() {
  const env = makeEnv();
  env.location.hash = "#/case/%E0%A4%A/hop1";                     // invalid percent-encoding at first load
  env.start(); await settle();
  const atLoad = {...pageState(env), introLink: /href="#\/"/.test(env.appHTML)};
  env.navigate("#/"); await settle();                              // recovery through the introduction link
  const recovered = {...pageState(env), home: /Guided cases/.test(env.appHTML)};
  env.navigate("#/case/circular/%ZZ"); await settle();             // malformed while browsing
  const later = {...pageState(env), introLink: /href="#\/"/.test(env.appHTML)};
  env.navigate("#/case/circular/hop1"); await settle();
  return {atLoad, recovered, later, afterRecovery: pageState(env)};
}

// what a drawn graph looks like: sizes, widths and chips that compact or dark styling changes
function graphLook(plot) {
  const data = JSON.parse(plot.data), layout = JSON.parse(plot.layout);
  const byMeta = m => data.find(t => t.meta === m);
  const ann = layout.annotations || [];
  const ev = ann.find(a => a.name === "edge-event");
  return {payerSize: byMeta("node-payer").marker.size, payeeSize: byMeta("node-payee").marker.size,
          otherSize: byMeta("node-other").marker.size, otherMode: byMeta("node-other").mode,
          eventWidth: byMeta("edge-event").line.width, historyWidth: byMeta("edge-history").line.width,
          eventStandoff: ev.standoff, eventArrowWidth: ev.arrowwidth,
          chips: ann.filter(a => String(a.name).startsWith("label-")).map(a => [a.text, a.yshift, a.font.size]),
          payerColor: byMeta("node-payer").marker.color, height: layout.height};
}
const lastPlot = env => env.plots[env.plots.length - 1];

async function revealHideCycles(opts) {
  const env = makeEnv(opts);
  env.start(); await settle();
  env.navigate("#/case/circular/hop2"); await settle();
  const first = lastPlot(env);
  const steps = [];
  for (let i = 0; i < 3; i++) {
    await env.click("reveal-labels"); await settle();
    steps.push({revealed: pageState(env).hasRetro, plot: lastPlot(env)});
    env.click("hide-labels"); await settle();
    steps.push({revealed: pageState(env).hasRetro, plot: lastPlot(env)});
  }
  return {first: graphLook(first), looks: steps.map(s => graphLook(s.plot)), revealed: steps.map(s => s.revealed),
          identical: steps.map(s => s.plot.data === first.data && s.plot.layout === first.layout),
          plotCount: env.plots.length};
}

async function revisitCachedCase(opts) {
  const env = makeEnv(opts);
  env.start(); await settle();
  const visits = [];
  for (const h of ["#/case/circular/hop2", "#/case/payroll-like/hop1", "#/case/circular/hop2", "#/case/payroll-like/hop1",
                   "#/", "#/case/circular/hop2"]) {
    env.navigate(h); await settle();
    if (h !== "#/") visits.push({hash: h, plot: lastPlot(env)});
  }
  const same = h => { const v = visits.filter(x => x.hash === h);
                      return v.every(x => x.plot.data === v[0].plot.data && x.plot.layout === v[0].plot.layout); };
  return {circularSame: same("#/case/circular/hop2"), payrollSame: same("#/case/payroll-like/hop1"),
          circular: graphLook(visits[0].plot), circularLast: graphLook(visits[visits.length - 1].plot),
          fetches: env.requests.filter(u => u === "data/cases/circular-hop2.json").length};
}

// prepareFigure from app.js and from the local explorer's page: never modifies its input, for every view, width and scheme
async function preparationIsPure() {
  const views = ["circular-hop1", "circular-hop2", "collection-hub-hop1", "collection-hub-hop2", "payroll-like-hop1",
                 "payroll-like-hop2"];
  const local = LOCAL_INDEX && (() => {
    const src = LOCAL_INDEX.match(/const GRAPH_DARK = [\s\S]*?\nfunction prepareFigure[\s\S]*?\n}\n/);
    return src ? src[0] : null;
  })();
  const out = {localFound: !!local, cases: []};
  for (const opts of [{graphWidth: 343}, {graphWidth: 343, dark: true, coarse: true}, {graphWidth: 1000},
                      {graphWidth: 1000, dark: true}]) {
    const impls = {app: (() => { const env = makeEnv(opts); env.start(); return env.ctx.prepareFigure; })()};
    if (local) {
      const ctx = vm.createContext({matchMedia: q => ({matches: (/dark/.test(q) && !!opts.dark) || (/coarse/.test(q) && !!opts.coarse)}),
                                    JSON, Math, String, Object, Array, Number});
      vm.runInContext(local + "\nthis.prepareFigure = prepareFigure;", ctx, {filename: "index.html#prepareFigure"});
      impls.local = ctx.prepareFigure;
    }
    for (const [impl, prepare] of Object.entries(impls)) {
      for (const v of views) {
        const original = read(`data/cases/${v}.json`).figure;
        const before = JSON.stringify(original);
        const a = prepare(original, opts.graphWidth), b = prepare(original, opts.graphWidth);
        out.cases.push({impl, view: v, opts, unchanged: JSON.stringify(original) === before,
                        newObject: a !== original && a.data !== original.data && a.layout !== original.layout,
                        repeatable: JSON.stringify(a) === JSON.stringify(b),
                        payerSize: a.data.find(t => t.meta === "node-payer").marker.size,
                        originalPayerSize: original.data.find(t => t.meta === "node-payer").marker.size});
      }
    }
  }
  return out;
}

// every drawn transfer has a timeline line button, and every button names a transfer drawn in the graph
async function timelineLinks() {
  const env = makeEnv({graphWidth: 900});
  env.start(); await settle();
  const out = {};
  for (const c of ["circular", "collection-hub", "payroll-like"]) for (const v of ["hop1", "hop2"]) {
    env.navigate(`#/case/${c}/${v}`); await settle();
    const p = read(`data/cases/${c}-${v}.json`);
    const buttons = [...env.appHTML.matchAll(/class="line-btn" data-line="(\d+)"/g)].map(m => Number(m[1]));
    const hover = [];
    for (const tr of p.figure.data) if (String(tr.meta || "").endsWith("-hover")) for (const t of tr.hovertext) hover.push(Number(/<b>Line (\d+)<\/b>/.exec(t)[1]));
    out[`${c}-${v}`] = {buttons: buttons.sort((x, y) => x - y), edges: p.case.context.edges.map(e => e.source_line).sort((x, y) => x - y),
                        hover: hover.sort((x, y) => x - y), inspectorLine: pageState(env).transactionLine, event: p.case.source_line};
  }
  return out;
}

const unhandled = [];   // an async error escaping app.js (for example from route) is a failure, not a crash
process.on("unhandledRejection", e => unhandled.push(String(e && e.message || e)));

(async () => {
  const out = {};
  const scenarios = {outOfOrderCases, navigationDuringLabelRequest, skipLink, malformedHashes, preparationIsPure,
                     revealHidePhone: () => revealHideCycles({graphWidth: 343}),
                     revealHideDesktopDark: () => revealHideCycles({graphWidth: 900, dark: true}),
                     revisitPhone: () => revisitCachedCase({graphWidth: 343}),
                     revisitDesktop: () => revisitCachedCase({graphWidth: 900}), timelineLinks};
  for (const [name, fn] of Object.entries(scenarios)) {
    try { out[name] = await fn(); } catch (e) { out[name] = {harnessError: String(e && e.stack || e)}; }
  }
  await settle();
  out.unhandledRejections = unhandled;
  process.stdout.write(JSON.stringify(out));
})();

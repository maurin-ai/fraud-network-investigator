// Client-side harness for the static preview (no dependencies; Node >= 18).
// Runs the REAL exported assets/app.js in an isolated vm context with:
//  * a minimal DOM: elements by id (static ones from index.html, dynamic ones looked up in #app's HTML),
//  * a fetch that serves the exported site's files and can HOLD any URL until the test releases it,
//  * a fake Plotly that records what was drawn.
// Usage: node static_preview_harness.js <site-dir>   -> prints one JSON object with every scenario's result.
"use strict";
const fs = require("fs");
const path = require("path");
const vm = require("vm");

const SITE = path.resolve(process.argv[2]);
const APP = fs.readFileSync(path.join(SITE, "assets/app.js"), "utf8");
const tick = () => new Promise(r => setImmediate(r));
async function settle(n = 20) { for (let i = 0; i < n; i++) await tick(); }

function makeEnv() {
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
    matchMedia: () => ({matches: false}),
    scrollTo: () => {},
    addEventListener: (type, fn) => { (listeners[type] = listeners[type] || []).push(fn); },
    Plotly: {newPlot: (target, data) => { plots.push({target: target.id, data: JSON.stringify(data)}); }},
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
  const tx = (env.appHTML.match(/Transaction · line (\d+)/) || [])[1] || null;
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

const unhandled = [];   // an async error escaping app.js (for example from route) is a failure, not a crash
process.on("unhandledRejection", e => unhandled.push(String(e && e.message || e)));

(async () => {
  const out = {};
  for (const [name, fn] of Object.entries({outOfOrderCases, navigationDuringLabelRequest, skipLink, malformedHashes})) {
    try { out[name] = await fn(); } catch (e) { out[name] = {harnessError: String(e && e.stack || e)}; }
  }
  await settle();
  out.unhandledRejections = unhandled;
  process.stdout.write(JSON.stringify(out));
})();

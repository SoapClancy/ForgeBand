// A tiny stand-in for a browser: enough for the own script of panel.html to run unchanged in the
// JavaScript engine of the system. test_page.py puts the page, its script and a test around this.
"use strict";
class Node0 {
  constructor(tag) { this.tag = tag; this.kids = []; this.parent = null; this.attrs = {}; this.on = {}; this.capture = {}; this.dataset = {}; this.cls = ""; this._hidden = false; this.disabled = false; this.value = ""; this.checked = false; this.open = false; this.title = "";
    this.style = {}; this.scrollTop = 0; this.scrollHeight = 0; this.clientHeight = 0; }
  get hidden() { return this._hidden; } set hidden(v) { this._hidden = !!v; }
  get className() { return this.cls; } set className(v) { this.cls = v; }
  get classList() { const me = this, all = () => me.cls.split(" ").filter(Boolean);
    return { toggle(c, on) { const s = new Set(all()); (on === undefined ? !s.has(c) : on) ? s.add(c) : s.delete(c); me.cls = [...s].join(" "); }, remove(c) { me.cls = all().filter(x => x !== c).join(" "); }, contains: c => all().includes(c) }; }
  append(...ks) { for (const k of ks) { const n = k instanceof Node0 ? k : text(String(k)); if (n.parent) n.parent.kids = n.parent.kids.filter(x => x !== n); n.parent = this; this.kids.push(n); } }
  replaceChildren(...ks) { this.kids.forEach(k => k.parent = null); this.kids = []; this.append(...ks); }
  get firstChild() { return this.kids[0] || null; }
  get children() { return this.kids.filter(k => k.tag !== "#text"); }
  get textContent() { return this.tag === "#text" ? this.data : this.kids.map(k => k.textContent).join(""); }
  set textContent(v) { this.replaceChildren(...(v === "" ? [] : [String(v)])); }
  setAttribute(k, v) { this.attrs[k] = String(v); if (k === "class") this.cls = String(v); }
  getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; }
  removeAttribute(k) { delete this.attrs[k]; if (k === "class") this.cls = ""; }
  addEventListener(t, f, capture = false) { const all = capture ? this.capture : this.on; (all[t] = all[t] || []).push(f); }
  fire(type, more) { let stopped = false; const e = Object.assign({ type, target: this, preventDefault() {}, stopPropagation() { stopped = true; } }, more);
    const path = []; for (let n = this; n; n = n.parent) path.push(n);
    for (const n of [...path].reverse()) for (const f of n.capture[type] || []) if (!stopped) f(e);
    for (const n of path) for (const f of n.on[type] || []) if (!stopped) f(e); if (!stopped) for (const f of document.on[type] || []) f(e); }
  dispatchEvent(e) { this.fire(e.type); }
  click() { if (!this.disabled) this.fire("click"); }
  focus() { document.activeElement = this; } select() {} scrollIntoView() {}
  contains(n) { return [...this.all()].includes(n); }
  get parentElement() { return this.parent; } get isConnected() { return body.contains(this); }
  near(by) { const all = this.parent.children; return all[all.indexOf(this) + by] || null; } get previousElementSibling() { return this.near(-1); } get nextElementSibling() { return this.near(1); }
  beside(n, by) { const to = this.parent; n.parent.kids = n.parent.kids.filter(x => x !== n); to.kids.splice(to.kids.indexOf(this) + by, 0, n); n.parent = to; } before(n) { this.beside(n, 0); } after(n) { this.beside(n, 1); }
  showModal() { this.open = true; } close() { this.open = false; }
  requestSubmit() { this.fire("submit"); }
  getBoundingClientRect() { return { left: 0, top: 0, right: 0, bottom: 0, width: 0, height: 0 }; }
  *all() { yield this; for (const k of this.kids) yield* k.all(); }
  matches(s) { return s === "[data-key]" ? "key" in this.dataset : s[0] === "." ? this.cls.split(" ").includes(s.slice(1)) : this.tag === s; }
  querySelectorAll(s) { return [...this.all()].filter(n => n !== this && n.matches(s)); }
  querySelector(s) { return this.querySelectorAll(s)[0] || null; }
}
function text(s) { const n = new Node0("#text"); n.data = s; return n; }
const body = new Node0("body");
globalThis.document = { on: {}, body, title: "", hidden: false, activeElement: body,
  createElement: t => new Node0(t), createElementNS: (ns, t) => new Node0(t),
  getElementById: id => [...body.all()].find(n => n.attrs.id === id) || null,
  querySelectorAll: s => body.querySelectorAll(s),
  querySelector: s => body.querySelector(s),
  addEventListener(t, f) { (this.on[t] = this.on[t] || []).push(f); } };
function build(spec, into) {
  for (const s of spec) {
    if (typeof s === "string") { into.append(s); continue; }
    const n = new Node0(s.t);
    for (const [k, v] of Object.entries(s.a)) { n.setAttribute(k, v === null ? "" : v); if (k === "hidden") n.hidden = true; if (k === "class") n.cls = v; }
    into.append(n); build(s.k, n);
  }
}
globalThis.Event = class { constructor(type) { this.type = type; } };
globalThis.measured = new Set();      // what the page wants to know the size of
globalThis.resized = new Map();
globalThis.ResizeObserver = class { constructor(f) { this.f = f; } observe(e) { measured.add(e); resized.set(e, this.f); } disconnect() { measured.clear(); resized.clear(); } };
globalThis.AbortSignal = { timeout: () => null };
globalThis.URLSearchParams = class { constructor(o) { this.o = o; } toString() { return Object.entries(this.o).map(([k, v]) => k + "=" + encodeURIComponent(v)).join("&"); } };
globalThis.localStorage = { d: {}, getItem(k) { return k in this.d ? this.d[k] : null; }, setItem(k, v) { this.d[k] = String(v); } };
globalThis.selected = false;
globalThis.getSelection = () => ({ isCollapsed: !globalThis.selected });
globalThis.setInterval = () => 0;
globalThis.posts = [];
globalThis.copied = [];
globalThis.navigator = { clipboard: { writeText: async t => { globalThis.copied.push(t); } } };
globalThis.sims = null;        // what /sims answers
globalThis.looks = 0;
globalThis.talk = [];         // what /look answers
globalThis.item = null;       // and for one that was noted down
globalThis.job = {};          // and what a task has beside the usual
globalThis.world = null;       // what /data answers
globalThis.answer = () => ({ done: ["p"], bad: [] });      // what /do answers
globalThis.run = "{{RUN}}";      // which dashboard answers; the page is of this one
globalThis.reloads = 0;
globalThis.location = { hash: "", pathname: "/", reload() { globalThis.reloads++; } };
globalThis.history = { replaceState(a, b, to) { location.hash = to[0] === "#" ? to : ""; } };
globalThis.turned = [];
globalThis.addEventListener = (t, f) => { if (t === "hashchange") turned.push(f); };
globalThis.scrollTo = () => {};
globalThis.fetch = async (url, o) => Object.assign(await answers(url, o), { headers: { get: () => globalThis.run } });
const answers = async (url, o) => {
  if (url.split("?")[0] === "/data") globalThis.away = url.includes("away");
  if (url.split("?")[0] === "/data") return { ok: true, json: async () => JSON.parse(JSON.stringify(globalThis.world)) };
  if (url === "/sims") { globalThis.looks++; return { ok: !!globalThis.sims, json: async () => globalThis.sims }; }
  if (url === "/prompts") return { ok: true, json: async () => WORDS };
  if (url === "/do") { const b = JSON.parse(o.body); globalThis.posts.push(b); const r = globalThis.answer(b); return { ok: true, json: async () => r }; }
  if (url.includes("item=")) { globalThis.asked = url; return { ok: true, json: async () => globalThis.item }; }
  return { ok: true, json: async () => ({ talk: globalThis.talk, changes: [], title: "T", stand: "在做", mood: "busy", owner: null, waits: [], risk: "一般", near: [], does: [], body: "", story: [], issues: [], spent: [], begun: null, ended: null, id: 1, ...globalThis.job }) };
};
const NOW = 1800000000;
const agent = (id, name, more) => Object.assign({ id, name, provider: "claude", roles: ["开发"], mood: "idle", words: "空闲，叫得醒", quiet: 5, paused: false, reach: true, proven: true, unread: 0, woken: 0, account: "claude", joined: NOW, said: 0, about: {}, quota: [], doing: [], hands: [] }, more);
const proj = (name, agents, more) => Object.assign({ path: "/" + name, name, paused: false, together: false, needs: [], agents, gone: [], kept: {}, tasks: [], sent: [], disputes: [], steps: [] }, more);
const data = (projects, now) => ({ now: now || NOW, version: "0", projects, wrong: null, uses: [], board: [] });
const id = x => document.getElementById(x), settle = () => drainMicrotasks();
const T = {};
function start(w) { globalThis.world = w; build(PAGE, body); (0, eval)(SCRIPT + "\n;Object.assign(globalThis.T0, { load, look, draw, show, hide, picked, only, toggle, keyOf, targets });"); settle(); return globalThis.T0; }
globalThis.T0 = T;
const go = hash => { location.hash = hash; turned.forEach(f => f()); settle(); };      // as a click on a tab does
const refresh = w => { if (w) globalThis.world = w; T.load(); settle(); };

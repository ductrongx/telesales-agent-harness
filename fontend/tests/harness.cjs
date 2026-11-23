/* Harness chạy fontend/assets/app.js trong Node bằng một DOM tối giản.
   Mục đích: kiểm thử luồng giao diện và hợp đồng API mà không cần trình duyệt. */
const fs = require('fs');
const path = require('path');

const ROOT = path.resolve(__dirname, '..');

function el(tag = 'div') {
  return {
    tagName: tag, dataset: {}, children: [], hidden: false,
    style: { setProperty() {}, removeProperty() {} },
    classList: {
      _s: new Set(),
      add(...c) { c.forEach(x => this._s.add(x)); },
      remove(...c) { c.forEach(x => this._s.delete(x)); },
      toggle() {}, contains(c) { return this._s.has(c); }
    },
    innerHTML: '', textContent: '', value: '', files: null, checked: false, disabled: false,
    setAttribute() {}, getAttribute() { return null; }, append() {}, appendChild() {}, removeChild() {},
    remove() {}, focus() {}, click() {}, setSelectionRange() {}, scrollIntoView() {},
    querySelector() { return null; }, querySelectorAll() { return []; },
    addEventListener() {}, removeEventListener() {}, closest() { return null; }
  };
}

/** Khởi tạo một phiên bản ứng dụng cô lập. */
function createApp(options = {}) {
  const opts = Object.assign({ search: '', pathname: '/workspace', settings: {}, loadDemo: false, protocol: 'http:', origin: 'http://localhost:5173' }, options);
  const handlers = { doc: {}, win: {}, root: {} };
  const cache = {};
  const calls = [];
  const errors = [];
  const sandbox = {};

  sandbox.location = {
    protocol: opts.protocol, origin: opts.origin, pathname: opts.pathname,
    hash: '', search: opts.search, replace(u) { sandbox.location.pathname = u; }
  };
  sandbox.history = {
    pushState(s, t, u) { sandbox.location.pathname = u; },
    replaceState(s, t, u) { sandbox.location.pathname = u; }
  };
  sandbox.localStorage = {
    store: { 'sudo.product.ui.v1': JSON.stringify(Object.assign(
      { apiBase: 'http://127.0.0.1:8000', staffId: 'sale-01', theme: 'light', density: 'standard', corners: 'medium' },
      opts.settings)) },
    getItem(k) { return this.store[k] || null; },
    setItem(k, v) { this.store[k] = v; },
    removeItem(k) { delete this.store[k]; }
  };
  sandbox.sessionStorage = { store: {}, getItem(k) { return this.store[k] || null; }, setItem(k, v) { this.store[k] = v; }, removeItem(k) { delete this.store[k]; } };

  const sseStreams = [];
  function FakeEventSource(url) {
    this.url = url; this.listeners = {};
    this.addEventListener = (type, fn) => { (this.listeners[type] = this.listeners[type] || []).push(fn); };
    this.types = () => Object.keys(this.listeners);
    this.close = () => { this.closed = true; };
    sseStreams.push(this);
  }

  sandbox.window = {
    innerWidth: opts.innerWidth || 1500, innerHeight: 900,
    addEventListener(ev, h) { (handlers.win[ev] = handlers.win[ev] || []).push(h); },
    location: sandbox.location, history: sandbox.history, EventSource: FakeEventSource, fullscreenElement: null
  };
  sandbox.document = {
    body: el('body'), documentElement: el('html'), fullscreenElement: null,
    querySelector(s) { return cache[s] || (cache[s] = el()); },
    querySelectorAll() { return []; },
    createElement(t) { return el(t); },
    addEventListener(ev, h) { (handlers.doc[ev] = handlers.doc[ev] || []).push(h); },
    removeEventListener() {}
  };
  cache['#app'] = el('div');
  cache['#app'].addEventListener = (ev, h) => { (handlers.root[ev] = handlers.root[ev] || []).push(h); };
  cache['#toast'] = el('div');

  let offline = false;
  const fetchImpl = opts.fetchImpl;
  sandbox.fetch = async (url, init = {}) => {
    const method = (init.method || 'GET').toUpperCase();
    let body = null;
    if (init.body && typeof init.body === 'string') { try { body = JSON.parse(init.body); } catch { body = init.body; } }
    calls.push({ method, url: String(url), body, form: init.form || (init.body && typeof init.body !== 'string') });
    if (offline) throw new Error('offline');
    if (!fetchImpl) throw new Error('fetchImpl chưa được cung cấp');
    return fetchImpl(String(url), init, { method, body });
  };

  const code = fs.readFileSync(path.join(ROOT, 'assets', 'app.js'), 'utf8');
  const demoCode = opts.loadDemo ? fs.readFileSync(path.join(ROOT, 'assets', 'demo.js'), 'utf8') : null;

  const globals = {
    location: sandbox.location, history: sandbox.history, window: sandbox.window, document: sandbox.document,
    localStorage: sandbox.localStorage, sessionStorage: sandbox.sessionStorage, fetch: sandbox.fetch,
    EventSource: FakeEventSource, innerWidth: sandbox.window.innerWidth,
    requestAnimationFrame: (f) => f(),
    navigator: { clipboard: { writeText: () => Promise.resolve() } },
    FormData: function () { this.parts = []; this.append = (k) => this.parts.push(k); },
    Blob: function () {},
    FileReader: function () { this.readAsText = () => { this.result = '{}'; if (this.onload) this.onload(); }; }
  };
  const saved = {};
  for (const key of Object.keys(globals)) { saved[key] = global[key]; global[key] = globals[key]; }
  const savedCreate = global.URL.createObjectURL, savedRevoke = global.URL.revokeObjectURL;
  global.URL.createObjectURL = () => 'blob:test';
  global.URL.revokeObjectURL = () => {};

  try {
    if (demoCode) eval(demoCode);
    eval(code);
  } catch (e) {
    errors.push('LOAD: ' + e.message + '\n' + String(e.stack).split('\n').slice(0, 4).join('\n'));
  }

  function restore() {
    for (const key of Object.keys(saved)) { if (saved[key] === undefined) delete global[key]; else global[key] = saved[key]; }
    global.URL.createObjectURL = savedCreate; global.URL.revokeObjectURL = savedRevoke;
  }

  function fire(scope, ev, event) {
    for (const h of (scope[ev] || [])) {
      try { h(event); } catch (e) { errors.push(ev + ': ' + e.message + ' | ' + String(e.stack).split('\n')[1]); }
    }
  }
  function node(attrs) {
    const t = {
      dataset: attrs, id: attrs.__id || '', value: attrs.__value || '', checked: !!attrs.__checked,
      files: attrs.__files || null, parentElement: { querySelector: () => null },
      classList: { add() {}, remove() {}, toggle() {} }, setAttribute() {},
      closest(sel) {
        const key = sel.replace(/[[\]]/g, '').replace('data-', '').replace(/-(\w)/g, (m, c) => c.toUpperCase());
        return (key in attrs) ? t : null;
      }
    };
    return t;
  }

  const RealFormData = saved.FormData || global.FormData;
  const api = {
    calls, errors, cache, sse: sseStreams, globals,
    useRealFormData: () => { global.FormData = RealFormData; },
    html: () => String(cache['#app'].innerHTML || ''),
    path: () => sandbox.location.pathname,
    click: (attrs) => fire(handlers.root, 'click', { target: node(attrs), preventDefault() {} }),
    nav: (p) => fire(handlers.root, 'click', { target: node({ nav: p }), preventDefault() {} }),
    input: (attrs) => fire(handlers.root, 'input', { target: node(attrs) }),
    change: (attrs) => fire(handlers.root, 'change', { target: node(attrs) }),
    key: (ev) => fire(handlers.win, 'keydown', ev),
    setField: (selector, value) => { cache[selector] = Object.assign(el('textarea'), { value, id: selector.slice(1) }); },
    setOffline: (v) => { offline = v; },
    emitSse: (type, data) => { const ev = { type, data: data === undefined ? undefined : JSON.stringify(data) };
      sseStreams.filter(s => !s.closed).forEach(s => (s.listeners[type] || []).forEach(fn => fn(ev))); },
    lastCalls: (n) => calls.slice(-n).map(c => c.method + ' ' + c.url.replace(/^https?:\/\/[^/]+/, '')),
    called: (method, pattern) => calls.some(c => c.method === method && new RegExp(pattern).test(c.url)),
    callsMatching: (pattern) => calls.filter(c => new RegExp(pattern).test(c.url)),
    restore
  };
  return api;
}

const sleep = (ms) => new Promise(r => setTimeout(r, ms));

/** Bộ gom kết quả kiểm thử. */
function suite(name) {
  const results = [];
  return {
    name,
    check(label, app, musts, forbids) {
      const html = app.html(), bad = [];
      if (html.length < 300) bad.push('HTML quá ngắn (' + html.length + ')');
      for (const m of musts || []) if (!html.includes(m)) bad.push('thiếu "' + m + '"');
      for (const f of forbids || []) if (html.includes(f)) bad.push('còn "' + f + '"');
      for (const pat of ['undefined', '[object Object]', 'NaN']) if (html.includes(pat)) bad.push('lộ "' + pat + '"');
      results.push({ label, ok: !bad.length, detail: bad.join(', ') });
    },
    assert(label, condition, detail) {
      results.push({ label, ok: !!condition, detail: condition ? '' : (detail || 'điều kiện sai') });
    },
    collectErrors(app) {
      app.errors.forEach(e => results.push({ label: 'lỗi runtime', ok: false, detail: e }));
    },
    report() {
      for (const r of results) console.log((r.ok ? '  ok  ' : '  FAIL ') + r.label + (r.ok ? '' : ' → ' + r.detail));
      const failed = results.filter(r => !r.ok);
      console.log(`  ${name}: ${results.length - failed.length}/${results.length} đạt`);
      return { total: results.length, failed: failed.length };
    }
  };
}

module.exports = { createApp, suite, sleep, ROOT };

/* Harness chạy frontend/assets/app.js trong Node bằng một DOM tối giản.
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
  Object.assign(sandbox.localStorage.store, opts.localStorage || {});
  sandbox.sessionStorage = { store: {}, getItem(k) { return this.store[k] || null; }, setItem(k, v) { this.store[k] = v; }, removeItem(k) { delete this.store[k]; } };

  const sseStreams = [];
  function FakeEventSource(url) {
    this.url = url; this.listeners = {};
    this.addEventListener = (type, fn) => { (this.listeners[type] = this.listeners[type] || []).push(fn); };
    this.types = () => Object.keys(this.listeners);
    this.close = () => { this.closed = true; this.readyState = 2; };
    this.readyState = 0;
    /* Như trình duyệt: open() = kết nối thành công; drop(true) = bỏ cuộc hẳn (CLOSED), drop(false) = đang tự nối lại. */
    this.open = () => { this.readyState = 1; this.onopen && this.onopen({}); };
    this.drop = (giveUp) => { this.readyState = giveUp ? 2 : 0; this.onerror && this.onerror({}); };
    sseStreams.push(this);
  }

  /* Âm thanh trình duyệt giả cho softphone (WebRTC ở bước sau): micro, kết nối peer, AudioContext.
     Ghi lại mọi lần dùng để kiểm thử thấy được. */
  const media = { getUserMedia: [], peers: [], contexts: [] };
  const fakeTrack = () => ({ kind: 'audio', enabled: true, stopped: false, stop() { this.stopped = true; } });
  const mediaDevices = {
    async getUserMedia(constraints) { media.getUserMedia.push(constraints); const track = fakeTrack();
      return { getTracks: () => [track], getAudioTracks: () => [track] }; }
  };
  function FakeRTCPeerConnection(config) {
    this.config = config; this.tracks = []; this.channels = []; this.localDescription = null; this.remoteDescription = null;
    this.connectionState = 'new'; this.listeners = {};
    this.addEventListener = (type, fn) => { (this.listeners[type] = this.listeners[type] || []).push(fn); };
    this.addTrack = (track) => { this.tracks.push(track); };
    this.addTransceiver = (kind, init) => { this.tracks.push({ kind, init }); return {}; };
    this.createDataChannel = (label) => { const ch = { label, sent: [], send(x) { this.sent.push(x); }, close() {} }; this.channels.push(ch); return ch; };
    this.createOffer = async () => ({ type: 'offer', sdp: 'v=0 fake-offer' });
    this.setLocalDescription = async (d) => { this.localDescription = d; };
    this.setRemoteDescription = async (d) => { this.remoteDescription = d; this.connectionState = 'connected'; };
    this.close = () => { this.connectionState = 'closed'; };
    media.peers.push(this);
  }
  function FakeAudioContext() {
    this.state = 'running'; this.sampleRate = 48000; this.sources = [];
    this.createMediaStreamDestination = () => ({ stream: { getTracks: () => [fakeTrack()], getAudioTracks: () => [fakeTrack()] } });
    this.resume = async () => { this.state = 'running'; };
    this.decodeAudioData = async (bytes) => ({ duration: 2, byteLength: bytes.byteLength });
    this.createBufferSource = () => { const node = { buffer: null, started: false, stopped: false, connected: [],
      connect(to) { this.connected.push(to); }, disconnect() { this.connected = []; }, start() { this.started = true; },
      stop() { this.stopped = true; } }; this.sources.push(node); return node; };
    this.createMediaStreamSource = (stream) => { const node = { stream, connected: [], connect(to) { this.connected.push(to); },
      disconnect() { this.connected = []; } }; this.sources.push(node); return node; };
    this.createMediaElementSource = () => ({ connect() {} });
    this.createAnalyser = () => ({ fftSize: 256, frequencyBinCount: 128, getByteTimeDomainData() {}, connect() {} });
    this.close = async () => { this.state = 'closed'; };
    media.contexts.push(this);
  }

  sandbox.window = {
    innerWidth: opts.innerWidth || 1500, innerHeight: 900,
    RTCPeerConnection: FakeRTCPeerConnection, AudioContext: FakeAudioContext,
    confirm: () => opts.confirmResult !== false,
    addEventListener(ev, h) { (handlers.win[ev] = handlers.win[ev] || []).push(h); },
    location: sandbox.location, history: sandbox.history, EventSource: FakeEventSource, fullscreenElement: null
  };
  sandbox.document = {
    body: el('body'), documentElement: el('html'), fullscreenElement: null,
    querySelector(s) { return cache[s] || (cache[s] = el()); },
    querySelectorAll() { return []; },
    createElement(t) { const node = el(t); if (t === 'input' && opts.fileSelection) node.click = () => { node.files = [opts.fileSelection]; node.onchange?.(); }; return node; },
    addEventListener(ev, h) { (handlers.doc[ev] = handlers.doc[ev] || []).push(h); },
    removeEventListener() {}
  };
  /* Ứng dụng cập nhật riêng từng panel (#conversation-body, #context-body) mà không dựng lại
     #app, giống trình duyệt. DOM giả phải phản ánh điều đó: gán lại #app thì xoá nội dung panel
     cũ, còn html() ghép nội dung panel hiện tại vào đúng vị trí trong markup của #app. */
  const PANES = ['#conversation-card', '#context-card', '#conversation-list',
    '#vc-status', '#vc-transcript', '#vc-side', '#vc-brief', '#vc-latency', '#vc-staff'];
  const REBUILT = ['#conversation-list', '#conversation-body', '#context-body', '#queue-body', '.chat-messages', '#ws-search'];
  cache['#app'] = el('div');
  let appHtml = '';
  Object.defineProperty(cache['#app'], 'innerHTML', {
    get() { return appHtml; },
    set(v) {
      appHtml = String(v);
      /* Trình duyệt dựng lại toàn bộ cây con: nội dung panel, vị trí cuộn và giá trị ô nhập
         đều mất. Mô phỏng đúng như vậy để kiểm thử bắt được lỗi mất vị trí cuộn. */
      PANES.forEach(sel => { if (cache[sel]) cache[sel].innerHTML = ''; });
      REBUILT.forEach(sel => { const node = cache[sel]; if (!node) return; node.scrollTop = 0; node.value = ''; });
    }
  });
  cache['#app'].addEventListener = (ev, h) => { (handlers.root[ev] = handlers.root[ev] || []).push(h); };

  /* Thay phần bên trong thẻ mang id đã cho, đếm thẻ div lồng nhau để tìm đúng thẻ đóng. */
  function replaceRegion(markup, id, inner) {
    const at = markup.indexOf('id="' + id + '"');
    if (at < 0) return markup;
    const open = markup.indexOf('>', at);
    if (open < 0) return markup;
    let depth = 1, i = open + 1;
    while (i < markup.length && depth > 0) {
      const nextOpen = markup.indexOf('<div', i), nextClose = markup.indexOf('</div>', i);
      if (nextClose < 0) return markup;
      if (nextOpen >= 0 && nextOpen < nextClose) { depth++; i = nextOpen + 4; }
      else { depth--; i = nextClose + 6; }
    }
    return markup.slice(0, open + 1) + inner + markup.slice(i - 6);
  }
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

  const xhrs = [];
  const xhrSteps = opts.xhrSteps || [0.5, 1];
  const code = fs.readFileSync(path.join(ROOT, 'assets', 'app.js'), 'utf8');
  const demoCode = opts.loadDemo ? fs.readFileSync(path.join(ROOT, 'assets', 'demo.js'), 'utf8') : null;

  const globals = {
    location: sandbox.location, history: sandbox.history, window: sandbox.window, document: sandbox.document,
    localStorage: sandbox.localStorage, sessionStorage: sandbox.sessionStorage, fetch: sandbox.fetch,
    EventSource: FakeEventSource, innerWidth: sandbox.window.innerWidth,
    requestAnimationFrame: (f) => f(),
    navigator: { clipboard: { writeText: () => Promise.resolve() }, mediaDevices },
    RTCPeerConnection: FakeRTCPeerConnection, AudioContext: FakeAudioContext,
    FormData: function () { this.parts = []; this.append = (k) => this.parts.push(k); },
    /* XMLHttpRequest tối giản: app.js dùng nó để đo tiến độ upload thật. Bản giả phát vài sự kiện
       progress rồi gửi request qua chính fetch của harness, nên vẫn chạy được với backend thật. */
    XMLHttpRequest: function () {
      const self = this;
      this.status = 0; this.responseText = ''; this.timeout = 0;
      this.upload = { addEventListener: (type, fn) => { if (type === 'progress') self._progress = fn; if (type === 'load') self._uploadLoad = fn; } };
      this._on = {};
      this.addEventListener = (type, fn) => { self._on[type] = fn; };
      this.open = (method, url) => { self._method = method; self._url = url; };
      this.send = function (body) {
        xhrs.push(self);
        (async () => {
          for (const frac of xhrSteps) {
            if (self._progress) self._progress({ lengthComputable: true, loaded: Math.round(1000 * frac), total: 1000 });
            await new Promise(r => setTimeout(r, opts.xhrStepDelay || 15));
          }
          if (self._uploadLoad) self._uploadLoad({});
          try {
            const res = await sandbox.fetch(String(self._url), { method: self._method, body });
            const data = await res.json();
            self.status = res.status; self.responseText = JSON.stringify(data);
          } catch {
            return self._on.error && self._on.error({});
          }
          if (self._on.load) self._on.load({});
        })();
      };
    },
    Blob: function () {},
    FileReader: function () { this.readAsText = () => { this.result = '{}'; if (this.onload) this.onload(); }; }
  };
  const saved = {};
  /* Node mới có global.navigator chỉ-đọc: gán thẳng bị bỏ qua, nên đặt bằng defineProperty. */
  const setGlobal = (key, value) => Object.defineProperty(global, key, { value, configurable: true, writable: true, enumerable: true });
  for (const key of Object.keys(globals)) { saved[key] = global[key]; setGlobal(key, globals[key]); }
  const savedCreate = global.URL.createObjectURL, savedRevoke = global.URL.revokeObjectURL;
  global.URL.createObjectURL = () => 'blob:test';
  global.URL.revokeObjectURL = () => {};

  try {
    if (demoCode) eval(demoCode);
    const end = code.lastIndexOf('})();');
    eval(code.slice(0, end) + '\n sandbox.disposeFeeds = () => { cbStopEvents(); queueStopEvents(); clearTimeout(cbPollTimer); vcStopListPolling(); };\n' + code.slice(end));
  } catch (e) {
    errors.push('LOAD: ' + e.message + '\n' + String(e.stack).split('\n').slice(0, 4).join('\n'));
  }

  function restore() {
    sandbox.disposeFeeds?.();
    for (const key of Object.keys(saved)) { if (saved[key] === undefined) delete global[key]; else setGlobal(key, saved[key]); }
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
    calls, errors, cache, sse: sseStreams, globals, xhrs, media,
    /* Nội dung một vùng cập nhật riêng (#vc-*), như trình duyệt đang hiển thị. */
    region: (id) => String((cache['#' + id] && cache['#' + id].innerHTML) || ''),
    useRealFormData: () => { global.FormData = RealFormData; },
    html: () => {
      let out = String(cache['#app'].innerHTML || '');
      for (const sel of PANES) {
        const pane = cache[sel];
        if (pane && pane.innerHTML) out = replaceRegion(out, sel.slice(1), pane.innerHTML);
      }
      return out;
    },
    path: () => sandbox.location.pathname,
    click: (attrs) => fire(handlers.root, 'click', { target: node(attrs), preventDefault() {} }),
    nav: (p) => fire(handlers.root, 'click', { target: node({ nav: p }), preventDefault() {} }),
    input: (attrs) => fire(handlers.root, 'input', { target: node(attrs) }),
    change: (attrs) => fire(handlers.root, 'change', { target: node(attrs) }),
    key: (ev) => fire(handlers.win, 'keydown', ev),
    /* Bàn phím trong vùng #app (ô soạn tin): trả về true nếu app chặn hành vi mặc định,
       tức là đã coi phím đó là "gửi" chứ không phải "xuống dòng". */
    keyIn: (attrs, ev) => {
      let prevented = false;
      fire(handlers.root, 'keydown',
        Object.assign({ target: node(attrs), preventDefault() { prevented = true; } }, ev));
      return prevented;
    },
    setField: (selector, value) => { cache[selector] = Object.assign(el('textarea'), { value, id: selector.slice(1) }); },
    setOffline: (v) => { offline = v; },
    emitSse: (type, data, id) => { const ev = { type, data: data === undefined ? undefined : JSON.stringify(data),
        lastEventId: id === undefined ? '' : String(id) };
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

/* C.6 Copilot trong Workspace: công tắc chế độ, thẻ gợi ý, thẻ đề xuất thao tác, cảnh báo.
   Workspace cung cấp API và phiên đang mở khi khởi tạo module. */
(function () {
  'use strict';
  var esc = function (s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  };
  var TONES = [['shorter', 'Ngắn hơn'], ['softer', 'Mềm hơn'], ['warmer', 'Thân thiện'], ['formal', 'Trang trọng']];
  var st = { id: null, mode: 'auto', pending: null, text: '', findings: [], blocked: false,
             undo: null, note: '', busy: false, error: '', relay: '' };

  function renderFindings(findings) {
    if (!findings || !findings.length) return '';
    return '<ul class="c6-findings">' + findings.map(function (f) {
      return '<li class="c6-' + esc(f.severity) + '"><b>' + esc(f.label) + '</b>' +
        (f.detail ? '<span> — ' + esc(f.detail) + '</span>' : '') + '</li>';
    }).join('') + '</ul>';
  }

  function renderAction(a) {
    var params = Object.keys(a.args || {}).map(function (k) {
      var v = a.args[k], editable = (a.editable || []).indexOf(k) >= 0;
      var shown = typeof v === 'object' ? JSON.stringify(v) : v;
      return '<label class="c6-param"><span>' + esc(k) + '</span>' + (editable
        ? '<input data-c6-edit="' + esc(a.id) + '" data-c6-key="' + esc(k) + '" data-c6-num="' +
          (typeof v === 'number' ? 1 : 0) + '" value="' + esc(shown) + '">'
        : '<code>' + esc(shown) + '</code>') + '</label>';
    }).join('');
    return '<div class="c6-action"><div><b>' + esc(a.label) + '</b> <small>(' + esc(a.name) + ')</small></div>' + params + '</div>';
  }

  /* Thuần: trạng thái → HTML (kiểm thử được không cần DOM). */
  function render(s) {
    var head = '<div class="ops-subhead">COPILOT (C.6) · ' + (s.mode === 'copilot' ? 'Nhân viên trả lời' : 'Agent tự trả lời') + '</div>' +
      '<button type="button" class="btn btn-sm" data-c6="toggle"' + (s.busy ? ' disabled' : '') + '>' +
      (s.mode === 'copilot' ? 'Chuyển về tự động' : 'Bật copilot') + '</button>';
    var body = '';
    if (s.mode === 'copilot') {
      var p = s.pending;
      if (!p) {
        body = '<p class="c6-muted">Chưa có lượt khách chờ. Tin khách gửi sẽ được agent soạn gợi ý ở đây, hoặc ghi lời khách:</p>' +
          '<textarea data-c6-input="relay" rows="2" placeholder="Khách nói…">' + esc(s.relay) + '</textarea>' +
          '<button type="button" class="btn btn-sm" data-c6="suggest">Soạn gợi ý</button>';
      } else if (p.kind === 'action') {
        body = '<div class="c6-card"><b>Agent đề xuất thao tác — cần duyệt</b>' + p.actions.map(renderAction).join('') +
          '<input data-c6-input="reason" placeholder="Lý do không duyệt (tuỳ chọn)">' +
          '<div class="c6-row"><button type="button" class="btn btn-sm" data-c6="approve">Duyệt</button>' +
          '<button type="button" class="btn btn-sm" data-c6="reject">Không duyệt</button></div></div>';
      } else {
        var ev = p.evidence || {};
        body = '<div class="c6-card"><b>Gợi ý trả lời</b>' +
          '<textarea data-c6-input="text" rows="4">' + esc(s.text) + '</textarea>' +
          renderFindings(s.findings) + (s.note ? '<p class="c6-muted">' + esc(s.note) + '</p>' : '') +
          '<div class="c6-row">' +
          (s.blocked ? '<button type="button" class="btn btn-sm" data-c6="send-anyway">Vẫn gửi</button>'
                     : '<button type="button" class="btn btn-sm" data-c6="send">Gửi</button>') +
          '<button type="button" class="btn btn-sm" data-c6="check">Kiểm tra</button>' +
          (s.findings.length ? '<button type="button" class="btn btn-sm" data-c6="revise">Sửa giúp</button>' : '') +
          (s.undo != null ? '<button type="button" class="btn btn-sm" data-c6="undo">Hoàn tác</button>' : '') +
          '<button type="button" class="btn btn-sm" data-c6="reset">Về gợi ý gốc</button></div>' +
          '<div class="c6-row">' + TONES.map(function (t) {
            return '<button type="button" class="btn btn-sm" data-c6="tone" data-c6-tone="' + t[0] + '">' + t[1] + '</button>';
          }).join('') + '<button type="button" class="btn btn-sm" data-c6="rewrite">Soạn lại</button></div>' +
          ((ev.tools && ev.tools.length) || (ev.policy && ev.policy.length)
            ? '<details><summary>Căn cứ (' + ((ev.tools || []).length + (ev.policy || []).length) + ')</summary>' +
              (ev.tools || []).map(function (t) { return '<div><code>' + esc(t.name) + '</code> ' + esc(JSON.stringify(t.result).slice(0, 300)) + '</div>'; }).join('') +
              (ev.policy || []).map(function (d) { return '<div><b>' + esc(d.title) + '</b> ' + esc(d.content) + '</div>'; }).join('') +
              '</details>' : '') + '</div>';
      }
    }
    return head + (s.error ? '<p class="c6-error">' + esc(s.error) + '</p>' : '') + body;
  }

  var workspace;

  function call(path, method, body) {
    return workspace.request('/conversations/' + encodeURIComponent(st.id) + path, { method: method || 'GET', body: body });
  }
  function adopt(pending) {
    var same = st.pending && pending && st.pending.turn_id === pending.turn_id && st.pending.kind === pending.kind;
    st.pending = pending || null;
    if (!same) { st.text = pending && pending.text || ''; st.findings = pending && pending.findings || []; st.blocked = false; st.undo = null; st.note = ''; }
  }
  async function load() {
    if (!st.id) return;
    var id = st.id;
    if (st.pending && st.pending.kind === 'reply' && document.getElementById('c6-copilot')) st.text = input('text');
    if (document.getElementById('c6-copilot')) st.relay = input('relay') || st.relay;
    var r = await call('/copilot');
    if (st.id !== id) return;
    if (r.ok) { st.mode = r.data.mode; adopt(r.data.pending); st.error = ''; } else { st.error = r.message || ''; }
    paint();
  }
  function input(name) { var el = document.querySelector('#c6-copilot [data-c6-input="' + name + '"]'); return el ? el.value : ''; }
  function edits() {
    var out = {};
    document.querySelectorAll('#c6-copilot [data-c6-edit]').forEach(function (el) {
      var a = (st.pending.actions || []).filter(function (x) { return x.id === el.dataset.c6Edit; })[0];
      var original = a && a.args[el.dataset.c6Key];
      var value = el.dataset.c6Num === '1' ? Number(el.value) : el.value;
      if (String(value) !== String(original)) { (out[el.dataset.c6Edit] = out[el.dataset.c6Edit] || {})[el.dataset.c6Key] = value; }
    });
    return Object.keys(out).length ? out : undefined;
  }
  async function act(kind, el) {
    if (st.busy) return;
    if (st.pending && st.pending.kind === 'reply') st.text = input('text');
    var relay = input('relay');
    var reason = input('reason');
    var actionEdits = kind === 'approve' ? edits() : null;
    st.busy = true; st.error = ''; paint();
    var r;
    try {
      if (kind === 'toggle') {
        r = await call('/mode', 'POST', { mode: st.mode === 'copilot' ? 'auto' : 'copilot' });
        if (r.ok) { st.mode = r.data.mode; adopt(r.data.pending); }
      } else if (kind === 'suggest') {
        st.relay = relay;
        r = await call('/copilot/suggest', 'POST', { text: st.relay });
        if (r.ok) { st.relay = ''; adopt(r.data); }
      } else if (kind === 'approve' || kind === 'reject') {
        r = await call('/copilot/decide', 'POST', kind === 'approve' ? { approve: true, edits: actionEdits }
          : { approve: false, reason: reason || null });
        if (r.ok) adopt(r.data);
      } else if (kind === 'check') {
        r = await call('/copilot/check', 'POST', { text: st.text });
        if (r.ok) { st.findings = r.data.findings; st.blocked = false; }
      } else if (kind === 'revise' || kind === 'tone') {
        r = await call('/copilot/revise', 'POST', kind === 'tone' ? { text: st.text, hint: el.dataset.c6Tone } : { text: st.text });
        if (r.ok) { if (r.data.changed) { st.undo = st.text; st.text = r.data.text; } st.findings = r.data.findings; st.note = r.data.message || ''; }
      } else if (kind === 'undo') {
        st.text = st.undo; st.undo = null;
      } else if (kind === 'reset') {
        st.text = st.pending.suggested || ''; st.undo = null;
      } else if (kind === 'rewrite') {
        r = await call('/copilot/rewrite', 'POST', { hint: 'ngắn gọn, tự nhiên hơn' });
        if (r.ok) { st.pending = r.data; st.text = r.data.text; st.findings = r.data.findings || []; }
      } else if (kind === 'send' || kind === 'send-anyway') {
        r = await call('/copilot/send', 'POST', { text: st.text, acknowledged: kind === 'send-anyway',
          staff_id: workspace.staffId() || undefined });
        if (r.ok) { st.pending = null; st.text = ''; st.findings = []; st.blocked = false; }
        else if (r.status === 422) { st.findings = (r.data && r.data.findings) || st.findings; st.blocked = true; r = { ok: true }; }
      }
      if (r && !r.ok) st.error = r.message || 'Không thực hiện được.';
    } finally { st.busy = false; paint(); }
  }

  function host() {
    return document.getElementById('context-body');
  }
  function paint() {
    var box = document.getElementById('c6-copilot');
    if (box) box.innerHTML = render(st);
  }
  function attach() {
    var id = workspace.conversationId();
    if (!id) { st.id = null; return; }
    var parent = host();
    if (!parent) return;
    if (st.id !== id) { st.id = id; st.mode = 'auto'; adopt(null); load(); }
    if (!document.getElementById('c6-copilot')) {
      var box = document.createElement('div');
      box.id = 'c6-copilot'; box.className = 'ops-context-block';
      parent.insertBefore(box, parent.firstChild);
      paint();
    }
  }

  function init(options) {
    workspace = options;
    options.root.addEventListener('click', function (e) {
      var b = e.target && e.target.closest && e.target.closest('#c6-copilot [data-c6]');
      if (b) { e.preventDefault(); act(b.dataset.c6, b); }
    });
    if (typeof MutationObserver !== 'undefined') new MutationObserver(attach).observe(options.root, { childList: true, subtree: true });
    attach();
    setInterval(function () { if (st.id && document.getElementById('c6-copilot') && !st.busy) load(); }, 4000);
  }

  window.SudoCopilot = { init: init, render: render, state: st };
})();

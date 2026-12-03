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

  const state = { mode: 'auto', pending: null, error: '', busy: false };
  let workspace, scope, generation = 0;

  function render(s) {
    const p = s.pending;
    const button = (action, label, attrs = '') =>
      '<button type="button" class="btn btn-sm" data-c6="' + action + '" ' + attrs +
      (s.busy ? ' disabled' : '') + '>' + label + '</button>';
    let card = '';
    if (s.mode === 'copilot') {
      if (p?.kind === 'action') {
        card = '<div class="c6-card"><b>Thao tác cần duyệt</b>' + p.actions.map(renderAction).join('') +
          '<input data-c6-input="reason" aria-label="Lý do không duyệt" placeholder="Lý do không duyệt (tuỳ chọn)">' +
          '<div class="c6-row">' + button('approve', 'Duyệt') + button('reject', 'Không duyệt') + '</div></div>';
      } else if (p?.kind === 'reply' || (!p && s.opening)) {
        const ev = p?.evidence || {};
        const tools = ev.tools || [];
        const policy = ev.policy || [];
        card = '<div class="c6-card"><b>' + (p ? 'Gợi ý trả lời' : 'Gợi ý mở đầu') + '</b><p>' +
          esc(p?.text || s.opening) + '</p><div class="c6-row">' + button('apply', 'Dùng gợi ý') +
          (p ? TONES.map(t => button('tone', t[1], 'data-c6-tone="' + t[0] + '"')).join('') +
            button('discard', 'Bỏ gợi ý') : '') +
          '</div>' + (tools.length || policy.length ? '<details><summary>Căn cứ (' +
            (tools.length + policy.length) + ')</summary>' +
            tools.map(t => '<div><b>' + esc(t.name) + '</b> ' + esc(JSON.stringify(t.result).slice(0, 500)) + '</div>').join('') +
            policy.map(d => '<div><b>' + esc(d.title) + '</b> ' + esc(d.content) + '</div>').join('') +
            '</details>' : '') + '</div>';
      } else if (p?.status === 'interrupted') {
        card = '<p role="status">Lượt duyệt bị gián đoạn. Kiểm tra đơn hoặc lịch đã ghi trước khi thao tác lại.</p>';
      } else if (p?.status === 'failed') {
        card = '<p role="status">Chưa tạo được gợi ý cho tin này.</p>';
      }
    }
    return button('toggle', s.mode === 'copilot' ? 'Tắt Copilot' : 'Bật Copilot') +
      (s.error ? '<p role="status">' + esc(s.error) + '</p>' : '') + card;
  }

  function current() {
    return [workspace.conversationId(), workspace.staffId()].join('|');
  }
  function path(id, suffix) {
    return '/conversations/' + encodeURIComponent(id) + suffix;
  }
  function paint() {
    const host = document.getElementById('c6-copilot');
    if (!host) return;
    const signature = JSON.stringify([state, workspace.opening()]);
    if (host.dataset.signature !== signature) {
      host.dataset.signature = signature;
      host.innerHTML = render({ ...state, opening: workspace.opening() });
    }
  }
  async function load() {
    const id = workspace.conversationId(), staff = workspace.staffId();
    if (!id || !staff || state.busy) return;
    const requestScope = current(), version = ++generation;
    const response = await workspace.request(path(id, '/copilot?staff_id=' + encodeURIComponent(staff)));
    if (requestScope !== current() || version !== generation) return;
    if (response.ok) {
      state.mode = response.data.mode;
      state.pending = response.data.pending;
      state.error = '';
    } else if (response.status === 403 || response.status === 409 || response.status === 404) {
      state.pending = null;
      state.mode = 'auto';
    }
    paint();
  }

  function readEdits() {
    const edits = {};
    document.querySelectorAll('#c6-copilot [data-c6-edit]').forEach(el => {
      const { c6Edit: id, c6Key: key, c6Num } = el.dataset;
      const action = state.pending.actions.find(item => item.id === id);
      if (String(action.args[key]) !== el.value) {
        (edits[id] ||= {})[key] = c6Num === '1' && el.value.trim() ? Number(el.value) : el.value;
      }
    });
    return edits;
  }

  async function act(button) {
    const id = workspace.conversationId(), staff = workspace.staffId();
    if (!id || !staff || state.busy) return;
    const action = button.dataset.c6, p = state.pending;
    if (action === 'apply') {
      workspace.apply(p?.text || workspace.opening(), p?.turn_id || null, p?.revision ?? null);
      return;
    }
    const turn = { staff_id: staff, turn_id: p?.turn_id, revision: p?.revision };
    let suffix, body;
    if (action === 'toggle') {
      suffix = '/mode';
      body = { staff_id: staff, mode: state.mode === 'copilot' ? 'auto' : 'copilot' };
    } else if (action === 'tone') {
      suffix = '/copilot/rewrite';
      body = { ...turn, hint: button.dataset.c6Tone };
    } else if (action === 'discard') {
      suffix = '/copilot/discard';
      body = turn;
    } else {
      suffix = '/copilot/decide';
      const approve = action === 'approve';
      body = { ...turn, approve, edits: approve ? readEdits() : undefined,
        reason: document.querySelector('#c6-copilot [data-c6-input="reason"]')?.value || null };
    }
    const requestScope = current(), version = ++generation;
    state.busy = true;
    paint();
    try {
      const response = await workspace.request(path(id, suffix), { method: 'POST', body });
      if (requestScope !== current() || version !== generation) return;
      if (!response.ok) {
        state.error = response.message || 'Không thực hiện được.';
        if (response.status === 409 || response.status === 403) state.pending = null;
      } else if (action === 'toggle') {
        state.mode = response.data.mode;
        state.pending = response.data.pending;
        await workspace.reload(id);
      } else {
        state.pending = response.data?.turn_id ? response.data : null;
      }
    } finally {
      if (version === generation) {
        state.busy = false;
        paint();
      }
    }
  }

  function attach() {
    const next = current();
    if (scope !== next) {
      scope = next;
      generation++;
      Object.assign(state, { mode: 'auto', pending: null, busy: false, error: '' });
      if (document.getElementById('c6-copilot')) load();
    }
    paint();
  }

  function init(options) {
    workspace = options;
    options.root.addEventListener('click', event => {
      const button = event.target.closest?.('#c6-copilot [data-c6]');
      if (button) { event.preventDefault(); act(button); }
    });
    if (typeof MutationObserver !== 'undefined') {
      new MutationObserver(attach).observe(options.root, { childList: true, subtree: true });
    }
    attach();
    setInterval(() => { if (document.getElementById('c6-copilot')) load(); }, 2500);
  }

  window.SudoCopilot = { init, render };
})();

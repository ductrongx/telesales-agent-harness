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
  /* Giao diện theo bản thiết kế Soft Pastel (SUDO_CODE_2026_Copilot.html). Chỉ markup:
     mọi data-c6*, endpoint và trạng thái giữ nguyên như trước. */
  var ICONS = {
    sparkle: '<path d="M12 3l1.9 5.1L19 10l-5.1 1.9L12 17l-1.9-5.1L5 10l5.1-1.9z"/><path d="M19 15l.8 2.2L22 18l-2.2.8L19 21l-.8-2.2L16 18l2.2-.8z"/>',
    insert: '<path d="M12 3v12M7 10l5 5 5-5"/><path d="M4 21h16"/>',
    x: '<path d="M18 6 6 18M6 6l12 12"/>',
    book: '<path d="M4 19.5A2.5 2.5 0 0 1 6.5 17H20V2H6.5A2.5 2.5 0 0 0 4 4.5v15z"/><path d="M4 19.5A2.5 2.5 0 0 0 6.5 22H20v-5"/>',
    chev: '<path d="m6 9 6 6 6-6"/>',
    shorter: '<path d="M4 7h16M4 12h10M4 17h6"/>',
    softer: '<path d="M20.8 4.6a5.5 5.5 0 0 0-7.8 0L12 5.7l-1-1.1a5.5 5.5 0 0 0-7.8 7.8l1 1.1L12 21l7.8-7.5 1-1.1a5.5 5.5 0 0 0 0-7.8z"/>',
    warmer: '<circle cx="12" cy="12" r="10"/><path d="M8 14s1.5 2 4 2 4-2 4-2M9 9h.01M15 9h.01"/>',
    formal: '<path d="M12 2 9 5l2 3-3 11 4 3 4-3-3-11 2-3z"/>',
    alert: '<path d="M10.3 3.9 1.8 18a2 2 0 0 0 1.7 3h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0z"/><path d="M12 9v4M12 17h.01"/>',
    check: '<path d="M20 6 9 17l-5-5"/>',
    message: '<path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/>',
    tool: '<path d="M14.7 6.3a1 1 0 0 0 0 1.4l1.6 1.6a1 1 0 0 0 1.4 0l3.77-3.77a6 6 0 0 1-7.94 7.94l-6.91 6.91a2.12 2.12 0 0 1-3-3l6.91-6.91a6 6 0 0 1 7.94-7.94l-3.76 3.76z"/>'
  };
  var ic = function (name, cls) {
    return '<svg' + (cls ? ' class="' + cls + '"' : '') + ' viewBox="0 0 24 24" width="16" height="16" fill="none" ' +
      'stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' +
      (ICONS[name] || '') + '</svg>';
  };
  function renderAction(a) {
    var params = Object.keys(a.args || {}).map(function (k) {
      var v = a.args[k], editable = (a.editable || []).indexOf(k) >= 0;
      var shown = typeof v === 'object' ? JSON.stringify(v) : v;
      return '<label class="c6-param"><span>' + esc(k) + '</span>' + (editable
        ? '<input data-c6-edit="' + esc(a.id) + '" data-c6-key="' + esc(k) + '" data-c6-num="' +
          (typeof v === 'number' ? 1 : 0) + '" value="' + esc(shown) + '">'
        : '<code>' + esc(shown) + '</code>') + '</label>';
    }).join('');
    return '<div class="c6-action"><div class="c6-action-title"><b>' + esc(a.label) + '</b> <small class="code-chip">' +
      esc(a.name) + '</small></div>' + params + '</div>';
  }

  const state = { mode: 'auto', pending: null, error: '', busy: false };
  let workspace, scope, generation = 0;

  function render(s) {
    const p = s.pending;
    const on = s.mode === 'copilot';
    const button = (action, label, attrs = '', cls = 'btn btn-sm') =>
      '<button type="button" class="' + cls + '" data-c6="' + action + '" ' + attrs +
      (s.busy ? ' disabled' : '') + '>' + label + '</button>';
    let card = '', status = on ? ['', 'Sẵn sàng'] : ['off', 'Đã tắt'];
    if (on) {
      if (p?.kind === 'action') {
        status = ['warn', 'Cần duyệt'];
        card = '<div class="c6-card"><div class="cp-section"><div class="cp-label">Thao tác cần duyệt</div>' +
          p.actions.map(renderAction).join('') +
          '<input class="c6-reason" data-c6-input="reason" aria-label="Lý do không duyệt" placeholder="Lý do không duyệt (tuỳ chọn)"></div>' +
          '<div class="c6-row cp-actions"><span class="spacer"></span>' +
          button('reject', ic('x') + 'Không duyệt', '', 'btn btn-quiet btn-sm') +
          button('approve', ic('check') + 'Duyệt', '', 'btn-copilot') + '</div></div>';
      } else if (p?.kind === 'reply' || (!p && s.opening)) {
        status = ['ok', 'Có gợi ý'];
        const ev = p?.evidence || {};
        const tools = ev.tools || [];
        const policy = ev.policy || [];
        const count = tools.length + policy.length;
        const sources = tools.map((t, i) => '<article class="src"><div class="src-top"><span class="src-n">' + (i + 1) +
            '</span><h4>' + esc(t.name) + '</h4><span class="chip">' + ic('tool') + 'Công cụ</span></div>' +
            '<pre class="src-raw">' + esc(JSON.stringify(t.result).slice(0, 500)) + '</pre></article>').join('') +
          policy.map((d, i) => '<article class="src"><div class="src-top"><span class="src-n">' + (tools.length + i + 1) +
            '</span><h4>' + esc(d.title) + '</h4><span class="chip">' + ic('book') + 'Chính sách</span></div>' +
            '<p class="src-snip">' + esc(d.content) + '</p></article>').join('');
        card = '<div class="c6-card"><div class="cp-section"><div class="cp-label">' +
          (p ? 'Gợi ý trả lời' : 'Gợi ý mở đầu') + '</div><p class="cp-text">' + esc(p?.text || s.opening) + '</p></div>' +
          (p ? '<div class="tone" role="group" aria-label="Giọng văn"><span class="grp">Giọng văn</span>' +
            TONES.map(t => button('tone', ic(t[0]) + t[1], 'data-c6-tone="' + t[0] + '"', 'tone-btn')).join('') +
            '</div>' : '') +
          '<div class="c6-row cp-actions"><span class="spacer"></span>' +
          (p ? button('discard', ic('x') + 'Bỏ gợi ý', '', 'btn btn-quiet btn-sm') : '') +
          button('apply', ic('insert') + 'Dùng gợi ý', 'title="Chèn vào ô soạn tin. Chưa gửi cho khách."', 'btn-copilot') +
          '</div>' + (count ? '<details class="sources"><summary class="disclosure">' + ic('book') +
            'Căn cứ (' + count + ')' + ic('chev', 'chev') + '</summary>' + sources + '</details>' : '') + '</div>';
      } else if (p?.status === 'interrupted') {
        status = ['warn', 'Gián đoạn'];
        card = '<div class="cp-section"><div class="notice warn" role="status">' + ic('alert') +
          '<div>Lượt duyệt bị gián đoạn. Kiểm tra đơn hoặc lịch đã ghi trước khi thao tác lại.</div></div></div>';
      } else if (p?.status === 'failed') {
        status = ['err', 'Lỗi'];
        card = '<div class="cp-section"><div class="notice err" role="status">' + ic('alert') +
          '<div>Chưa tạo được gợi ý cho tin này.</div></div></div>';
      } else {
        status = ['', 'Chờ tin mới'];
        card = '<div class="cp-empty"><span class="ico">' + ic('message') + '</span><div><b>Chưa có gợi ý</b>' +
          '<p>Copilot sẽ gợi ý khi khách gửi tin nhắn mới.</p></div></div>';
      }
    }
    if (s.busy) status = ['busy', 'Đang xử lý…'];
    if (s.error) status = ['err', 'Lỗi'];
    return '<section class="copilot' + (on ? '' : ' is-off') + '" aria-label="Copilot">' +
      '<div class="cp-head"><span class="cp-mark">' + ic('sparkle') + '</span><div class="cp-title"><strong>Copilot' +
      '<span class="status ' + status[0] + '"><span class="d"></span>' + status[1] + '</span></strong>' +
      '<small>Gợi ý câu trả lời kèm căn cứ. Bạn luôn duyệt trước khi gửi.</small></div>' +
      button('toggle', '<span>' + (on ? 'Đang bật' : 'Đang tắt') + '</span><span class="track" aria-hidden="true"></span>',
        'role="switch" aria-checked="' + on + '" aria-label="' + (on ? 'Tắt Copilot' : 'Bật Copilot') + '"', 'switch') +
      '</div>' +
      (s.error ? '<div class="cp-section"><div class="notice err" role="status">' + ic('alert') + '<div>' +
        esc(s.error) + '</div></div></div>' : '') +
      (card ? '<div class="cp-body">' + card + '</div>' : '') + '</section>';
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
      const update = () => { host.innerHTML = render({ ...state, opening: workspace.opening() }); };
      if (workspace.updatePanel) workspace.updatePanel(update);
      else update();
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

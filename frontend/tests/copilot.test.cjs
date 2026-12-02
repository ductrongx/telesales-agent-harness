/* C.6 Copilot: hàm render thuần của assets/copilot.js (không cần DOM, không chạm mạng). */
const fs = require('fs');
const path = require('path');
const vm = require('vm');

module.exports = async function () {
  let total = 0, failed = 0;
  const ok = (name, cond) => { total++; if (cond) console.log('  ok  ' + name); else { failed++; console.log('  FAIL ' + name); } };
  const sandbox = { window: {} };
  vm.runInNewContext(fs.readFileSync(path.join(__dirname, '../assets/copilot.js'), 'utf8'), sandbox);
  const { render } = sandbox.window.SudoCopilot;
  const base = { mode: 'auto', pending: null, text: '', findings: [], blocked: false, undo: null, note: '', busy: false, error: '', relay: '' };

  ok('chế độ tự động có nút bật copilot', /Bật copilot/.test(render(base)));
  const idle = render({ ...base, mode: 'copilot' });
  ok('copilot chưa có lượt: ô ghi lời khách', /data-c6="suggest"/.test(idle) && /Chuyển về tự động/.test(idle));
  const reply = render({ ...base, mode: 'copilot', text: 'Dạ <b>x</b>',
    pending: { kind: 'reply', suggested: 'Dạ', evidence: { tools: [{ name: 'pricing_get_quote', result: { price: 1 } }], policy: [] } },
    findings: [{ code: 'unsupported_figure', label: 'Con số chưa có căn cứ', detail: '4.500.000đ', severity: 'error' }] });
  ok('thẻ gợi ý: Gửi, Kiểm tra, Sửa giúp, đổi giọng, căn cứ',
    /data-c6="send"/.test(reply) && /data-c6="check"/.test(reply) && /data-c6="revise"/.test(reply)
    && /data-c6-tone="shorter"/.test(reply) && /Căn cứ \(1\)/.test(reply));
  ok('nội dung được escape', reply.includes('&lt;b&gt;x&lt;/b&gt;') && !reply.includes('<b>x</b>'));
  ok('có cảnh báo chặn thì hiện "Vẫn gửi"', /Vẫn gửi/.test(render({ ...base, mode: 'copilot', blocked: true, pending: { kind: 'reply' } })));
  const action = render({ ...base, mode: 'copilot', pending: { kind: 'action', actions: [{ id: 'a1', name: 'order_create', label: 'Tạo đơn hàng', args: { sku: 'S1', qty: 1 }, editable: ['qty'] }] } });
  ok('thẻ thao tác: Duyệt / Không duyệt', /data-c6="approve"/.test(action) && /data-c6="reject"/.test(action));
  ok('chỉ tham số cho phép mới sửa được', /data-c6-key="qty"/.test(action) && !/data-c6-key="sku"/.test(action));

  const elements = {};
  elements['context-body'] = { insertBefore(box) { elements[box.id] = box; } };
  const workspace = {
    window: {}, setInterval() {},
    document: {
      getElementById: id => elements[id],
      createElement: () => ({}),
      addEventListener() {},
    },
  };
  vm.runInNewContext(fs.readFileSync(path.join(__dirname, '../assets/copilot.js'), 'utf8'), workspace);
  let requested;
  workspace.window.SudoCopilot.init({
    root: { addEventListener() {} },
    conversationId: () => 'chat-1',
    staffId: () => '',
    request: async path => {
      requested = path;
      return { ok: true, data: { mode: 'auto', pending: null } };
    },
  });
  ok('đọc trạng thái qua API Workspace của đúng phiên', requested === '/conversations/chat-1/copilot');
  ok('hiện Copilot khi hội thoại đã mở ở tab ngoài Bàn giao', /Bật copilot/.test(elements['c6-copilot']?.innerHTML));
  console.log(`  Copilot C.6: ${total - failed}/${total} đạt`);
  return { total, failed };
};

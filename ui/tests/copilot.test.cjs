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
  const idle = { mode: 'copilot', pending: null };
  ok('có nút bật Copilot', /Bật Copilot/.test(render({ mode: 'auto' })));
  ok('inbox thật không yêu cầu nhập lại lời khách', !/Khách nói|data-c6="suggest"/.test(render(idle)));
  ok('gợi ý mở đầu dùng cùng hành động áp dụng', /Gợi ý mở đầu/.test(render({ ...idle, opening: 'Chào chị' }))
    && /data-c6="apply"/.test(render({ ...idle, opening: 'Chào chị' })));
  const reply = render({ ...idle, pending: { kind: 'reply', text: 'Dạ <b>x</b>',
    evidence: { tools: [{ name: 'pricing_get_quote', result: { price: 1 } }] } } });
  ok('thẻ gợi ý có áp dụng, đổi giọng và căn cứ', /data-c6="apply"/.test(reply)
    && /data-c6-tone="shorter"/.test(reply) && /Căn cứ \(1\)/.test(reply));
  ok('gợi ý được escape và không có nút gửi riêng', reply.includes('&lt;b&gt;x&lt;/b&gt;')
    && !reply.includes('<b>x</b>') && !reply.includes('data-c6="send"'));
  const action = render({ ...idle, pending: { kind: 'action', actions: [{ id: 'a1',
    name: 'order_create', label: 'Tạo đơn hàng', args: { sku: 'S1', qty: 1 }, editable: ['qty'] }] } });
  ok('thẻ thao tác có Duyệt và Không duyệt', /data-c6="approve"/.test(action) && /data-c6="reject"/.test(action));
  ok('chỉ tham số cho phép mới sửa được', /data-c6-key="qty"/.test(action) && !/data-c6-key="sku"/.test(action));
  const calls = [];
  let applied, click;
  const host = { dataset: {}, innerHTML: '' };
  const browser = { window: {}, setInterval() {}, document: {
    getElementById: id => id === 'c6-copilot' ? host : null,
  } };
  vm.runInNewContext(fs.readFileSync(path.join(__dirname, '../assets/copilot.js'), 'utf8'), browser);
  browser.window.SudoCopilot.init({
    root: { addEventListener: (_, fn) => { click = fn; } },
    conversationId: () => 'chat-1',
    staffId: () => 'staff-1',
    opening: () => '',
    apply: (...args) => { applied = args; },
    request: async (url, options) => {
      calls.push([url, options]);
      return { ok: true, data: { mode: 'copilot',
        pending: { kind: 'reply', turn_id: 'message-1', revision: 4, text: 'Dạ em hỗ trợ ạ.' } } };
    },
  });
  await new Promise(resolve => setImmediate(resolve));
  click({ preventDefault() {}, target: { closest: () => ({ dataset: { c6: 'apply' } }) } });
  ok('Dùng gợi ý chỉ điền vào composer và giữ ID của phiên bản', JSON.stringify(applied)
    === JSON.stringify(['Dạ em hỗ trợ ạ.', 'message-1', 4]) && calls.length === 1
    && calls[0][0] === '/conversations/chat-1/copilot?staff_id=staff-1');
  console.log(`  Copilot C.6: ${total - failed}/${total} đạt`);
  return { total, failed };
};

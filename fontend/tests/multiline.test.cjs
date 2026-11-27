/* Tin nhắn nhiều dòng ở trang khách: Enter gửi, Shift + Enter xuống dòng.
   Ba dòng của khách phải đi trong MỘT request và hiện lại đúng ba dòng. */
const { createApp, suite, sleep } = require('./harness.cjs');
const { makeServer, CONV } = require('./fixtures.cjs');
const fs = require('fs');
const path = require('path');

const LINES = ['Dạ, giá này vẫn trong tầm chị dự tính.',
  'Cho chị hỏi giao tới Bình Thạnh có tính phí không em?',
  'Chị hỏi người nhà thêm rồi mới quyết định nha.'];
const MULTI = LINES.join('\n');

module.exports = async function run() {
  const s = suite('Tin nhắn nhiều dòng');

  /* Object.assign giữ nguyên tham chiếu mảng, nên db.messages dưới đây CHÍNH LÀ bảng tin
     nhắn của máy chủ giả: test đọc được những gì máy chủ đã lưu. */
  const db = { messages: [] };
  const server = makeServer(db);
  const cx = createApp({ fetchImpl: server, pathname: '/chat/' + CONV.id });
  await sleep(250);

  /* 1 · Ô soạn tin là textarea, không còn input một dòng */
  const html = cx.html();
  s.assert('ô soạn tin của khách là textarea', /<textarea[^>]*id="cx-input"/.test(html),
    'vẫn đang dùng input một dòng');
  s.assert('ô soạn tin bắt đầu ở một dòng', /id="cx-input"[^>]*rows="1"/.test(html));
  s.check('gợi ý Shift + Enter hiện trong ô soạn tin', cx, ['Shift + Enter để xuống dòng']);

  /* 2 · Shift + Enter: xuống dòng, không gửi */
  const posts = () => cx.callsMatching('/messages$').filter(c => c.method === 'POST');
  const before = posts().length;
  const shiftHandled = cx.keyIn({ __id: 'cx-input' }, { key: 'Enter', shiftKey: true });
  await sleep(120);
  s.assert('Shift + Enter không gửi tin', !shiftHandled && posts().length === before);

  /* 3 · Bộ gõ tiếng Việt / IME đang dựng chữ: Enter là chọn chữ, không gửi */
  const imeHandled = cx.keyIn({ __id: 'cx-input' }, { key: 'Enter', isComposing: true });
  const legacyIme = cx.keyIn({ __id: 'cx-input' }, { key: 'Enter', keyCode: 229 });
  await sleep(120);
  s.assert('Enter khi đang gõ qua IME không gửi tin',
    !imeHandled && !legacyIme && posts().length === before);

  /* 4 · Enter: gửi cả ba dòng trong một request */
  cx.setField('#cx-input', MULTI);
  const enterHandled = cx.keyIn({ __id: 'cx-input' }, { key: 'Enter' });
  await sleep(300);
  const sent = posts().slice(before);
  s.assert('Enter gửi tin', enterHandled && sent.length === 1, 'số request: ' + sent.length);
  s.assert('ba dòng đi trong một message, giữ nguyên ký tự xuống dòng',
    sent.length === 1 && sent[0].body.content === MULTI,
    JSON.stringify(sent[0] && sent[0].body && sent[0].body.content));
  s.assert('máy chủ lưu đúng một bản ba dòng',
    db.messages.filter(m => m.content === MULTI).length === 1);

  /* 5 · Hiển thị: đủ ba dòng, mỗi dòng còn nguyên văn */
  s.check('bong bóng tin hiện đủ ba dòng', cx, LINES);
  const styles = fs.readFileSync(path.join(__dirname, '..', 'assets', 'styles.css'), 'utf8');
  s.assert('bong bóng tin giữ ký tự xuống dòng khi hiển thị',
    /\.bubble\{[^}]*white-space:pre-wrap/.test(styles), 'thiếu white-space:pre-wrap cho .bubble');
  s.assert('ô soạn tin cao theo nội dung rồi cuộn bên trong',
    /textarea\.cx-composer\{[^}]*max-height:[^}]*overflow-y:auto/.test(styles));

  /* 6 · Tải lại trang: lịch sử từ máy chủ vẫn đủ ba dòng */
  const reloaded = createApp({ fetchImpl: server, pathname: '/chat/' + CONV.id });
  await sleep(300);
  s.check('tải lại trang · lịch sử giữ nguyên ba dòng', reloaded, LINES);
  s.collectErrors(reloaded);
  reloaded.restore();

  /* 7 · Chỉ khoảng trắng và xuống dòng thì không gửi */
  const blankBefore = posts().length;
  cx.setField('#cx-input', '\n   \n\t\n');
  cx.keyIn({ __id: 'cx-input' }, { key: 'Enter' });
  cx.click({ appAction: 'cx-send' });
  await sleep(250);
  s.assert('tin chỉ có khoảng trắng hoặc xuống dòng bị chặn tại trình duyệt',
    posts().length === blankBefore);

  /* 8 · Bản nháp nhiều dòng không mất khi SSE làm trang dựng lại */
  cx.input({ __id: 'cx-input', __value: MULTI });
  cx.emitSse('message.created', { conversation_id: CONV.id,
    message: { id: 'm-live', conversation_id: CONV.id, sequence: 99, sender_type: 'agent',
      sender_id: 'agent', content: 'Dạ em kiểm tra phí giao giúp chị ạ.',
      client_message_id: null, in_reply_to: null, created_at: '2026-11-26T03:00:00Z' } });
  await sleep(200);
  s.check('bản nháp nhiều dòng còn nguyên sau khi trang dựng lại', cx, LINES);

  s.collectErrors(cx);
  cx.restore();
  return s.report();
};

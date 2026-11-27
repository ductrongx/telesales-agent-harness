/* Kiểm thử realtime: SSE là cơ chế cập nhật chính của giao diện.
   Mỗi assert tương ứng một yêu cầu: áp sự kiện vào state mà không reload/refetch, không
   mất vị trí cuộn, không mất hay nhân đôi tin nhắn, và polling chỉ chạy khi mất kết nối. */
const { createApp, suite, sleep } = require('./harness.cjs');
const { makeServer, CONV, NOW } = require('./fixtures.cjs');

const GLOBAL_FEED = x => !/\/conversations\//.test(x.url);
const message = (over = {}) => Object.assign({
  id: 'm-rt', conversation_id: CONV.id, sequence: 50, sender_type: 'customer',
  sender_id: CONV.id, content: 'Tin realtime', client_message_id: 'c-rt',
  in_reply_to: null, created_at: NOW
}, over);

module.exports = async function run() {
  const s = suite('Realtime (SSE)');

  /* ═══ 1 · Hai phiên làm việc: một bên gửi, bên còn lại tự cập nhật ═══ */
  const ws = createApp({ fetchImpl: makeServer() });
  await sleep(200);
  s.assert('workspace mở stream toàn hệ thống', ws.openStreams('/events$').filter(GLOBAL_FEED).length === 1);
  s.assert('chưa mở phiên thì không mở stream phiên', ws.openStreams('/conversations/.*/events$').length === 0);

  /* Tin của khách đến ở một phiên đang KHÔNG mở: danh sách phải tự đổi, không reload. */
  const listBefore = ws.callsMatching('/conversations\\?').length;
  ws.emitSse('message.created', { conversation_id: 'c-agent',
    message: message({ id: 'm-agent-1', conversation_id: 'c-agent', content: 'Khách vừa nhắn tin mới' }) });
  await sleep(200);
  s.check('danh sách tự cập nhật tin mới nhất', ws, ['Khách vừa nhắn tin mới']);
  s.assert('không gọi lại GET /conversations khi sự kiện đã đủ dữ liệu',
    ws.callsMatching('/conversations\\?').length === listBefore);

  /* Phiên chưa có trong danh sách: chỉ lúc này mới được đọc lại danh sách. */
  ws.emitSse('message.created', { conversation_id: 'c-moi-toanh',
    message: message({ id: 'm-new', conversation_id: 'c-moi-toanh' }) });
  await sleep(400);
  s.assert('phiên lạ ⇒ đọc lại danh sách một lần',
    ws.callsMatching('/conversations\\?').length === listBefore + 1);

  /* ═══ 2 · Phiên đang mở: tin nhắn và vị trí cuộn ═══ */
  ws.click({ conversation: CONV.id }); await sleep(250);
  s.assert('mở phiên ⇒ mở stream riêng của phiên',
    ws.openStreams('/conversations/.*/events$').length === 1);
  const list = ws.cache['#conversation-list'];
  list.scrollTop = 420;
  const msgBefore = ws.callsMatching('/messages\\?').length;
  const ctxBefore = ws.callsMatching('/context$').length;
  ws.emitSse('message.created', { conversation_id: CONV.id,
    message: message({ id: 'm-open', content: 'Chị cho em hỏi thêm ạ' }) });
  await sleep(150);
  s.check('tin của phiên đang mở hiện ngay', ws, ['Chị cho em hỏi thêm ạ']);
  s.assert('không tải lại lịch sử tin nhắn', ws.callsMatching('/messages\\?').length === msgBefore);
  s.assert('không tải lại ngữ cảnh khách', ws.callsMatching('/context$').length === ctxBefore);
  s.assert('giữ nguyên vị trí cuộn của danh sách', list.scrollTop === 420);

  /* ═══ 3 · Không nhân đôi: cùng một sự kiện phát lại sau khi kết nối lại ═══
     (nội dung xuất hiện cả ở dòng danh sách lẫn trong khung chat, nên so số lần trước/sau) */
  const occurrences = () => (ws.html().match(/Chị cho em hỏi thêm ạ/g) || []).length;
  const seenOnce = occurrences();
  ws.emitSse('message.created', { conversation_id: CONV.id,
    message: message({ id: 'm-open', content: 'Chị cho em hỏi thêm ạ' }) });
  await sleep(120);
  s.assert('sự kiện phát lại không nhân đôi tin nhắn', seenOnce > 0 && occurrences() === seenOnce);

  /* ═══ 4 · AI streaming từng câu, rồi kết lượt ═══ */
  ws.emitSse('message_delta', { conversation_id: CONV.id, message_id: 'm-open', text: 'Dạ em kiểm tra ạ.' });
  ws.emitSse('message_delta', { conversation_id: CONV.id, message_id: 'm-open', text: 'Máy còn hàng ạ.' });
  await sleep(60);
  s.check('từng câu hiện dần khi lượt chưa xong', ws, ['Dạ em kiểm tra ạ. Máy còn hàng ạ.', 'đang trả lời']);
  ws.emitSse('message.created', { conversation_id: CONV.id,
    message: message({ id: 'm-reply', sender_type: 'agent', sender_id: 'agent', sequence: 51,
      content: 'Dạ em kiểm tra ạ. Máy còn hàng ạ.', client_message_id: null, in_reply_to: 'm-open' }) });
  ws.emitSse('message.processed', { conversation_id: CONV.id, message_id: 'm-open', status: 'completed' });
  await sleep(300);
  s.check('bản chính thức thay bản nháp', ws, ['Dạ em kiểm tra ạ. Máy còn hàng ạ.'], ['đang trả lời']);
  s.assert('kết lượt đọc lại hồ sơ khách đúng một lần, không đọc lại tin nhắn',
    ws.callsMatching('/context$').length === ctxBefore + 1 &&
    ws.callsMatching('/messages\\?').length === msgBefore);

  /* ═══ 5 · Bàn giao và hàng đợi ═══ */
  const queueBefore = ws.callsMatching('/staff/handoffs\\?').length;
  ws.emitSse('handoff.queued', { conversation_id: 'c-agent', handoff_id: 'h-9', status: 'queued' });
  await sleep(400);
  s.assert('handoff ⇒ đọc lại hàng đợi', ws.callsMatching('/staff/handoffs\\?').length > queueBefore);
  s.check('dòng chuyển sang chờ tiếp nhận', ws, ['Chờ tiếp nhận']);
  ws.emitSse('conversation.closed', { conversation_id: CONV.id });
  await sleep(150);
  s.check('kết thúc phiên hiện ngay trên phiên đang mở', ws, ['Đã kết thúc']);

  /* ═══ 6 · Mất kết nối ⇒ polling; nối lại ⇒ dừng polling ═══ */
  const beforeDrop = ws.callsMatching('/conversations\\?').length;
  ws.dropSse(null, false);          /* blip: EventSource tự thử lại, app không can thiệp */
  await sleep(300);
  s.assert('blip ngắn chưa bật polling', ws.callsMatching('/conversations\\?').length === beforeDrop);
  ws.dropSse(null, true);           /* máy chủ lỗi: trình duyệt bỏ cuộc */
  await sleep(2600);
  const polled = ws.callsMatching('/conversations\\?').length;
  s.assert('mất kết nối ⇒ polling 4 giây tiếp quản', polled > beforeDrop);
  s.assert('mất kết nối ⇒ tự mở lại stream', ws.openStreams().length > 0);
  await sleep(2600);
  s.assert('stream mở lại ⇒ polling dừng, không tải song song',
    ws.callsMatching('/conversations\\?').length <= polled + 1);
  s.collectErrors(ws);
  ws.restore();

  /* ═══ 7 · Trang khách: chỉ nghe phiên của mình ═══ */
  const cxServer = makeServer();
  const cx = createApp({ fetchImpl: cxServer, pathname: '/chat/' + CONV.id });
  await sleep(250);
  s.assert('trang khách không nghe stream toàn hệ thống',
    cx.openStreams('/events$').filter(GLOBAL_FEED).length === 0);
  s.assert('trang khách mở stream của đúng phiên',
    cx.openStreams('/conversations/' + CONV.id + '/events(\\?|$)').length === 1);
  const cxMsgBefore = cx.callsMatching('/messages\\?').length;
  cx.emitSse('message.created', { conversation_id: CONV.id,
    message: message({ id: 'm-cx', sender_type: 'agent', sender_id: 'agent', sequence: 60,
      content: 'Dạ shop còn hàng ạ', client_message_id: null, in_reply_to: null }) });
  await sleep(150);
  s.check('khách thấy câu trả lời ngay', cx, ['Dạ shop còn hàng ạ']);
  s.assert('khách không phải tải lại lịch sử',
    cx.callsMatching('/messages\\?').length === cxMsgBefore);

  /* Khách gửi tin: bản gửi tạm được thay bằng bản của máy chủ, rồi SSE phát lại chính bản
     đó (cùng id như receipt) — vẫn phải chỉ có một dòng. */
  cx.setField('#cx-input', 'Shop còn màu trắng không?');
  cx.click({ appAction: 'cx-send' }); await sleep(250);
  const count = () => (cx.html().match(/Shop còn màu trắng không\?/g) || []).length;
  s.assert('bản gửi tạm được thay bằng bản của máy chủ', count() === 1);
  const stored = cxServer.db.messages.filter(m => m.content === 'Shop còn màu trắng không?');
  s.assert('máy chủ lưu đúng một bản', stored.length === 1);
  cx.emitSse('message.created', { conversation_id: CONV.id, message: stored[0] });
  await sleep(150);
  s.assert('tin khách vừa gửi không bị nhân đôi', count() === 1);
  s.collectErrors(cx);
  cx.restore();

  return s.report();
};

/* Kiểm thử đồng bộ tin nhắn qua SSE của từng hội thoại. */
const { createApp, suite, sleep } = require('./harness.cjs');
const { makeServer, CONV, MSGS, NOW } = require('./fixtures.cjs');

module.exports = async function run() {
  const s = suite('Realtime (SSE)');
  const conversation = { ...CONV };
  const messages = MSGS.map(message => ({ ...message }));
  const server = makeServer({ conversations: [conversation], messages });
  const message = {
    id: 'm-live-staff', conversation_id: CONV.id, sequence: 50,
    sender_type: 'staff', sender_id: 'sale-01',
    content: 'Nhân viên đã nhận được câu hỏi.', created_at: NOW
  };
  const eventPath = '/conversations/' + CONV.id + '/events';
  const activeChatFeeds = app => app.sse
    .filter(stream => !stream.closed && /\/conversations\/[^/]+\/events/.test(stream.url));
  const reads = app => app.callsMatching('/messages\\?');
  const countMessage = app => app.html().split(message.content).length - 1;

  const workspace = createApp({ fetchImpl: server });
  try {
    await sleep(180);
    s.assert('chưa chọn phiên thì chưa nghe SSE riêng', activeChatFeeds(workspace).length === 0);
    workspace.click({ conversation: CONV.id });
    await sleep(250);
    const feeds = activeChatFeeds(workspace);
    s.assert('nhân viên chỉ mở stream của phiên đang xem',
      feeds.length === 1 && new URL(feeds[0].url).pathname === eventPath);

    const list = workspace.cache['#conversation-list'];
    list.scrollTop = 420;
    const before = reads(workspace).length;
    messages.push(message);
    workspace.emitSse('message.created', { message }, 50);
    await sleep(250);
    s.check('nhân viên thấy tin mới mà không tải lại trang', workspace, [message.content]);
    s.assert('đọc tiếp lịch sử theo cursor', reads(workspace).length === before + 1 &&
      reads(workspace).at(-1).url.includes('after_sequence=2'));
    s.assert('giữ vị trí cuộn danh sách khi có tin mới', list.scrollTop === 420);
    s.collectErrors(workspace);
  } finally {
    workspace.restore();
  }

  const customer = createApp({ fetchImpl: server, pathname: '/chat/' + CONV.id });
  try {
    await sleep(250);
    const feeds = activeChatFeeds(customer);
    s.assert('khách chỉ mở stream của phiên mình với viewer=customer',
      feeds.length === 1 && new URL(feeds[0].url).pathname === eventPath &&
      new URL(feeds[0].url).searchParams.get('viewer') === 'customer');
    s.assert('tin đã có trong lịch sử chỉ hiện một lần', countMessage(customer) === 1);
    customer.emitSse('message.created', { message }, 50);
    await sleep(250);
    s.assert('SSE phát lại không nhân đôi tin', countMessage(customer) === 1);

    conversation.status = 'closed';
    customer.emitSse('conversation.closed', {}, 51);
    await sleep(250);
    s.check('phiên đóng từ máy chủ tự cập nhật trên trang khách', customer, ['Cuộc trò chuyện đã kết thúc']);
    s.collectErrors(customer);
  } finally {
    customer.restore();
  }
  return s.report();
};

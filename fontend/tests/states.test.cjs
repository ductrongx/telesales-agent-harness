/* Kiểm thử trạng thái: loading, rỗng, lỗi, timeout, mất kết nối,
   SSE/polling, chống gửi trùng, xung đột nhận handoff, điều hướng và responsive. */
const { createApp, suite, sleep } = require('./harness.cjs');
const { makeServer, CONV, conversation } = require('./fixtures.cjs');

const empty = () => async (url, init, parsed) => {
  const u = new URL(url), json = (d, s = 200) => ({ ok: s < 400, status: s, json: async () => d });
  if (u.pathname === '/conversations') return json({ conversations: [] });
  if (u.pathname === '/staff/handoffs') return json({ handoffs: [] });
  return json({ error: { code: 'not_found', message: 'x' } }, 404);
};
const erroring = (code, status) => async () => ({ ok: false, status, json: async () => ({ error: { code, message: code } }) });

module.exports = async function run() {
  const s = suite('Trạng thái & đồng bộ');

  /* 1 · Mở bằng file:// và chưa cấu hình API */
  const blank = createApp({ fetchImpl: makeServer(), settings: { apiBase: '' }, protocol: 'file:', origin: 'null' });
  await sleep(120);
  s.check('chưa cấu hình API · trạng thái rỗng, không dữ liệu giả', blank, ['Chưa kết nối dữ liệu'], ['Nguyễn A']);
  s.assert('không gọi mạng khi thiếu địa chỉ API', blank.calls.length === 0);
  blank.restore();

  /* 1b · Trang do FastAPI phục vụ: API cùng origin, không cần cấu hình */
  const same = createApp({ fetchImpl: makeServer(), settings: { apiBase: '' }, origin: 'http://127.0.0.1:8000' });
  await sleep(200);
  s.assert('để trống địa chỉ API ⇒ gọi cùng origin',
    same.calls.length > 0 && same.calls.every(c => c.url.startsWith('http://127.0.0.1:8000/')));
  s.check('cùng origin · tải được dữ liệu thật', same, ['Chờ tiếp nhận']);
  same.nav('/workspace/settings'); await sleep(120);
  s.check('cài đặt nói rõ đang dùng cùng origin', same, ['Đang dùng cùng origin']);
  same.restore();

  /* 2 · Danh sách rỗng */
  const none = createApp({ fetchImpl: empty() });
  await sleep(150);
  s.check('danh sách rỗng · không thay bằng dữ liệu minh họa', none, ['Chưa có hội thoại']);
  none.nav('/workspace/queue'); await sleep(150);
  s.check('hàng đợi rỗng', none, ['Chưa có yêu cầu nào']);
  none.restore();

  /* 3 · Lỗi máy chủ có mã riêng */
  const broken = createApp({ fetchImpl: erroring('chat_not_configured', 503) });
  await sleep(150);
  s.check('503 chat_not_configured · thông điệp riêng', broken, ['Máy chủ chưa cấu hình dịch vụ hội thoại']);
  broken.restore();

  /* 4 · Mất kết nối giữa chừng: giữ dữ liệu cũ và báo rõ */
  const flaky = createApp({ fetchImpl: makeServer() });
  await sleep(150);
  flaky.setOffline(true);
  flaky.click({ action: 'refresh' }); await sleep(200);
  s.check('mất kết nối · báo lỗi, không trắng trang', flaky, ['Không thể tải hội thoại']);
  flaky.setOffline(false);
  flaky.click({ action: 'refresh' }); await sleep(250);
  s.check('kết nối lại · dữ liệu trở lại', flaky, ['phiên đã tải']);
  flaky.restore();

  /* 5 · Chống gửi trùng: receipt processing giữ nguyên client_message_id */
  const dedupe = createApp({ fetchImpl: makeServer() });
  await sleep(150);
  dedupe.nav('/chat'); await sleep(150);
  dedupe.click({ appAction: 'cx-open' }); await sleep(250);
  dedupe.setField('#cx-input', 'Tin nhắn thử');
  dedupe.click({ appAction: 'cx-send' }); await sleep(250);
  const first = dedupe.callsMatching('/messages$').filter(c => c.method === 'POST');
  s.assert('mỗi lần gửi sinh một client_message_id', new Set(first.map(c => c.body.client_message_id)).size === first.length);
  dedupe.restore();

  /* 6 · Retry dùng lại đúng client_message_id */
  const pending = createApp({ fetchImpl: async (url, init, parsed) => {
    const u = new URL(url), json = (d, st = 200) => ({ ok: st < 400, status: st, json: async () => d });
    if (u.pathname === '/conversations' && parsed.method === 'POST') return json({ conversation: conversation({ id: 'cx-1', owner_type: 'agent', handoff_status: 'none', handoff_id: null, last_message: null }) }, 201);
    if (/\/messages$/.test(u.pathname) && parsed.method === 'POST') return json({ message: { id: 'm1', sequence: 1, sender_type: 'customer', content: parsed.body.content, created_at: '2026-11-22T03:00:00Z' }, agent_message: null, status: 'processing', error: null }, 202);
    if (/\/messages$/.test(u.pathname)) return json({ messages: [] });
    if (/^\/conversations\/[^/]+$/.test(u.pathname)) return json(conversation({ id: 'cx-1', owner_type: 'agent' }));
    if (u.pathname === '/conversations') return json({ conversations: [] });
    if (u.pathname === '/staff/handoffs') return json({ handoffs: [] });
    return json({ error: { code: 'not_found', message: 'x' } }, 404);
  } });
  await sleep(120);
  pending.nav('/chat'); await sleep(150);
  pending.click({ appAction: 'cx-open' }); await sleep(250);
  pending.setField('#cx-input', 'Chờ phản hồi');
  pending.click({ appAction: 'cx-send' }); await sleep(250);
  s.check('receipt processing · khoá ô soạn và mời kiểm tra lại', pending, ['Đang gửi và chờ phản hồi', 'Kiểm tra lại']);
  pending.click({ appAction: 'cx-retry' }); await sleep(250);
  const ids = pending.callsMatching('/messages$').filter(c => c.method === 'POST').map(c => c.body.client_message_id);
  s.assert('kiểm tra lại gửi đúng mã cũ, không tạo tin trùng', ids.length === 2 && ids[0] === ids[1]);
  pending.setField('#cx-input', 'Gửi chen khi đang chờ');
  pending.click({ appAction: 'cx-send' }); await sleep(200);
  const after = pending.callsMatching('/messages$').filter(c => c.method === 'POST');
  s.assert('đang chờ phản hồi thì chặn gửi tin mới', after.length === ids.length);
  pending.restore();

  /* 7 · Xung đột nhận handoff (409) */
  const taken = createApp({ fetchImpl: async (url, init, parsed) => {
    const u = new URL(url), json = (d, st = 200) => ({ ok: st < 400, status: st, json: async () => d });
    if (/\/accept$/.test(u.pathname)) return json({ error: { code: 'handoff_already_assigned', message: 'x' } }, 409);
    return makeServer()(url, init, parsed);
  } });
  await sleep(150);
  taken.click({ conversation: CONV.id }); await sleep(200);
  taken.click({ appAction: 'accept', handoff: 'h-1', cid: CONV.id }); await sleep(250);
  s.assert('409 không làm đổi trạng thái tại chỗ', !taken.html().includes('Nhân viên xử lý') || taken.html().includes('Chờ tiếp nhận'));
  s.assert('vẫn ở lại màn hội thoại sau 409', taken.html().includes('Ngữ cảnh khách hàng'));
  taken.restore();

  /* 8 · Nhân viên chưa được phân công thì không gửi được */
  const notMine = createApp({ fetchImpl: makeServer(), settings: { staffId: 'sale-09' } });
  await sleep(150);
  notMine.click({ conversation: 'c-mine' }); await sleep(200);
  s.check('phiên của người khác · chỉ xem', notMine, ['phụ trách']);
  s.assert('không gọi API gửi tin khi chưa được phân công',
    (notMine.click({ appAction: 'staff-send' }), !notMine.called('POST', '/staff/conversations/.*/messages')));
  notMine.restore();

  /* 9 · SSE và polling */
  const live = createApp({ fetchImpl: makeServer() });
  await sleep(150);
  live.click({ conversation: CONV.id }); await sleep(200);
  const before = live.callsMatching('/messages\\?').length;
  live.emitSse('message.created'); await sleep(250);
  s.assert('sự kiện SSE kích hoạt tải lại hội thoại', live.callsMatching('/messages\\?').length > before);
  s.assert('chỉ mở một kết nối SSE cho mỗi phiên', live.sse.filter(x => !x.closed).length <= 1);
  s.assert('nghe sự kiện message_delta', live.sse.some(x => !x.closed && x.types().includes('message_delta')));
  /* 9b · Câu trả lời đang stream: hiện từng câu trước khi lượt xong */
  live.emitSse('message_delta', { message_id: 'm-live', text: 'Dạ em chào chị ạ.' });
  live.emitSse('message_delta', { message_id: 'm-live', text: 'Máy này chạy êm lắm ạ.' });
  await sleep(20);
  s.check('message_delta · hiện câu đang trả lời', live, ['Dạ em chào chị ạ. Máy này chạy êm lắm ạ.', 'đang trả lời']);
  live.emitSse('message.processed', { message_id: 'm-live', status: 'failed' }); await sleep(250);
  s.check('message.processed · bỏ bản nháp của lượt', live, [], ['Máy này chạy êm lắm ạ.']);
  /* SSE phát lại từ đầu: câu của lượt đã có trả lời chính thức (m2 trả lời m1) không hiện lại */
  live.emitSse('message_delta', { message_id: 'm1', text: 'Câu cũ phát lại' }); await sleep(20);
  s.check('message_delta cũ · không hiện lại', live, [], ['Câu cũ phát lại']);
  live.restore();

  /* 10 · Điều hướng và deep-link */
  const routed = createApp({ fetchImpl: makeServer(), pathname: '/workspace/playground' });
  await sleep(150);
  s.check('deep-link /workspace/playground', routed, ['Playground', 'Inspector']);
  routed.nav('/workspace/settings'); await sleep(120);
  s.assert('điều hướng cập nhật URL', routed.path() === '/workspace/settings');
  routed.restore();
  const deep = createApp({ fetchImpl: makeServer(), pathname: '/chat/' + CONV.id });
  await sleep(250);
  s.check('deep-link /chat/:id mở đúng phiên', deep, ['Trợ lý AI']);
  s.assert('không hiện công cụ nội bộ ở trang khách', !deep.html().includes('Playground') && !deep.html().includes('Handoff Brief'));
  deep.restore();

  /* 11 · Responsive: bố cục hẹp vẫn render đủ */
  const mobile = createApp({ fetchImpl: makeServer(), innerWidth: 420 });
  await sleep(150);
  s.check('màn hình hẹp vẫn dựng được giao diện', mobile, ['Danh sách hội thoại']);
  s.assert('có nút mở menu cho màn hình hẹp', mobile.html().includes('data-action="menu"'));
  mobile.restore();

  /* 12 · Chọn hội thoại không dựng lại danh sách, không mất vị trí cuộn */
  const keep = createApp({ fetchImpl: makeServer() });
  await sleep(220);
  const list = keep.cache['#conversation-list'], search = keep.cache['#ws-search'];
  s.assert('danh sách hội thoại có vùng cuộn riêng', !!list && !!search);
  list.scrollTop = 420;
  const shellBefore = keep.cache['#app'].innerHTML, callsBefore = keep.calls.length;
  keep.click({ conversation: 'c-agent' }); await sleep(260);
  s.assert('chọn hội thoại giữ nguyên vị trí cuộn', list.scrollTop === 420);
  s.assert('chọn hội thoại không dựng lại khung ngoài', keep.cache['#app'].innerHTML === shellBefore);
  s.assert('chọn hội thoại không gọi lại GET /conversations',
    !keep.calls.slice(callsBefore).some(c => /\/conversations\?/.test(c.url)));
  s.check('panel bên phải vẫn đổi theo phiên đang chọn', keep, ['Ngữ cảnh khách hàng', 'Gửi trả lời']);
  keep.click({ conversation: '8f3a91c4-0000-4000-8000-000000000001' }); await sleep(260);
  s.assert('đổi qua lại nhiều phiên vẫn giữ vị trí cuộn', list.scrollTop === 420);

  /* 13 · Tải lại dữ liệu nền không reset cuộn và ô tìm kiếm */
  list.scrollTop = 310; search.value = 'máy lọc';
  keep.click({ action: 'refresh' }); await sleep(320);
  s.assert('tải lại danh sách vẫn giữ vị trí cuộn', list.scrollTop === 310);
  s.assert('tải lại danh sách vẫn giữ từ khoá tìm kiếm', search.value === 'máy lọc');
  keep.restore();

  /* 14 · Gom nhóm chỉ theo danh tính đã xác minh */
  const row = (over) => Object.assign({
    id: 'x', channel: 'hotline', call_date: '2026-11-23', status: 'active', owner_type: 'agent',
    assigned_staff_id: null, version: 1, created_at: '2026-11-23T01:00:00Z', updated_at: '2026-11-23T02:00:00Z',
    identity_status: 'unresolved', customer_ref: null, handoff_status: 'none', handoff_id: null,
    last_message: { id: 'm', sequence: 1, sender_type: 'customer', content: 'Chị Lan 0900000001 hỏi máy lọc', created_at: '2026-11-23T02:00:00Z' }
  }, over);
  const grouped = createApp({ fetchImpl: makeServer({ conversations: [
    row({ id: 'ver-1', customer_ref: 'C77', identity_status: 'resolved' }),
    row({ id: 'ver-2', customer_ref: 'C77', identity_status: 'resolved' }),
    row({ id: 'ver-3', customer_ref: 'C88', identity_status: 'resolved' }),
    row({ id: 'unv-1' }), row({ id: 'unv-2' }),
    row({ id: 'amb-1', customer_ref: 'C99', identity_status: 'ambiguous' }),
    row({ id: 'amb-2', customer_ref: 'C99', identity_status: 'ambiguous' })
  ] }) });
  await sleep(250);
  const inbox = () => grouped.html();
  s.assert('hai phiên cùng customer_ref đã xác minh ⇒ gom một nhóm',
    inbox().includes('data-inbox-group="cus:C77"') && inbox().includes('2 phiên') && inbox().includes('Đã xác minh'));
  s.assert('phiên con hiển thị dạng lồng, không lặp lại tên khách',
    (inbox().match(/convo-session /g) || []).length === 2 && (inbox().match(/Khách C77/g) || []).length === 1);
  s.assert('phiên con nêu kênh thay cho avatar khách', inbox().includes('convo-session-channel'));
  s.assert('khách đã xác minh khác customer_ref ⇒ không gom chung',
    !inbox().includes('data-inbox-group="cus:C88"'));
  s.assert('hai phiên chưa xác minh dù thông tin giống nhau ⇒ không gom',
    !inbox().includes('data-inbox-group="ses:'));
  s.assert('có customer_ref nhưng identity_status chưa phải resolved ⇒ không gom',
    !inbox().includes('data-inbox-group="cus:C99"'));
  s.assert('mọi phiên vẫn hiển thị đủ (7 phiên)',
    (inbox().match(/data-conversation="/g) || []).length === 7);
  s.assert('chỉ có đúng một nhóm trên danh sách',
    (inbox().match(/data-inbox-group="/g) || []).length === 1);

  /* 15 · Thu gọn nhóm: không gọi lại API, không mất vị trí cuộn */
  const gList = grouped.cache['#conversation-list'];
  gList.scrollTop = 260;
  const gCalls = grouped.calls.length;
  grouped.click({ inboxGroup: 'cus:C77' }); await sleep(120);
  s.assert('thu gọn nhóm ẩn các phiên bên trong',
    (grouped.html().match(/data-conversation="/g) || []).length === 5);
  s.assert('thu gọn nhóm không gọi lại API', grouped.calls.length === gCalls);
  s.assert('thu gọn nhóm giữ nguyên vị trí cuộn', gList.scrollTop === 260);
  grouped.click({ inboxGroup: 'cus:C77' }); await sleep(120);
  s.assert('mở lại nhóm hiện đủ phiên', (grouped.html().match(/data-conversation="/g) || []).length === 7);
  grouped.click({ conversation: 'ver-2' }); await sleep(260);
  s.assert('chọn phiên trong nhóm vẫn giữ nhóm đang mở',
    (grouped.html().match(/data-conversation="/g) || []).length === 7);
  /* Đánh dấu dòng đang chọn là thao tác trên DOM thật (classList.toggle), DOM giả không mô phỏng
     được; kiểm tra phần markup bằng một lần render đầy đủ. */
  grouped.click({ action: 'refresh' }); await sleep(320);
  s.assert('chỉ phiên đang chọn được tô nền',
    (grouped.html().match(/is-selected/g) || []).length === 1 && grouped.html().includes('data-conversation="ver-2"'));
  s.assert('tải lại danh sách không đóng nhóm đang mở',
    (grouped.html().match(/data-conversation="/g) || []).length === 7);
  s.assert('chọn phiên trong nhóm giữ nguyên vị trí cuộn', gList.scrollTop === 260);
  grouped.restore();

  /* 16 · Ba trạng thái: chưa xem · đang xem · đã xem */
  const msg = (cid) => ({ id: 'm-' + cid, conversation_id: cid, sequence: 1, sender_type: 'customer',
    sender_id: cid, content: 'Tin mới của ' + cid, client_message_id: null, in_reply_to: null,
    created_at: '2026-11-23T02:00:00Z' });
  const unread = createApp({ fetchImpl: makeServer({
    conversations: [
      row({ id: 'ver-1', customer_ref: 'C77', identity_status: 'resolved' }),
      row({ id: 'ver-2', customer_ref: 'C77', identity_status: 'resolved' }),
      row({ id: 'solo-1' })
    ],
    messages: [msg('ver-1'), msg('ver-2'), msg('solo-1')]
  }) });
  await sleep(250);
  s.assert('phiên chưa mở lần nào ⇒ đánh dấu chưa xem',
    (unread.html().match(/is-unread/g) || []).length === 3 && unread.html().includes('convo-unread-dot'));
  s.assert('nhóm có phiên chưa xem thì báo số lượng',
    unread.html().includes('has-unread') && unread.html().includes('2 chưa xem'));
  unread.click({ conversation: 'ver-1' }); await sleep(300);
  const afterOpen = unread.html();
  s.assert('phiên đang mở dùng nền đang xem, không phải chưa xem',
    afterOpen.includes('convo-session is-selected') && !/data-conversation="ver-1"[^>]*is-unread/.test(afterOpen));
  s.assert('các phiên khác vẫn giữ trạng thái chưa xem',
    (afterOpen.match(/is-unread/g) || []).length === 2);
  unread.click({ conversation: 'solo-1' }); await sleep(300);
  s.assert('phiên đã xem rồi thì chuyển sang nhạt màu',
    (unread.html().match(/is-read/g) || []).length === 1);
  s.assert('ghi nhớ đã xem trong localStorage, không gửi lên máy chủ',
    !!unread.globals.localStorage.getItem('sudo.inbox.seen.v1') &&
    !unread.calls.some(c => /seen|read/.test(c.url)));
  unread.restore();

  return s.report();
};

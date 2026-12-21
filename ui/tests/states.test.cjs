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
  dedupe.change({ appChange: 'cx-channel', __value: 'chat_fanpage' }); await sleep(60);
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
  pending.change({ appChange: 'cx-channel', __value: 'chat_fanpage' }); await sleep(60);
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

  /* Workspace maintains a separate handoff stream alongside the open chat. */
  const chatStreams = app => app.sse.filter(x => !x.closed && x.url.includes('/conversations/'));
  /* 9 · SSE và polling */
  const live = createApp({ fetchImpl: makeServer() });
  await sleep(150);
  live.click({ conversation: CONV.id }); await sleep(200);
  const before = live.callsMatching('/messages\\?').length;
  live.emitSse('message.created'); await sleep(250);
  s.assert('sự kiện SSE kích hoạt tải lại hội thoại', live.callsMatching('/messages\\?').length > before);
  s.assert('chỉ mở một kết nối SSE cho mỗi phiên', chatStreams(live).length === 1);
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

  /* 9c · Gộp tải lại: một loạt sự kiện sát nhau (SSE phát lại lịch sử khi mở phiên) chỉ tải một lần */
  const burst = createApp({ fetchImpl: makeServer() });
  await sleep(150);
  burst.click({ conversation: CONV.id }); await sleep(250);
  const pageLoads = () => burst.callsMatching('/messages\?').length;
  const beforeBurst = pageLoads();
  for (let i = 1; i <= 12; i++) burst.emitSse(i % 3 ? 'message.created' : 'message.processed', { message_id: 'm' + i }, i);
  await sleep(400);
  s.assert('12 sự kiện sát nhau chỉ tải tin nhắn một lần (không phải 12)', pageLoads() - beforeBurst === 1);
  burst.emitSse('message.created', {}, 13); await sleep(40);
  burst.emitSse('message.created', {}, 14); await sleep(400);
  s.assert('sự kiện đến sau đó vẫn được tải', pageLoads() - beforeBurst >= 2);
  burst.restore();

  /* 9d · Mất kết nối: giữ vòng hỏi dự phòng, nối lại SSE từ sự kiện đã nhận, rồi bỏ vòng dự phòng */
  const reconn = createApp({ fetchImpl: makeServer() });
  await sleep(150);
  reconn.click({ conversation: CONV.id }); await sleep(250);
  const firstEs = chatStreams(reconn)[0];
  s.assert('mở kết nối đầu tiên không kèm mốc sự kiện (xem từ đầu)', firstEs && !/after_id/.test(firstEs.url));
  firstEs.open();
  reconn.emitSse('message.created', {}, 41); reconn.emitSse('message.processed', { message_id: 'mx' }, 42);
  await sleep(250);
  firstEs.drop(true);   // trình duyệt bỏ cuộc, ví dụ máy chủ khởi động lại trả lỗi HTTP
  s.assert('kết nối đã đóng khi bỏ cuộc', firstEs.closed === true);
  await sleep(1300);  // độ trễ nối lại đầu tiên là 1 giây
  const secondEs = chatStreams(reconn)[0];
  s.assert('tự mở lại SSE thay vì chỉ hỏi định kỳ mãi', secondEs && secondEs !== firstEs);
  s.assert('nối lại từ sự kiện cuối đã nhận (không phát lại lịch sử)', secondEs && /after_id=42$/.test(secondEs.url));
  const beforeOpen = reconn.callsMatching('/messages\?').length;
  secondEs.open(); await sleep(300);
  s.assert('nối lại xong thì tải phần đã lỡ trong lúc mất kết nối', reconn.callsMatching('/messages\?').length > beforeOpen);
  /* Đang chờ nối lại mà mở phiên khác: lần nối lại của phiên cũ phải bị huỷ, không đè lên phiên mới. */
  secondEs.drop(true);
  reconn.click({ conversation: 'c-agent' }); await sleep(1500);
  const openNow = chatStreams(reconn);
  s.assert('mở phiên khác thì chỉ còn một SSE, của phiên mới', openNow.length === 1 && openNow[0].url.includes('/c-agent/'));
  reconn.restore();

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

  const missing = createApp({ fetchImpl: makeServer(), pathname: '/chat/missing-conversation',
    localStorage: { 'sudo.customer.session.v1': JSON.stringify({convId:'missing-conversation',pending:{id:'old'}}) } });
  await sleep(250);
  s.assert('phiên không còn thì về trang bắt đầu, không giữ URL cũ', missing.path() === '/chat');
  s.assert('phiên không còn thì không hiện cảnh báo cũ', !missing.html().includes('Không tìm thấy cuộc trò chuyện này'));
  s.assert('phiên không còn thì xóa cả phiên và tin đang chờ trong bộ nhớ trình duyệt',
    (() => { const saved = JSON.parse(missing.globals.localStorage.getItem('sudo.customer.session.v1')); return saved.convId === null && saved.pending === null; })());
  s.assert('phiên không còn thì không gọi thêm /messages gây 404 thừa và không gọi API nhân viên trên /chat',
    !missing.callsMatching('/messages').length && !missing.callsMatching('/staff/handoffs').length);
  s.assert('ô nhập SĐT/ID hiển thị rõ chữ, không ẩn như mật khẩu',
    missing.html().includes('id="cx-ident"') && !missing.html().includes('type="password"'));
  missing.restore();

  const endedBare = createApp({ fetchImpl: makeServer(), pathname: '/chat',
    localStorage: { 'sudo.customer.session.v1': JSON.stringify({convId:'c-closed',pending:null}) } });
  await sleep(250);
  s.check('vào /chat khi phiên lưu trước đó đã kết thúc thì mở màn hình bắt đầu cuộc mới', endedBare, ['Bắt đầu trò chuyện']);
  s.assert('xóa phiên đã kết thúc khỏi bộ nhớ tự động mở lại',
    (() => { const saved = JSON.parse(endedBare.globals.localStorage.getItem('sudo.customer.session.v1')); return saved.convId === null && saved.pending === null; })());
  endedBare.restore();

  const endedDeep = createApp({ fetchImpl: makeServer(), pathname: '/chat/c-closed' });
  await sleep(250);
  s.check('deep-link /chat/:id của phiên đã kết thúc vẫn mở lại để xem nội dung', endedDeep, ['Đã kết thúc', 'Nội dung vẫn được lưu']);
  endedDeep.restore();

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
    inbox().includes('data-inbox-group="cus:C77"') && inbox().includes('class="inbox-group-verified"') && inbox().includes('class="inbox-group-meta"'));
  s.assert('phiên con nằm trong khung riêng của nhóm, không phải dòng rời rạc',
    inbox().includes('inbox-group-sessions') && (inbox().match(/class="convo-session /g) || []).length === 2);
  s.assert('phiên con không lặp lại tên khách, dùng chip kênh',
    !inbox().includes('Khách C77') && inbox().includes('Khách đã xác minh') && inbox().includes('convo-session-channel'));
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
    grouped.html().includes('class="inbox-group-sessions" hidden') && grouped.html().includes('aria-expanded="false"'));
  s.assert('thu gọn nhóm không gọi lại API', grouped.calls.length === gCalls);
  s.assert('thu gọn nhóm giữ nguyên vị trí cuộn', gList.scrollTop === 260);
  grouped.click({ inboxGroup: 'cus:C77' }); await sleep(120);
  s.assert('session container restored', grouped.html().includes('class="inbox-group-sessions"') && grouped.html().includes('aria-expanded="true"'));
  s.assert('mở lại nhóm hiện đủ phiên', (grouped.html().match(/data-conversation="/g) || []).length === 7);
  grouped.restore();

  const recent = { id: 'read-m1', conversation_id: 'read-1', sequence: 1, sender_type: 'customer', content: 'Hello', created_at: '2026-11-23T02:00:00Z' };
  const readRows = [row({ id: 'read-1', last_message: recent })];
  const readMessages = [recent];
  const readApp = createApp({ fetchImpl: makeServer({ conversations: readRows, messages: readMessages }) });
  await sleep(200);
  s.assert('message initially unread', /v11-convo-row[^"]*is-unread[^"]*" data-conversation="read-1"/.test(readApp.html()));
  readApp.click({ conversation: 'read-1' }); await sleep(200);
  readApp.click({ action: 'refresh' }); await sleep(250);
  s.assert('opened message becomes read', !/v11-convo-row[^"]*is-unread[^"]*" data-conversation="read-1"/.test(readApp.html()));
  const next = { ...recent, id: 'read-m2', sequence: 2, content: 'New message' };
  readMessages.push(next); readRows[0].last_message = next;
  readApp.click({ action: 'refresh' }); await sleep(250);
  s.assert('new message becomes unread again', /v11-convo-row[^"]*is-unread[^"]*" data-conversation="read-1"/.test(readApp.html()));
  readApp.restore();

  return s.report();
};

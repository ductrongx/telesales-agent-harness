/* Kiểm thử hợp đồng API: UI phải gọi đúng path, method, query và body
   như mô tả trong /openapi.json của backend. */
const { createApp, suite, sleep } = require('./harness.cjs');
const { makeServer } = require('./fixtures.cjs');

const ENDPOINTS = [
  'GET /conversations', 'POST /conversations', 'GET /conversations/{id}',
  'GET /conversations/{id}/messages', 'POST /conversations/{id}/messages', 'POST /conversations/{id}/close',
  'GET /conversations/{id}/events', 'GET /staff/conversations/{id}/context', 'POST /staff/conversations/{id}/messages',
  'GET /staff/handoffs', 'GET /staff/handoffs/{id}', 'POST /staff/handoffs/{id}/accept', 'GET /staff/handoff-events',
  'POST /audio/recordings', 'GET /improvement/status', 'GET /improvement/proposals',
  'GET /improvement/proposals/{id}', 'POST /improvement/proposals/{id}/review',
  'GET /policy/documents', 'GET /policy/documents/{doc_id}',
  'GET /policy/documents/{doc_id}/chunks', 'GET /policy/chunks/{chunk_id}',
  'POST /voice/calls', 'GET /voice/calls', 'GET /voice/calls/{id}/events', 'POST /voice/calls/{id}/utterance',
  'POST /voice/calls/{id}/hangup'
];

module.exports = async function run() {
  const s = suite('Hợp đồng API');
  const app = createApp({ fetchImpl: makeServer() });
  await sleep(150);

  /* Danh sách: dùng bộ lọc phía máy chủ thay vì lọc cục bộ */
  app.click({ filter: 'queued' }); await sleep(200);
  s.assert('bộ lọc "Chờ tiếp nhận" gửi owner_type=queue&status=active',
    app.callsMatching('/conversations\\?').some(c => c.url.includes('owner_type=queue') && c.url.includes('status=active')));
  app.click({ filter: 'mine' }); await sleep(200);
  s.assert('bộ lọc "Của tôi" gửi staff_id', app.callsMatching('/conversations\\?').some(c => c.url.includes('staff_id=sale-01')));
  app.click({ filter: 'all' }); await sleep(200);

  /* Phân trang theo before_id */
  const app2 = createApp({ fetchImpl: makeServer({ conversations: Array.from({ length: 60 }, (_, i) => ({
    id: 'c-' + i, channel: 'hotline', call_date: '2026-11-22', status: 'active', owner_type: 'agent',
    assigned_staff_id: null, version: 1, created_at: '2026-11-22T00:00:00Z', updated_at: '2026-11-22T00:00:00Z',
    identity_status: 'unresolved', customer_ref: null, handoff_status: 'none', handoff_id: null, last_message: null })) }) });
  await sleep(200);
  s.assert('trang đầu dùng limit=50', app2.callsMatching('/conversations\\?').some(c => c.url.includes('limit=50')));
  s.check('hiện nút Tải thêm khi còn dữ liệu', app2, ['Tải thêm']);
  app2.click({ appAction: 'load-more' }); await sleep(250);
  s.assert('Tải thêm dùng before_id', app2.callsMatching('before_id=').length === 1);
  s.assert('danh sách nối thêm trang sau', app2.html().includes('c-55') || app2.html().includes('60 phiên đã tải'));
  app2.restore();

  /* Tin nhắn: cursor after_sequence */
  app.click({ conversation: '8f3a91c4-0000-4000-8000-000000000001' }); await sleep(200);
  s.assert('tải lịch sử bằng after_sequence + limit=100',
    app.callsMatching('/messages\\?').some(c => c.url.includes('after_sequence=0') && c.url.includes('limit=100')));
  s.assert('SSE mở đúng endpoint events', app.sse.some(x => /\/conversations\/.*\/events$/.test(x.url)));

  /* Body đúng schema */
  app.nav('/chat'); await sleep(200);
  s.assert('/chat có ô chọn ngày gọi/nhắn với mặc định ngày BTC 2026-10-15',
    app.html().includes('id="cx-date"') && app.html().includes('value="2026-10-15"'));
  app.change({ appChange: 'cx-channel', __value: 'chat_fanpage' }); await sleep(80);
  app.click({ appAction: 'cx-open' }); await sleep(250);
  const created = app.callsMatching('/conversations$').find(c => c.method === 'POST');
  s.assert('chat gửi kênh đã chọn (Facebook)', created && created.body.channel === 'chat_fanpage');
  s.assert('chat mặc định gửi ngày BTC 2026-10-15', created && created.body.call_date === '2026-10-15');
  s.assert('POST /conversations body = {channel, call_date, identifiers}',
    created && typeof created.body.channel === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(created.body.call_date) && typeof created.body.identifiers === 'object');
  s.assert('channel là enum backend chấp nhận',
    created && ['chat_fanpage', 'zalo_oa', 'hotline'].includes(created.body.channel));
  app.setField('#cx-input', 'Xin chào shop');
  app.click({ appAction: 'cx-send' }); await sleep(250);
  const sent = app.callsMatching('/messages$').find(c => c.method === 'POST');
  s.assert('POST message body = {client_message_id, content}',
    sent && typeof sent.body.client_message_id === 'string' && sent.body.content === 'Xin chào shop');
  s.assert('client_message_id không chứa khoảng trắng', sent && !/\s/.test(sent.body.client_message_id));

  /* Định danh: số điện thoại phải vào khoá phone để CRM tra đúng, kể cả trên kênh Zalo */
  const zalo = createApp({ fetchImpl: makeServer() });
  await sleep(150);
  zalo.nav('/chat'); await sleep(150);
  zalo.change({ appChange: 'cx-channel', __value: 'zalo_oa' }); await sleep(80);
  zalo.input({ appInput: 'cx-ident', __value: '0900000001' });
  zalo.click({ appAction: 'cx-open' }); await sleep(250);
  const zcreate = zalo.callsMatching('/conversations$').find(c => c.method === 'POST');
  s.assert('nhập số điện thoại trên kênh Zalo → gửi identifiers.phone',
    zcreate && zcreate.body.identifiers.phone === '0900000001' && !zcreate.body.identifiers.zalo_id);
  zalo.restore();
  const zid = createApp({ fetchImpl: makeServer() });
  await sleep(150);
  zid.nav('/chat'); await sleep(150);
  zid.change({ appChange: 'cx-channel', __value: 'zalo_oa' }); await sleep(80);
  zid.input({ appInput: 'cx-ident', __value: 'zalo_demo_contract' });
  zid.click({ appAction: 'cx-open' }); await sleep(250);
  const zidCreate = zid.callsMatching('/conversations$').find(c => c.method === 'POST');
  s.assert('nhập Zalo ID → gửi identifiers.zalo_id', zidCreate && zidCreate.body.identifiers.zalo_id === 'zalo_demo_contract');
  zid.restore();

  /* SSE phải đăng ký đúng tên sự kiện của chat/store.py */
  const sse = createApp({ fetchImpl: makeServer() });
  await sleep(150);
  sse.click({ conversation: '8f3a91c4-0000-4000-8000-000000000001' }); await sleep(250);
  const types = sse.sse.find(stream => /\/conversations\/[^/]+\/events/.test(stream.url))?.types() || [];
  const required = ['message.created', 'message.processed', 'conversation.closed', 'handoff.queued', 'handoff.accepted', 'handoff.unknown'];
  s.assert('đăng ký đủ tên sự kiện SSE thật (' + types.length + ' loại)', required.every(x => types.includes(x)),
    'thiếu: ' + required.filter(x => !types.includes(x)).join(', '));
  sse.restore();

  /* Endpoint deprecated không được dùng */
  s.assert('không gọi /perception/audio (alias deprecated)', !app.called('POST', '/perception/audio'));
  s.assert('không gọi POST /agent/message', !app.called('POST', '/agent/message'));
  s.assert('không gọi POST /improvement/c5-demo', !app.called('POST', '/c5-demo'));

  /* Mọi request đều nằm trong danh sách endpoint của backend */
  const known = [
    /^\/conversations$/, /^\/conversations\?/, /^\/conversations\/[^/]+$/, /^\/conversations\/[^/]+\/messages/,
    /^\/conversations\/[^/]+\/close$/, /^\/conversations\/[^/]+\/events/, /^\/staff\/conversations\/[^/]+\/context$/,
    /^\/staff\/conversations\/[^/]+\/messages$/, /^\/staff\/handoffs(\?|$)/, /^\/staff\/handoffs\/[^/]+$/,
    /^\/staff\/handoffs\/[^/]+\/accept$/, /^\/audio\/recordings$/, /^\/improvement\/(status|proposals)/,
    /^\/policy\/documents(\?|$)/, /^\/policy\/documents\/[^/]+$/,
    /^\/policy\/documents\/[^/]+\/chunks/, /^\/policy\/chunks\/[^/]+$/,
    /^\/staff\/callbacks(?:\?|$)/, /^\/voice\/calls$/,
    /^\/staff\/address-requests(?:\?|$)/, /^\/staff\/address-requests\/[^/]+\/decision$/,
    /^\/voice\/calls\/call-[0-9a-f]{12}(?:\/(utterance|hangup))?$/
  ];
  const unknown = app.calls.map(c => c.url.replace(/^https?:\/\/[^/]+/, '')).filter(u => !known.some(re => re.test(u)));
  s.assert('không gọi endpoint lạ' + (unknown.length ? ' (' + unknown.slice(0, 3).join(', ') + ')' : ''), unknown.length === 0);
  const queue = createApp({ fetchImpl: makeServer(), pathname: '/workspace/queue' });
  await sleep(150);
  const queueStream = queue.sse.find(x => x.url.endsWith('/staff/handoff-events'));
  const queueReads = queue.callsMatching('/staff/handoffs\\?').length;
  queue.emitSse('handoff.changed', {}, '91');
  await sleep(250);
  s.assert('hàng đợi tự tải lại sau sự kiện bàn giao', !!queueStream &&
    queue.callsMatching('/staff/handoffs\\?').length === queueReads + 1);
  queue.restore();

  const addressRequests = [];
  const inbox = createApp({ fetchImpl: makeServer({ handoff: { status: 'accepted' }, addressRequests }) });
  await sleep(220);
  const badge = inbox.cache['#staff-queue-count'];
  s.assert('sidebar ẩn số khi hàng đợi trống', badge.hidden);
  addressRequests.push({ id: 'addr-1', order_id: 'OD600001' });
  inbox.emitSse('handoff.changed', {}, '92');
  await sleep(230);
  s.assert('yêu cầu đổi địa chỉ hiện số 1 ngay khi đang ở Hội thoại', badge.textContent === 1 && !badge.hidden);
  inbox.nav('/workspace/queue');
  inbox.click({ appAction: 'queue-status', value: 'accepted' });
  await sleep(230);
  s.assert('tab Đã tiếp nhận chỉ tính yêu cầu đổi địa chỉ đang chờ', badge.textContent === 1);
  addressRequests.pop();
  inbox.emitSse('handoff.changed', {}, '93');
  await sleep(230);
  s.assert('sidebar ẩn số sau khi yêu cầu đổi địa chỉ đã xử lý', badge.hidden);
  inbox.restore();
  s.assert('tổng số endpoint backend đã biết: ' + ENDPOINTS.length, ENDPOINTS.length === 27);

  /* /voice: body đúng schema của voice/app.py (CallInput, UtteranceInput: extra=forbid) */
  const voice = createApp({ fetchImpl: makeServer(), pathname: '/chat' });
  await sleep(150);
  voice.input({ appInput: 'cx-ident', __value: '0901234567' });
  voice.change({ appChange: 'cx-date', __value: '2026-10-20' }); await sleep(40);
  voice.click({ appAction: 'vc-call' }); await sleep(200);
  const vcreate = voice.callsMatching('/voice/calls$').find(c => c.method === 'POST');
  s.assert('POST /voice/calls body = {call_date, phone} với ngày đã chọn', vcreate && vcreate.body.call_date === '2026-10-20'
    && vcreate.body.phone === '0901234567' && Object.keys(vcreate.body).length === 2);
  const callId = voice.path().split('/').pop();
  s.assert('SSE mở đúng /voice/calls/{id}/events', voice.sse.some(x => x.url.endsWith('/voice/calls/' + callId + '/events')));
  voice.setField('#vc-input', 'cho chị hỏi giá');
  voice.click({ appAction: 'vc-say' }); await sleep(150);
  const said = voice.callsMatching('/utterance$').find(c => c.method === 'POST');
  s.assert('POST utterance body = {text}', said && said.body.text === 'cho chị hỏi giá' && Object.keys(said.body).length === 1);
  const vunknown = voice.calls.map(c => c.url.replace(/^https?:\/\/[^/]+/, '')).filter(u => !known.some(re => re.test(u)));
  s.assert('màn gọi không gọi endpoint lạ' + (vunknown.length ? ' (' + vunknown.join(', ') + ')' : ''), vunknown.length === 0);
  s.collectErrors(voice);
  voice.restore();

  s.collectErrors(app);
  app.restore();
  return s.report();
};

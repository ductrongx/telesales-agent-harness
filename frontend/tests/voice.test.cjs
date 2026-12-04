/* Cuộc gọi hotline realtime: softphone trên /chat và màn theo dõi /workspace/calls/:id,
   dựng từ sự kiện SSE của /voice/calls/{id}/events (đúng tên và trường của voice/events.py). */
const { createApp, suite, sleep } = require('./harness.cjs');
const { makeServer, CONV, HANDOFF } = require('./fixtures.cjs');

let nextId = 0;
const ev = (type, fields) => Object.assign({ id: ++nextId, type, ts: 1764000000000 + nextId }, fields);

module.exports = async function run() {
  const s = suite('Cuộc gọi hotline');

  /* ── Khách gọi từ /chat ── */
  const app = createApp({ fetchImpl: makeServer(), pathname: '/chat' });
  await sleep(150);
  s.check('/chat có nút Gọi hotline', app, ['Gọi hotline']);
  app.input({ appInput: 'cx-ident', __value: '0901234567' });
  app.click({ appAction: 'vc-call' }); await sleep(200);
  const callId = app.path().replace('/chat/call/', '');
  s.assert('gọi xong chuyển sang /chat/call/:id', /^call-[0-9a-f]{12}$/.test(callId), app.path());
  const stream = app.sse.find(x => x.url.includes('/voice/calls/' + callId + '/events'));
  s.assert('mở SSE của cuộc gọi', !!stream);
  const types = stream ? stream.types() : [];
  const needed = ['call.state', 'brief.ready', 'transcript.partial', 'transcript.final', 'turn.commit', 'agent.sentence',
    'tool.call', 'barge_in', 'guard.alert', 'copilot.suggestion', 'latency.turn', 'handoff'];
  s.assert('đăng ký đủ loại sự kiện voice', needed.every(t => types.includes(t)),
    'thiếu: ' + needed.filter(t => !types.includes(t)).join(', '));
  s.check('softphone hiện khi đang kết nối', app, ['Cúp máy', 'Nói bằng chữ', 'Micro', 'File kịch bản']);

  const shell = app.cache['#app'].innerHTML;
  const open = callId + '-open', t1 = callId + '-t1';
  app.emitSse('call.state', ev('call.state', { state: 'greeting' }));
  app.emitSse('agent.sentence', ev('agent.sentence', { turn_id: open, seq: 1, speaker: 'bot', kind: 'content', text: 'Dạ em chào chị Hoa ạ.' }));
  app.emitSse('call.state', ev('call.state', { state: 'listening' }));
  s.assert('sự kiện chỉ vẽ lại vùng phụ đề, không dựng lại cả trang', app.cache['#app'].innerHTML === shell);
  s.assert('phụ đề có lời chào của tổng đài', app.region('vc-transcript').includes('Dạ em chào chị Hoa ạ.'));
  s.assert('trạng thái cập nhật: Đang nghe', app.region('vc-status').includes('Đang nghe'));

  app.setField('#vc-input', 'máy lọc này giá bao nhiêu');
  app.click({ appAction: 'vc-say' }); await sleep(150);
  s.assert('gửi lời nói dạng chữ', app.callsMatching('/voice/calls/' + callId + '/utterance$').length === 1);
  app.emitSse('transcript.partial', ev('transcript.partial', { turn_id: t1, speaker: 'customer', text: 'máy lọc này' }));
  s.assert('partial hiện màu xám (đang nghe)', app.region('vc-transcript').includes('vc-partial'));
  app.emitSse('transcript.final', ev('transcript.final', { turn_id: t1, speaker: 'customer', text: 'máy lọc này giá bao nhiêu' }));
  s.assert('final thay partial', !app.region('vc-transcript').includes('vc-partial') && app.region('vc-transcript').includes('máy lọc này giá bao nhiêu'));
  app.emitSse('agent.sentence', ev('agent.sentence', { turn_id: t1, seq: 1, speaker: 'bot', kind: 'filler', text: 'Dạ chị chờ em một chút nhé.' }));
  app.emitSse('agent.sentence', ev('agent.sentence', { turn_id: t1, seq: 2, speaker: 'bot', kind: 'content', text: 'Dạ máy này có ba chế độ.' }));
  s.assert('câu đệm có nhãn', app.region('vc-transcript').includes('Câu đệm'));
  app.emitSse('barge_in', ev('barge_in', { turn_id: t1, heard: 'Dạ máy này', unheard: 'có ba chế độ.', class: 'interrupt' }));
  s.assert('vạch chen lời ghi phần đã nghe / chưa nghe', app.region('vc-transcript').includes('Khách chen lời')
    && app.region('vc-transcript').includes('<s>có ba chế độ.</s>'));
  app.emitSse('barge_in', ev('barge_in', { turn_id: t1, heard: '', unheard: '', class: 'echo' }));
  s.assert('tiếng vọng không vẽ vạch chen lời', (app.region('vc-transcript').match(/Khách chen lời/g) || []).length === 1);
  app.emitSse('agent.audio_error', ev('agent.audio_error', {turn_id:t1, seq:2, text:'Dạ máy này có ba chế độ.', started:true}));
  app.emitSse('agent.audio_error', ev('agent.audio_error', {turn_id:t1, seq:3, text:'Giá là bốn triệu đồng.', started:false}));
  app.emitSse('turn.queued', ev('turn.queued', {}));
  const recovery=app.region('vc-transcript');
  s.assert('TTS lỗi vẫn hiện đủ lời đáp và không nhân đôi câu đã phát', recovery.includes('Âm thanh gián đoạn')
    && recovery.includes('Giá là bốn triệu đồng.') && (recovery.match(/Dạ máy này có ba chế độ\./g)||[]).length===1);
  s.assert('hiện xác nhận khi khách bổ sung ý', recovery.includes('Đã nhận ý bổ sung'));

  /* Sự kiện lặp lại khi nối lại SSE không bị vẽ hai lần */
  app.emitSse('agent.sentence', { id: 2, type: 'agent.sentence', turn_id: open, seq: 1, speaker: 'bot', kind: 'content', text: 'Dạ em chào chị Hoa ạ.' });
  s.assert('bỏ sự kiện đã nhận (id cũ)', (app.region('vc-transcript').match(/Dạ em chào chị Hoa/g) || []).length === 1);

  app.click({ appAction: 'vc-hangup' }); await sleep(150);
  s.assert('cúp máy gọi hangup', app.callsMatching('/voice/calls/' + callId + '/hangup$').length === 1);
  s.assert('cúp máy thì đóng SSE', stream && stream.closed);
  s.assert('cúp máy quay về /chat', app.path() === '/chat', app.path());
  s.check('cúp máy: khung ban đầu, không còn khung cuộc gọi', app, ['Gọi hotline', 'Trung tâm hỗ trợ'], ['Cúp máy', 'Nói bằng chữ', 'Mã cuộc gọi']);
  s.collectErrors(app);
  app.restore();

  /* Tổng đài kết thúc cuộc gọi: màn cuộc gọi ở lại để xem phụ đề, có nút về trang chat */
  const remote = createApp({ fetchImpl: makeServer(), pathname: '/chat' });
  await sleep(120);
  remote.click({ appAction: 'vc-call' }); await sleep(200);
  remote.emitSse('call.state', ev('call.state', { state: 'ended' }));
  s.assert('tổng đài kết thúc: trạng thái Đã kết thúc', remote.html().includes('Đã kết thúc'));
  s.check('tổng đài kết thúc: có nút Về trang chat', remote, ['Về trang chat'], ['Cúp máy']);
  remote.click({ appAction: 'vc-back' }); await sleep(100);
  s.assert('Về trang chat → khung ban đầu', remote.path() === '/chat');
  s.collectErrors(remote);
  remote.restore();

  /* ── Nhân viên theo dõi /workspace/calls ── */
  const callbacks = [{id:'voice-callback', conversation_id:'c-call-0', status:'scheduled',
    callback_at:'2026-11-29T09:00'}];
  const server = makeServer({callbacks});
  await server('http://127.0.0.1:8000/voice/calls', {}, { method: 'POST', body: { call_date: '2026-11-24', phone: '0901234567' } });
  const staff = createApp({ fetchImpl: server, pathname: '/workspace/calls' });
  await sleep(200);
  s.check('danh sách cuộc gọi đang diễn ra', staff, ['Đang diễn ra', 'call-aaaaaaaaaaa1', '*******567'], ['0901234567']);
  await server('http://127.0.0.1:8000/voice/calls', {}, { method: 'POST', body: { call_date: '2026-11-24' } });
  await sleep(4100);
  s.check('cuộc gọi đến sau tự xuất hiện trong danh sách', staff, ['call-aaaaaaaaaaa1', 'call-aaaaaaaaaaa2']);
  staff.nav('/workspace/calls/call-aaaaaaaaaaa1'); await sleep(150);
  s.check('màn chi tiết cuộc gọi', staff, ['Transcript', 'TÓM TẮT CUỘC GỌI', 'Gửi lời khách'], ['Độ trễ từng lượt']);
  s.assert('menu Cuộc gọi vẫn sáng ở trang chi tiết', staff.html().includes('aria-current="page"><svg') && /navlink active[^>]*data-nav="\/workspace\/calls"/.test(staff.html()));
  const sid = 'call-aaaaaaaaaaa1';
  staff.emitSse('brief.ready', ev('brief.ready', { latency_ms: 820, brief: { identity: { status: 'resolved', customer_ref: 'KH-07' },
    memory: { status: 'available', data: { profile: { data: { room_area_m2: { value: 25 } } }, episodic: { items: [{ summary: 'Hỏi máy lọc AirPure X' }] } } }, handoff: null } }));
  s.assert('tóm tắt cuộc gọi không lộ mã khách', !staff.region('vc-brief').includes('820 ms') && !staff.region('vc-brief').includes('KH-07')
    && staff.region('vc-brief').includes('25 m²') && staff.region('vc-brief').includes('Hỏi máy lọc AirPure X'));
  staff.emitSse('agent.sentence', ev('agent.sentence', { turn_id: sid + '-open', seq: 1, speaker: 'bot', kind: 'content', text: 'Dạ em chào chị, hôm qua chị hỏi máy lọc AirPure X ạ.' }));
  s.assert('câu mở đầu tiếp nối hiện trên màn nhân viên', staff.region('vc-transcript').includes('hôm qua chị hỏi máy lọc AirPure X'));
  s.assert('chi tiết cuộc gọi đọc lịch theo mã hội thoại',
    staff.region('staff-next-callback').includes('29/11/2026'));
  callbacks[0].callback_at='2026-11-30T09:00';
  staff.emitSse('callback.updated', {id:'other', conversation_id:'c-other'}, 41);
  await sleep(30);
  s.assert('bỏ qua lịch của hội thoại khác', staff.region('staff-next-callback').includes('29/11/2026'));
  staff.emitSse('callback.updated', {id:'voice-callback', conversation_id:'c-call-0'}, 42);
  await sleep(60);
  s.assert('SSE cập nhật lịch mà vẫn giữ transcript',
    staff.region('staff-next-callback').includes('30/11/2026') &&
    staff.region('vc-transcript').includes('hôm qua chị hỏi máy lọc AirPure X'));
  staff.emitSse('tool.call', ev('tool.call', { turn_id: sid + '-t1', name: 'pricing.get_quote', status: 'planned' }));
  staff.emitSse('guard.alert', ev('guard.alert', { turn_id: sid + '-s1', speaker: 'staff', source: 'voice', rule: 'Giá sai', expected: '4.890.000 ₫' }));
  staff.emitSse('copilot.suggestion', ev('copilot.suggestion', { turn_id: sid + '-s1', text: 'Đính chính giá AirPure X với khách.' }));
  s.assert('cảnh báo giữ giá đối chiếu, ẩn tên kỹ thuật', !staff.region('vc-side').includes('pricing.get_quote') && staff.region('vc-side').includes('4.890.000 ₫'));
  s.assert('ẩn danh sách gợi ý thoại cũ, kể cả sự kiện đã nhận',
    !staff.region('vc-side').includes('Đính chính giá AirPure X với khách.'));
  const lat = [[1, 310, 740, 1620], [2, 290, 1180, 1180], [3, 330, 2600, 2600]];
  for (const [n, endpoint, ttfa, content] of lat) {
    staff.emitSse('turn.commit', ev('turn.commit', { turn_id: sid + '-t' + n, endpoint_ms: endpoint }));
    staff.emitSse('latency.turn', ev('latency.turn', { turn_id: sid + '-t' + n, ttfa_ms: ttfa, ttfa_content_ms: content,
      voice: { harness_first_sentence_ms: 330, first_sentence_kind: n === 1 ? 'filler' : 'content', tts_first_chunk_ms: 520, first_audio_sent_ms: ttfa } }));
  }
  const table = staff.region('vc-latency');
  s.assert('waterfall có từng lượt', ['#1', '#2', '#3', '310 ms', '1.620 ms', '(đệm)'].every(x => table.includes(x)), table.slice(0, 300));
  s.assert('p50 / p95 của TTFA', table.includes('p50 1.180 ms') && table.includes('p95 2.600 ms'));
  s.assert('p95 vượt 2,5 s được tô cảnh báo', /ops-tag amber[^<]*>p95 2\.600 ms/.test(table));
  staff.setField('#vc-input', 'giá bao nhiêu');
  staff.click({ appAction: 'vc-say' }); await sleep(120);
  s.assert('nhân viên gửi lời khách để thử kịch bản', staff.callsMatching('/voice/calls/' + sid + '/utterance$').length === 1);
  staff.nav('/workspace'); await sleep(80);
  s.assert('rời màn cuộc gọi thì đóng SSE', staff.sse.filter(x => x.url.includes('/voice/')).every(x => x.closed));
  s.collectErrors(staff);
  staff.restore();

  /* ── Gọi bằng âm thanh: micro + WebRTC, đổi sang file kịch bản ── */
  const audioServer = makeServer({ audioReady: true });
  const talk = createApp({ fetchImpl: audioServer, pathname: '/chat' });
  await sleep(120);
  talk.click({ appAction: 'vc-call' }); await sleep(300);
  const aid = talk.path().replace('/chat/call/', '');
  const peer = talk.media.peers[0];
  s.assert('WebRTC kết nối trước khi yêu cầu quyền micro', !!peer.remoteDescription && talk.media.getUserMedia.length === 0);
  talk.click({ appAction: 'vc-mic' }); await sleep(100);
  s.assert('xin micro chỉ khử vọng (khử ồn và tự chỉnh âm lượng của trình duyệt làm STT nghe sai)', talk.media.getUserMedia.length === 1
    && talk.media.getUserMedia[0].audio.echoCancellation === true && talk.media.getUserMedia[0].audio.noiseSuppression === false
    && talk.media.getUserMedia[0].audio.autoGainControl === false);
  s.assert('một RTCPeerConnection, gửi một track + kênh dữ liệu', !!peer && peer.tracks.length === 1 && peer.channels.length === 1);
  const offerCalls = talk.callsMatching('/voice/calls/' + aid + '/offer$');
  s.assert('gửi SDP offer lên /offer', offerCalls.length === 1 && offerCalls[0].body.type === 'offer');
  s.assert('nhận answer và đặt remote description', peer.remoteDescription && peer.remoteDescription.type === 'answer');
  const source = talk.region('vc-source');
  s.assert('nút Micro và File kịch bản bật, trạng thái đang nghe micro', !/disabled/.test(source.replace(/<input[^>]*>/, ''))
    && source.includes('Đang nghe micro'), source);
  const ctx = talk.media.contexts[0];
  s.assert('micro nối vào track gửi đi', ctx.sources.some(n => n.stream && n.connected.length === 1));
  talk.click({ appAction: 'vc-file' });
  talk.input({ __id: 'vc-file', __files: [{ name: 'cuoc1.wav', arrayBuffer: async () => new ArrayBuffer(16) }], __value: 'x' }); await sleep(100);
  const filePlayer = ctx.sources.find(n => 'buffer' in n);
  s.assert('file kịch bản được giải mã và phát vào track gửi đi', filePlayer && filePlayer.started && filePlayer.connected.length === 1);
  s.assert('micro ngắt khi đang phát file', ctx.sources.find(n => n.stream).connected.length === 0
    && talk.region('vc-source').includes('Đang phát: cuoc1.wav'));
  filePlayer.onended(); await sleep(50);
  s.assert('phát xong file thì quay lại micro', talk.region('vc-source').includes('Đang nghe micro'));
  const outTrack = peer.tracks[0];
  s.assert('có nút Tắt mic khi đang kết nối, mic đang bật', talk.region('vc-source').includes('Tắt mic') && outTrack.enabled === true);
  talk.click({ appAction: 'vc-mute' }); await sleep(50);
  s.assert('Tắt mic: track gửi đi ngừng phát, nút thành Bật mic', outTrack.enabled === false
    && talk.region('vc-source').includes('Bật mic') && talk.region('vc-source').includes('Mic đang tắt'), talk.region('vc-source'));
  s.assert('tắt mic vẫn giữ kết nối', peer.connectionState !== 'closed' && ctx.state !== 'closed');
  talk.click({ appAction: 'vc-mic' }); await sleep(50);
  s.assert('đổi nguồn âm khi đang tắt mic thì vẫn tắt', outTrack.enabled === false);
  talk.click({ appAction: 'vc-mute' }); await sleep(50);
  s.assert('Bật mic: track gửi đi phát lại', outTrack.enabled === true && talk.region('vc-source').includes('Tắt mic')
    && talk.region('vc-source').includes('Đang nghe micro'));
  talk.click({ appAction: 'vc-mute' }); await sleep(50);
  talk.click({ appAction: 'vc-hangup' }); await sleep(120);
  s.assert('cúp máy đóng kết nối âm thanh và nhả micro', peer.connectionState === 'closed' && ctx.state === 'closed');
  s.assert('cúp máy khi đang tắt mic: về khung ban đầu, lần gọi sau mic bật lại',
    talk.path() === '/chat');
  talk.click({ appAction: 'vc-call' }); await sleep(300);
  s.assert('cuộc gọi mới bắt đầu với mic bật', talk.media.peers.length === 2 && talk.media.peers[1].tracks[0].enabled === true
    && talk.region('vc-source').includes('Tắt mic'));
  talk.click({ appAction: 'vc-hangup' }); await sleep(120);
  s.collectErrors(talk);
  talk.restore();

  const noMic = createApp({ fetchImpl: makeServer({ audioReady: true }), pathname: '/chat' });
  await sleep(120);
  noMic.globals.navigator.mediaDevices.getUserMedia = async () => { throw new Error('NotAllowedError'); };
  noMic.click({ appAction: 'vc-call' }); await sleep(300);
  noMic.click({ appAction: 'vc-mic' }); await sleep(80);
  s.assert('từ chối micro giữ kết nối âm thanh và báo cách thử lại', noMic.media.peers.length === 1
    && noMic.media.peers[0].connectionState === 'connected'
    && noMic.region('vc-source').includes('Không mở được micro'));
  s.collectErrors(noMic);
  noMic.restore();

  const reloadServer = makeServer({ audioReady: true });
  await reloadServer('http://127.0.0.1:8000/voice/calls', {}, { method: 'POST', body: { call_date: '2026-10-16' } });
  const reloaded = createApp({ fetchImpl: reloadServer, pathname: '/chat/call/call-aaaaaaaaaaa1' });
  await sleep(300);
  s.assert('tải lại cuộc gọi đang mở khôi phục kết nối âm thanh',
    reloaded.media.peers.length === 1 && reloaded.media.peers[0].connectionState === 'connected');
  s.collectErrors(reloaded);
  reloaded.restore();

  const refused = createApp({ fetchImpl: async (url, init) => {
    if (/\/voice\/calls$/.test(url) && (init && init.method) === 'POST') {
      return { ok: true, status: 201, json: async () => ({ call: { call_id: 'call-000000000001', state: 'connecting', phone: null, turns: 0 }, audio_ready: true }) };
    }
    return { ok: false, status: 503, json: async () => ({ error: { code: 'offer_failed', message: 'x' } }) };
  }, pathname: '/chat' });
  await sleep(120);
  refused.click({ appAction: 'vc-call' }); await sleep(300);
  s.assert('offer bị từ chối: báo lỗi âm thanh, không vỡ trang', refused.region('vc-source').includes('Không thiết lập được kết nối âm thanh'));
  s.collectErrors(refused);
  refused.restore();

  /* ── Nhân viên nhận cuộc gọi, gõ, copilot cảnh báo, nói bằng micro ── */
  const staffServer = makeServer({ audioReady: true });
  await staffServer('http://127.0.0.1:8000/voice/calls', {}, { method: 'POST', body: { call_date: '2026-11-24', phone: '0901234567' } });
  const desk = createApp({ fetchImpl: staffServer, pathname: '/workspace/calls/call-aaaaaaaaaaa1' });
  await sleep(200);
  const did = 'call-aaaaaaaaaaa1';
  s.assert('bot đang trả lời: chưa có nút Nhận cuộc gọi', !desk.region('vc-staff').includes('Nhận cuộc gọi'));
  desk.emitSse('call.state', ev('call.state', { state: 'handoff_pending' }));
  s.assert('bot chuyển máy: hiện nút Nhận cuộc gọi', desk.region('vc-staff').includes('Nhận cuộc gọi'));
  desk.click({ appAction: 'vc-takeover' }); await sleep(120);
  const takeover = desk.callsMatching('/voice/calls/' + did + '/takeover$');
  s.assert('nhận cuộc gọi gửi staff_id', takeover.length === 1 && takeover[0].body.staff_id === 'sale-01');
  desk.emitSse('call.state', ev('call.state', { state: 'staff_active', staff_id: 'sale-01' }));
  s.assert('nhận xong: có ô gõ và nút nói bằng micro', desk.region('vc-staff').includes('vc-staff-input')
    && desk.region('vc-staff').includes('Nói bằng micro'));
  desk.setField('#vc-staff-input', 'Dạ máy AirPure X giá 3.500.000đ ạ');
  desk.input({ __id: 'vc-staff-input', __value: 'Dạ máy AirPure X giá 3.500.000đ ạ' });
  desk.click({ appAction: 'vc-staff-say' }); await sleep(120);
  s.assert('giá sai: giữ lại, nêu giá đúng, có Vẫn gửi / Sửa', desk.region('vc-guard').includes('4.890.000') && desk.region('vc-guard').includes('Vẫn gửi')
    && desk.region('vc-guard').includes('Sửa') && desk.region('vc-staff').includes('xem trong Copilot'));
  desk.click({ appAction: 'vc-staff-force' }); await sleep(120);
  const says = desk.callsMatching('/voice/calls/' + did + '/staff/say$');
  s.assert('Vẫn gửi: gửi lại cùng chữ với force', says.length === 2 && says[1].body.force === true && says[1].body.text.includes('3.500.000'));
  s.assert('gửi xong: hết khung cảnh báo', !desk.region('vc-staff').includes('Vẫn gửi') && !desk.region('vc-guard').includes('Vẫn gửi'));
  desk.emitSse('guard.alert', ev('guard.alert', { turn_id: did + '-s1', speaker: 'staff', rule: 'Con số 3.500.000 ₫ không khớp', expected: '4.890.000 ₫' }));
  s.assert('lời gõ demo chỉ cảnh báo ở bộ nhập thử', !desk.region('vc-side').includes('4.890.000 ₫'));
  desk.emitSse('guard.alert', ev('guard.alert', { turn_id: did + '-s2', speaker: 'staff', source: 'voice', product_name: 'Máy lọc không khí AirPure X', rule: 'Con số 3.500.000 ₫ không khớp', expected: '4.890.000 ₫' }));
  s.assert('cảnh báo copilot nằm ở cột phải kèm rõ tên sản phẩm', desk.region('vc-side').includes('4.890.000 ₫')
    && desk.region('vc-side').includes('Máy lọc không khí AirPure X')
    && desk.region('vc-side').includes('Kiểm tra giá vừa nói'));
  desk.emitSse('guard.alert', ev('guard.alert', { turn_id: did + '-c2', speaker: 'customer', source: 'voice', product_name: 'Giày chạy bộ RunLite 2 Pro', rule: 'Con số 2.000.000 ₫ không khớp dữ liệu của hệ thống', expected: '1.521.000 ₫' }));
  s.assert('cảnh báo khách nêu giá lệch hiện rõ tên sản phẩm và giá hệ thống', desk.region('vc-side').includes('Khách nêu giá lệch hệ thống')
    && desk.region('vc-side').includes('Giày chạy bộ RunLite 2 Pro')
    && desk.region('vc-side').includes('Giá đúng trên hệ thống:')
    && desk.region('vc-side').includes('1.521.000 ₫'));
  desk.emitSse('brief.ready', ev('brief.ready', {
    brief: {
      identity: { status: 'resolved' },
      memory: { status: 'available', data: { profile: { data: {
        product_advised: { value: 'SKU-AP-AIRPURE-X', product_name: 'Máy lọc không khí AirPure X' },
      } } } },
    },
  }));
  s.assert('Call Brief hiển thị tên sản phẩm thay vì SKU ẩn', desk.region('vc-brief').includes('Máy lọc không khí AirPure X')
    && !desk.region('vc-brief').includes('Sản phẩm chưa có tên hiển thị'));
  desk.emitSse('copilot.suggestion', ev('copilot.suggestion', { turn_id: did + '-takeover', kind: 'opening', text: 'Dạ em chào chị Hoa, em xin phép tiếp nối tư vấn mẫu Máy lọc không khí AirPure X ạ.' }));
  s.assert('copilot hiển thị gợi ý mở đầu tiếp nối', desk.region('vc-side').includes('Gợi ý mở đầu tiếp nối')
    && desk.region('vc-side').includes('tiếp nối tư vấn mẫu Máy lọc không khí AirPure X'));
  desk.emitSse('handoff', ev('handoff', {
    handoff_id: 'h-1',
    reason: 'khach_yeu_cau_gap_nguoi',
    handoff: { id: 'h-1', status: 'queued', brief_snapshot: {
      escalation_reason: 'khach_yeu_cau_gap_nguoi',
      conversation_summary: 'Khách hỏi độ bền pin và xin gặp nhân viên.',
      next_action: 'Nhân viên hỗ trợ tiếp cho khách.',
      facts_confirmed: { product_advised: 'SKU-AP-AIRPURE-X', room_area_m2: 25 },
    } }
  }));
  s.assert('hiện lý do bàn giao và Handoff Brief khi chuyển nhân viên',
    desk.region('vc-side').includes('Khách yêu cầu gặp nhân viên') && !desk.region('vc-side').includes('Chưa xác định')
    && desk.region('vc-brief').includes('HANDOFF BRIEF') && desk.region('vc-brief').includes('Khách hỏi độ bền pin')
    && !desk.region('vc-brief').includes('Sản phẩm chưa có tên hiển thị'));
  /* Mô phỏng trình duyệt thật không có #vc-latency trong DOM chi tiết cuộc gọi: mỗi lần nói không được render lại cả trang làm nhảy cuộn về đầu */
  const origQuery = desk.globals.document.querySelector;
  desk.globals.document.querySelector = (sel) => sel === '#vc-latency' ? null : origQuery(sel);
  const beforeSpeakHtml = desk.cache['#app'].innerHTML;
  desk.emitSse('transcript.partial', ev('transcript.partial', { turn_id: did + '-s3', speaker: 'staff', text: 'Dạ mẫu này' }));
  desk.emitSse('transcript.final', ev('transcript.final', { turn_id: did + '-s2', speaker: 'staff', text: 'Dạ em nghe ạ' }));
  s.assert('nhân viên nói không dựng lại cả trang gây nhảy về đầu trang', desk.cache['#app'].innerHTML === beforeSpeakHtml);
  desk.globals.document.querySelector = origQuery;
  s.assert('lời nhân viên hiện trong transcript', desk.region('vc-transcript').includes('Nhân viên') && desk.region('vc-transcript').includes('Dạ em nghe ạ'));
  desk.click({ appAction: 'vc-staff-mic' }); await sleep(200);
  s.assert('nói bằng micro: xin micro, gửi offer của nhân viên', desk.media.getUserMedia.length === 1
    && desk.callsMatching('/voice/calls/' + did + '/staff/offer$').length === 1 && desk.region('vc-staff').includes('Tắt micro'));
  desk.click({ appAction: 'vc-staff-mic' }); await sleep(80);
  s.assert('tắt tiếng micro mà vẫn giữ kết nối để nghe khách', desk.media.peers[0].connectionState === 'connected'
    && !desk.media.peers[0].tracks[0].enabled && desk.region('vc-staff').includes('Bật micro'));
  desk.click({ appAction: 'vc-staff-mic' }); await sleep(80);
  s.assert('bật lại micro trên cùng kết nối', desk.media.peers.length === 1
    && desk.media.peers[0].tracks[0].enabled && desk.region('vc-staff').includes('Tắt micro'));
  desk.click({ appAction: 'vc-hangup' }); await sleep(120);
  s.assert('cúp máy bên trang telesale giữ nguyên ở màn cuộc gọi, không nhảy sang /chat',
    desk.path() === '/workspace/calls/' + did && desk.region('vc-status').includes('Đã kết thúc'));
  desk.click({ nav: '/workspace/calls' }); await sleep(120);
  const stop = desk.callsMatching('/voice/calls/' + did + '/staff/offer$').find(req => req.method === 'DELETE');
  s.assert('rời/cúp cuộc gọi: giải phóng đúng kết nối hai phía', stop?.body.pc_id === 'staff-pc-1'
    && desk.media.peers[0].connectionState === 'closed' && desk.media.peers[0].tracks[0].stopped);
  s.collectErrors(desk);
  desk.restore();

  const queued = makeServer({ voiceCalls: [{ call_id: did, conversation_id: CONV.id, state: 'handoff_pending' }] });
  const queueDesk = createApp({ fetchImpl: queued, pathname: '/workspace/queue' });
  await sleep(150);
  queueDesk.click({ appAction: 'accept', handoff: HANDOFF.id, cid: CONV.id }); await sleep(150);
  s.assert('nhận bàn giao hotline từ hàng đợi: mở màn hình thoại', queueDesk.path() === '/workspace/calls/' + did);
  s.collectErrors(queueDesk);
  queueDesk.restore();

  const other = createApp({ fetchImpl: makeServer(), pathname: '/workspace/calls/call-aaaaaaaaaaa1' });
  await sleep(150);
  other.emitSse('call.state', ev('call.state', { state: 'staff_active', staff_id: 'sale-77' }));
  s.assert('người khác đang giữ: không có ô gõ hoặc mã nhân viên', !other.region('vc-staff').includes('vc-staff-input')
    && other.region('vc-staff').includes('nhân viên khác') && !other.region('vc-staff').includes('sale-77'));
  s.collectErrors(other);
  other.restore();

  /* ── Lỗi khi gọi ── */
  const busy = createApp({ pathname: '/chat', fetchImpl: async () => ({ ok: false, status: 503, json: async () => ({ error: { code: 'voice_busy', message: 'x' } }) }) });
  await sleep(120);
  busy.click({ appAction: 'vc-call' }); await sleep(150);
  s.assert('tổng đài bận: ở lại /chat và báo lỗi', busy.path() === '/chat' && busy.html().includes('quá nhiều cuộc gọi'));
  s.collectErrors(busy);
  busy.restore();

  /* ── Demo: chạy trọn không cần backend ── */
  const demo = createApp({ search: '?demo=1', pathname: '/chat', loadDemo: true });
  await sleep(100);
  demo.input({ appInput: 'cx-ident', __value: '0901234567' });
  demo.click({ appAction: 'vc-call' }); await sleep(1100);
  s.assert('demo: lời chào tiếp nối', demo.region('vc-transcript').includes('hôm qua chị hỏi máy lọc AirPure X'));
  demo.setField('#vc-input', 'máy này giá bao nhiêu');
  demo.click({ appAction: 'vc-say' }); await sleep(1800);
  s.assert('demo: câu đệm rồi câu trả lời', demo.region('vc-transcript').includes('Câu đệm') && demo.region('vc-transcript').includes('bốn triệu tám trăm'));
  s.assert('demo không gọi mạng', demo.calls.length === 0, demo.lastCalls(5).join(' | '));
  s.collectErrors(demo);
  demo.restore();

  return s.report();
};

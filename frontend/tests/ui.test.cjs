/* Kiểm thử giao diện: điều hướng, dữ liệu, trạng thái rỗng/lỗi, và các luồng nghiệp vụ. */
const { createApp, suite, sleep } = require('./harness.cjs');
const { makeServer, HANDOFF } = require('./fixtures.cjs');

module.exports = async function run() {
  const s = suite('UI');
  const app = createApp({ fetchImpl: makeServer() });
  await sleep(150);

  /* 1–5 · Màn hội thoại */
  s.check('/workspace · danh sách hội thoại', app, ['Danh sách hội thoại', 'Ngữ cảnh khách hàng', 'phiên đã tải']);
  s.assert('gọi GET /conversations khi khởi động', app.called('GET', '/conversations\\?'));
  app.click({ conversation: '8f3a91c4-0000-4000-8000-000000000001' }); await sleep(150);
  s.check('mở phiên · tin nhắn thật', app, ['Cho em hỏi giá máy lọc', 'Dạ em kiểm tra ngay']);
  s.check('ngữ cảnh · bàn giao (schema brief thật)', app, ['Thông tin bàn giao', 'Lý do bàn giao', 'Khách yêu cầu gặp nhân viên',
    'Yêu cầu chưa giải quyết', 'Bước tiếp theo', 'Ghi nhận bàn giao', 'Mốc dữ liệu của brief', 'Giá đã báo', '4.890.000 ₫', 'Tiếp nhận'], ['[object Object]', 'khach_yeu_cau_gap_nguoi', 'customer_asked']);
  s.assert('gọi staff_context khi mở phiên', app.called('GET', '/staff/conversations/.*/context'));

  const briefApp = createApp({ fetchImpl: makeServer({ handoff: { ...HANDOFF, brief_snapshot: {
    ...HANDOFF.brief_snapshot, facts_confirmed: {
      product_advised: 'SKU-AP-X', product_interest: HANDOFF.brief_snapshot.product_advised,
      price_quoted_vnd: '4890000', objection: { value: 'cho_xac_minh' }, size: null, color: ' — ',
      budget_vnd: 5000000, has_pet: false, variant_sku: 'SKU-AP-Y',
    },
  } } }) });
  await sleep(150);
  briefApp.click({ conversation: HANDOFF.conversation_id }); await sleep(150);
  s.check('bàn giao · giữ dữ kiện thật, bỏ giá sản phẩm trùng và dòng rỗng', briefApp,
    ['Thông tin đã xác nhận', 'Ngân sách: 5.000.000 ₫', 'Có thú cưng: Không', 'Biến thể: Máy lọc không khí AirPure Y'],
    ['Băn khoăn:', 'Kích cỡ:', 'Màu sắc:', 'Sản phẩm khách quan tâm:', 'Sản phẩm đã tư vấn:', 'Giá đã báo:']);
  s.assert('bàn giao · ẩn mục xác nhận khi không còn dữ kiện để hiển thị',
    !app.html().includes('Thông tin đã xác nhận'));
  briefApp.restore();

  /* 6–8 · Ba tab ngữ cảnh */
  app.click({ contextTab: 'profile' }); await sleep(40);
  s.check('ngữ cảnh · hồ sơ', app, ['Nguyễn A', 'Diện tích phòng', '25 m²', '5.000.000 ₫', 'Khách đã phủ nhận', 'Ngân sách cần xác nhận lại',
    'Sản phẩm khách quan tâm', 'Sản phẩm đã tư vấn', 'Máy lọc không khí AirPure Y', 'Máy lọc không khí AirPure X'], ['product interest', 'SKU-AP-Y', 'SKU-AP-X']);
  app.click({ contextTab: 'history' }); await sleep(40);
  s.check('ngữ cảnh · lịch sử giữ đúng tên theo từng báo giá, kể cả cùng giá', app,
    ['Giá đã báo', 'không phải giá hiện hành', 'Máy lọc không khí AirPure Y', 'Máy lọc không khí AirPure X', '5.200.000 ₫', 'Đã báo 2 lần', 'Sản phẩm chưa có tên hiển thị', 'Đơn hàng ORD-1', 'Biến thể SKU-1-A'],
    ['SKU-AP-Y', 'SKU-AP-X', 'SKU-UNKNOWN']);
  s.assert('ngữ cảnh · chỉ gộp khi khớp sản phẩm, giá và ngày',
    (app.html().match(/<b>Máy lọc không khí AirPure Y<\/b>/g)||[]).length===1 &&
    (app.html().match(/<b>Máy lọc không khí AirPure X<\/b>/g)||[]).length===1 &&
    app.html().includes('Đã báo 2 lần'));
  app.click({ contextTab: 'handoff' }); await sleep(40);
  s.check('quay lại tab bàn giao', app, ['Thông tin bàn giao']);

  /* 9–11 · Nhận phiên → trả lời */
  app.click({ appAction: 'accept', handoff: 'h-1', cid: '8f3a91c4-0000-4000-8000-000000000001' }); await sleep(250);
  s.assert('POST accept handoff', app.called('POST', '/staff/handoffs/h-1/accept'));
  s.check('sau khi nhận · chuyển về màn hội thoại', app, ['Ngữ cảnh khách hàng', 'Nhân viên xử lý']);
  const thread = app.cache['#conversation-body'];
  const card = app.cache['#conversation-card'];
  let cardHtml = card.innerHTML;
  Object.defineProperty(card, 'innerHTML', {
    get: () => cardHtml,
    set(html) {
      cardHtml = html;
      thread.scrollTop = 0;
      thread.scrollHeight = html.includes('Em xác nhận bảo hành') ? 1100 : 1000;
    },
  });
  thread.clientHeight = 400;
  thread.scrollHeight = 1000;
  thread.scrollTop = 600;
  app.setField('#staff-input', 'Em xác nhận bảo hành 24 tháng ạ.');
  app.click({ appAction: 'staff-send' }); await sleep(250);
  s.assert('POST tin nhắn nhân viên', app.called('POST', '/staff/conversations/.*/messages'));
  s.check('tin nhân viên hiển thị', app, ['Em xác nhận bảo hành 24 tháng']);
  s.assert('hội thoại đang ở cuối theo tin nhắn vừa gửi', thread.scrollTop >= 700);
  thread.scrollTop = 180;
  app.setField('#staff-input', 'Chị cần thêm thông tin thì nhắn em nhé.');
  app.click({ appAction: 'staff-send' }); await sleep(250);
  s.assert('đang đọc tin cũ thì giữ vị trí cuộn sau khi gửi', thread.scrollTop === 180);
  s.check('không hiển thị ghi chú nội bộ', app, ['Gửi trả lời'], ['Ghi chú nội bộ', 'Lưu ghi chú']);

  /* 12–13 · Kết thúc phiên cần xác nhận */
  app.change({ appChange: 'close-confirm', __checked: true }); await sleep(40);
  app.click({ appAction: 'close-conv' }); await sleep(250);
  s.assert('POST close', app.called('POST', '/conversations/.*/close'));
  s.check('phiên đã kết thúc', app, ['Đã kết thúc']);

  /* 14–17 · Hàng đợi bàn giao */
  app.nav('/workspace/queue'); await sleep(200);
  s.check('/workspace/queue · hết yêu cầu chờ sau khi đã nhận', app, ['Hàng đợi bàn giao', 'Chưa có yêu cầu nào']);
  app.click({ appAction: 'queue-status', value: 'all' }); await sleep(250);
  s.assert('đổi tab hàng đợi gọi lại API với status=all', app.called('GET', 'status=all'));
  s.check('tab Tất cả hiển thị yêu cầu', app, ['Nguyễn A', 'Khách yêu cầu gặp nhân viên', 'Mở hội thoại'], ['khach_yeu_cau_gap_nguoi']);
  app.click({ appAction: 'handoff-detail', handoff: 'h-1' }); await sleep(200);
  s.assert('GET chi tiết handoff', app.called('GET', '/staff/handoffs/h-1$'));
  s.check('chi tiết handoff hiển thị', app, ['Lý do bàn giao', 'Bước tiếp theo', 'Yêu cầu chưa giải quyết'], ['turn_id', 'provider / ticket', 'customer_asked']);
  const visible=app.html().replace(/<[^>]*>/g, ' ');
  s.assert('không hiện mã nội bộ', !visible.includes('8f3a91c4-0000-4000-8000-000000000001') && !visible.includes('h-1'));
  s.assert('không lặp lý do và bước tiếp theo', (visible.match(/Khách yêu cầu gặp nhân viên/g)||[]).length===1 && (visible.match(/Bước tiếp theo/g)||[]).length===1);
  s.assert('ngày giờ đầy đủ', /\d{2}:\d{2} · 22\/11\/2026/.test(visible));
  app.click({appAction:'open-conv',cid:'8f3a91c4-0000-4000-8000-000000000001'}); await sleep(200);
  s.assert('mở hội thoại từ hàng đợi vẫn gọi API', app.called('GET','/conversations/8f3a91c4-0000-4000-8000-000000000001'));

  /* 18–20 · Cuộc gọi, kênh, liên hệ */
  app.nav('/workspace/calls'); await sleep(120);
  s.check('/workspace/calls', app, ['Cuộc gọi hotline', 'Đang diễn ra', 'Phiên hotline gần đây'], ['không có tổng đài']);
  const baseRow = (over) => Object.assign({
    channel: 'hotline', call_date: '2026-11-28', status: 'closed', owner_type: 'agent',
    assigned_staff_id: null, version: 1, created_at: '2026-11-28T05:30:00Z', updated_at: '2026-11-28T05:37:00Z',
    handoff_status: 'none', handoff_id: null, last_message: null,
  }, over);
  const hotlineApp = createApp({ fetchImpl: makeServer({ conversations: [
    baseRow({ id: 'h-unv-phone', identity_status: 'unresolved', customer_ref: null, phone: '******4567', customer_name: null }),
    baseRow({ id: 'h-res', identity_status: 'resolved', customer_ref: 'KH-2', phone: '******1122', customer_name: 'Minh Anh' }),
    baseRow({ id: 'h-anon', identity_status: 'unresolved', customer_ref: null, phone: null, customer_name: null })
  ] }) });
  await sleep(120);
  hotlineApp.nav('/workspace/calls'); await sleep(120);
  s.check('Phiên hotline gần đây hiện đuôi SĐT và tên khi đã xác minh', hotlineApp,
    ['******4567', 'Minh Anh · ******1122', 'Khách mới'], ['Khách chưa xác định']);
  hotlineApp.restore();
  app.nav('/workspace/channels'); await sleep(120);
  s.check('/workspace/channels', app, ['Kênh tương tác', 'Zalo OA']);
  app.nav('/workspace/contacts'); await sleep(120);
  s.check('/workspace/contacts', app, ['Liên hệ', 'Khách hàng'], ['cus-77']);

  /* 21–23 · Audio */
  app.nav('/workspace/recordings'); await sleep(120);
  s.assert('recordings excludes web chat', !app.html().includes('web_chat'));
  s.check('/workspace/recordings · trạng thái rỗng', app, ['Audio', 'Chưa chọn tệp', 'Gửi phân tích']);
  app.input({ __id: 'audio-upload', __files: [{ name: 'call.wav', size: 120000 }] }); await sleep(40);
  app.click({ appAction: 'audio-run' }); await sleep(250);
  s.assert('upload dùng endpoint chuẩn /audio/recordings', app.called('POST', '/audio/recordings'));
  s.check('kết quả audio', app, ['dạ em nghe ạ', 'Tổng thời gian', 'Lượt nói']);
  s.check('audio · hiện số cụm giọng và lượt nói từ diarization', app, ['2 cụm giọng', '2 lượt']);
  app.click({ appAction: 'audio-tab', value: 'turns' }); await sleep(40);
  s.check('audio · không suy ra vai trò', app, ['Người nói 1', 'Người nói 2', 'Vai trò chưa xác định'], ['speaker_0', 'speaker_1']);
  app.click({ appAction: 'audio-tab', value: 'entities' }); await sleep(40);
  s.check('audio · thực thể kèm trích dẫn bằng chứng', app, ['Diện tích phòng', 'phòng hai mươi lăm mét'], ['room_area_m2']);
  s.check('audio · giá trị khách đã bỏ không hiện như khẳng định', app, ['khách đã bỏ']);
  s.check('audio · nêu đúng giới hạn 50 MiB', app, ['Tối đa 50 MiB']);
  /* Thanh tiến trình: upload đo thật, xử lý là indeterminate, xong mới hiện kết quả */
  const slowServer = makeServer();
  const prog = createApp({ xhrSteps: [0.4, 1], xhrStepDelay: 60,
    fetchImpl: async (url, init, parsed) => {
      if (/\/audio\/recordings$/.test(url)) await sleep(300);   // máy chủ xử lý lâu
      return slowServer(url, init, parsed);
    } });
  await sleep(200);
  prog.nav('/workspace/recordings'); await sleep(120);
  prog.input({ __id: 'audio-upload', __files: [{ name: 'cuoc-goi.wav', size: 900000 }] }); await sleep(40);
  prog.click({ appAction: 'audio-run' }); await sleep(20);
  s.check('audio · hiện thanh tiến trình ngay khi bắt đầu', prog, ['Đang tải tệp lên máy chủ', 'cuoc-goi.wav', 'audio-progress-bar']);
  await sleep(20);
  s.assert('audio · phần trăm lấy từ sự kiện upload thật (' + prog.cache['#audio-progress-pct'].textContent + ')',
    prog.cache['#audio-progress-pct'].textContent === '40%' && prog.cache['#audio-progress-bar'].style.width === '40%');
  const before = prog.callsMatching('/audio/recordings').length;
  prog.click({ appAction: 'audio-run' }); await sleep(20);
  s.assert('audio · đang chạy thì không gửi trùng', prog.callsMatching('/audio/recordings').length === before);
  await sleep(120);
  s.check('audio · upload xong chuyển sang chờ máy chủ xử lý', prog,
    ['Đang xử lý audio', 'is-indeterminate', 'nhận dạng và tách người nói']);
  s.assert('audio · chưa có kết quả khi còn đang xử lý', !prog.html().includes('Tổng thời gian'));
  await sleep(500);
  s.check('audio · xong thì báo hoàn tất và hiện kết quả thật', prog, ['Hoàn tất', 'Tổng thời gian', 'dạ em nghe ạ']);
  prog.restore();

  const nearDone = createApp({ xhrSteps: [0.999], xhrStepDelay: 250,
    fetchImpl: async (url, init, parsed) => {
      if (/\/audio\/recordings$/.test(url)) await sleep(250);
      return slowServer(url, init, parsed);
    } });
  await sleep(150);
  nearDone.nav('/workspace/recordings'); await sleep(80);
  nearDone.input({ __id: 'audio-upload', __files: [{ name: 'long.wav', size: 900000 }] });
  nearDone.click({ appAction: 'audio-run' }); await sleep(40);
  s.assert('audio · upload 99.9% does not start processing early',
    nearDone.cache['#audio-progress-pct'].textContent === '99%' && nearDone.html().includes('Đang tải tệp lên máy chủ'));
  await sleep(250);
  s.check('audio · upload load event starts processing', nearDone, ['Đang xử lý audio', 'is-indeterminate']);
  await sleep(300);
  nearDone.restore();

  /* Thất bại: báo lỗi rõ, cho gửi lại */
  const bad = createApp({ fetchImpl: async () => ({ ok: false, status: 503, json: async () => ({ error: { code: 'diarization_unavailable', message: 'x' } }) }) });
  await sleep(200);
  bad.nav('/workspace/recordings'); await sleep(120);
  bad.input({ __id: 'audio-upload', __files: [{ name: 'hong.wav', size: 500000 }] }); await sleep(40);
  bad.click({ appAction: 'audio-run' }); await sleep(400);
  s.check('audio · thất bại thì nêu lỗi và mời gửi lại', bad, ['Thất bại', 'tách người nói chưa sẵn sàng', 'chọn lại tệp']);
  bad.restore();
  const sentBefore = app.callsMatching('/audio/recordings').length;
  app.input({ __id: 'audio-upload', __files: [{ name: 'qua-lon.wav', size: 50 * 1048576 + 1 }] }); await sleep(40);
  app.click({ appAction: 'audio-run' }); await sleep(120);
  s.check('audio · tệp vượt 50 MiB bị chặn ngay tại trình duyệt', app, ['vượt giới hạn 50 MiB']);
  s.assert('audio · tệp quá lớn không được gửi lên máy chủ',
    app.callsMatching('/audio/recordings').length === sentBefore);
  app.input({ __id: 'audio-upload', __files: [{ name: 'vua-du.wav', size: 50 * 1048576 }] }); await sleep(40);
  app.click({ appAction: 'audio-run' }); await sleep(250);
  s.assert('audio · tệp đúng 50 MiB vẫn được gửi',
    app.callsMatching('/audio/recordings').length === sentBefore + 1);

  /* 24–26 · Tri thức và cải tiến */
  app.nav('/workspace/knowledge/documents'); await sleep(250);
  s.check('/documents · nháp cục bộ', app, ['Tài liệu Policy', 'Chưa index']);
  /* Policy nguồn đọc từ API chỉ đọc; tách khỏi bản nháp; chunk lấy từ chỉ mục RAG thật */
  s.assert('policy · gọi GET /policy/documents', app.called('GET', '/policy/documents'));
  s.check('policy · liệt kê tài liệu nguồn kèm số chunk', app,
    ['POLICY CỦA HỆ THỐNG', 'chinh-sach-doi-tra.md', '2 đoạn', 'CHỈ ĐỌC'],
    ['BẢN NHÁP TRÊN TRÌNH DUYỆT', 'Chưa có bản nháp Policy.']);
  app.click({ v10Action: 'policy-src-open', id: 'chinh-sach-doi-tra.md' }); await sleep(300);
  s.assert('policy · mặc định mở Xem trước', /class="ops-tab selected" data-v10-view="doc:preview"/.test(app.html()));
  s.assert('policy · gọi endpoint nội dung và chunk của đúng tài liệu',
    app.called('GET', '/policy/documents/chinh-sach-doi-tra.md$') &&
    app.called('GET', '/policy/documents/chinh-sach-doi-tra.md/chunks'));
  s.check('policy · hiện nguyên văn tài liệu ở chế độ chỉ đọc', app,
    ['Nội dung Policy', 'Thời hạn đổi trả', '2 đoạn đã lập chỉ mục']);
  s.assert('policy · Xem trước đứng trước Nội dung gốc', app.html().indexOf('data-v10-view="doc:preview"') < app.html().indexOf('data-v10-view="doc:source"'));
  s.check('policy · inspector nêu thông tin và hiệu lực', app,
    ['THÔNG TIN TÀI LIỆU', '01/10/2026'], ['Hash trong chỉ mục', 'SHA-256']);
  s.check('policy · inspector nêu trạng thái chỉ mục', app, ['TRẠNG THÁI CHỈ MỤC', 'Đã đồng bộ'], ['btc-sections-public-v2']);
  s.check('policy · inspector trả lại số liệu vận hành, không lộ hash', app,
    ['Tổng số đoạn trong chỉ mục', 'Tài liệu đã lập chỉ mục', 'Tài liệu đồng bộ'],
    ['987d633af2798393', 'f85e6ef46009c32e', 'parser_version']);
  app.click({ v10View: 'doc:chunks' }); await sleep(250);
  s.check('policy · tab Chunks đã index đọc từ chỉ mục', app,
    ['Đoạn đã lập chỉ mục', 'DT-01', 'DT-02', 'Đoạn 1'], ['đã lập chỉ mục cho tài liệu này']);
  s.assert('policy · không còn tab ước tính chunk ở trình duyệt', !app.html().includes('Ước tính Chunks'));
  app.cache['.ops-editor-content'].scrollTop = 350;
  const policyCalls = app.calls.length;
  app.click({ v10Action: 'policy-chunk', id: 'DT-01' }); await sleep(150);
  s.assert('policy · chọn chunk giữ vị trí cuộn và không tải lại dữ liệu', app.cache['.ops-editor-content'].scrollTop === 350 && app.calls.length === policyCalls);
  s.check('policy · chọn chunk thì inspector hiện chi tiết chunk', app,
    ['ĐOẠN ĐÃ LẬP CHỈ MỤC', 'DT-01', 'Thời hạn đổi trả', 'Phiên bản', 'Căn cứ áp dụng', 'Ngày gọi'], ['effective_from', 'source_sha256']);
  app.click({ v10Action: 'policy-src-open', id: 'chinh-sach-doi-tra.md' }); await sleep(250);
  s.assert('policy · chọn lại sau tab chunks trở về Xem trước', /class="ops-tab selected" data-v10-view="doc:preview"/.test(app.html()));
  app.click({ v10Action: 'policy-open', id: 'policy-test-add-v1' }); await sleep(200);
  s.check('policy · chọn bản nháp thử nghiệm', app, ['Biên tập tài liệu Policy', 'Policy thử nghiệm 1.md']);

  /* Tài liệu nội bộ: không hiện nội dung, nêu rõ lý do */
  const internalDoc = createApp({ fetchImpl: makeServer() });
  await sleep(200);
  internalDoc.nav('/workspace/knowledge/documents'); await sleep(250);
  internalDoc.click({ v10Action: 'policy-src-open', id: 'noi-quy-nhan-vien.md' }); await sleep(300);
  s.check('policy · tài liệu nội bộ không phát nội dung', internalDoc,
    ['Nội dung tài liệu này không được cung cấp.']);
  s.assert('policy · không có thao tác ghi lên tài liệu nguồn',
    !internalDoc.calls.some(c => c.method !== 'GET' && /\/policy\//.test(c.url)));
  internalDoc.restore();
  s.check('policy draft actions', app, ['policy-add', 'policy-update', 'policy-delete'], ['data-v10-action="rag-import"', 'data-v10-action="rag-export"']);
  /* Thêm tài liệu Policy: gửi lên máy chủ để ghi và lập lại chỉ mục (POST /policy/documents).
     Giao diện không tự ghi tệp; bản nháp trên trình duyệt là một luồng tách biệt. */
  const policy = createApp({fetchImpl: makeServer(), fileSelection: {name: 'example.md', size: 20, text: async () => '# Policy\nTest content'}});
  await sleep(200); policy.nav('/workspace/knowledge/documents'); await sleep(250);
  policy.click({ v10Action: 'policy-add' }); await sleep(350);
  const created = policy.callsMatching('/policy/documents$').find(c => c.method === 'POST');
  s.assert('thêm Policy gửi filename và nội dung lên máy chủ',
    created && created.body.filename === 'example.md' && created.body.content === '# Policy\nTest content');
  s.assert('sau khi thêm thì tải lại danh sách từ máy chủ',
    policy.callsMatching('/policy/documents\\?').length >= 1 || policy.callsMatching('/policy/documents$').filter(c => c.method === 'GET').length >= 2);
  s.check('tài liệu vừa thêm được mở từ máy chủ', policy, ['example.md', 'Nội dung Policy']);
  s.assert('giao diện không tự tạo bản nháp khi thêm tài liệu gốc',
    !(policy.globals.localStorage.store['sudo.policy.drafts.v1'] || '').includes('example.md'));

  /* Sửa một tài liệu gốc chỉ tạo bản nháp; không có request ghi nào lên tài liệu nguồn */
  const beforeEdit = policy.calls.length;
  policy.click({ v10Action: 'policy-source-update' }); await sleep(200);
  s.check('sửa tài liệu gốc chuyển sang bản nháp thử nghiệm', policy, ['Biên tập tài liệu Policy', 'Bản nháp thử nghiệm']);
  s.assert('sửa tài liệu gốc không gửi request ghi nào',
    !policy.calls.slice(beforeEdit).some(c => c.method !== 'GET'));
  policy.input({ __id: 'rag-content', __value: '# Updated' });
  policy.click({ v10Action: 'policy-save' }); await sleep(150);
  const drafts = () => JSON.parse(policy.globals.localStorage.store['sudo.policy.drafts.v1'] || '[]');
  s.assert('lưu bản nháp ghi vào trình duyệt, không ghi lên máy chủ',
    drafts().some(x => x.content === '# Updated') &&
    !policy.calls.slice(beforeEdit).some(c => c.method === 'POST'));
  policy.restore();

  /* Xóa tài liệu gốc: hỏi xác nhận, và từ chối thì không đụng gì */
  const cancelDelete = createApp({fetchImpl: makeServer(), confirmResult: false});
  await sleep(200); cancelDelete.nav('/workspace/knowledge/documents'); await sleep(250);
  cancelDelete.click({ v10Action: 'policy-src-open', id: 'chinh-sach-doi-tra.md' }); await sleep(300);
  const beforeDelete = cancelDelete.calls.length;
  cancelDelete.click({ v10Action: 'policy-source-delete' }); await sleep(150);
  s.assert('hủy xác nhận thì không tạo bản nháp nào',
    !(cancelDelete.globals.localStorage.store['sudo.policy.drafts.v1'] || '').includes('Thử xóa'));
  s.assert('hủy xác nhận thì không gửi request nào',
    cancelDelete.calls.length === beforeDelete);
  s.check('tài liệu gốc vẫn mở bình thường', cancelDelete, ['Nội dung Policy', 'CHỈ ĐỌC']);
  cancelDelete.restore();

  /* Đồng ý xóa cũng chỉ tạo bản nháp ghi nhận, không xóa tài liệu gốc */
  const okDelete = createApp({fetchImpl: makeServer(), confirmResult: true});
  await sleep(200); okDelete.nav('/workspace/knowledge/documents'); await sleep(250);
  okDelete.click({ v10Action: 'policy-src-open', id: 'chinh-sach-doi-tra.md' }); await sleep(300);
  const beforeOk = okDelete.calls.length;
  okDelete.click({ v10Action: 'policy-source-delete' }); await sleep(250);
  s.assert('xóa thử nghiệm chỉ tạo bản nháp ghi nhận',
    (okDelete.globals.localStorage.store['sudo.policy.drafts.v1'] || '').includes('Thử xóa'));
  s.assert('xóa thử nghiệm không gửi DELETE nào lên máy chủ',
    !okDelete.calls.slice(beforeOk).some(c => c.method === 'DELETE'));
  okDelete.restore();
  app.nav('/workspace/skills'); await sleep(120);
  await sleep(250);
  s.check('/skills', app, ['Skills']);
  /* Skill gốc đọc từ API chỉ đọc; bản nháp tách riêng; không có thao tác ghi */
  s.assert('skills · gọi GET /skills', app.called('GET', '/skills$'));
  s.check('skills · liệt kê kỹ năng theo tên hiển thị', app,
    ['SKILL CỦA AGENT', 'Bàn giao', 'Hoàn tất đơn hàng'], ['handoff/SKILL.md']);
  app.click({ v10Action: 'skill-src-open', id: 'handoff' }); await sleep(300);
  s.assert('skills · đọc đúng tệp của skill đã chọn', app.called('GET', '/skills/handoff$'));
  s.check('skills · mặc định xem trước', app, ['Nội dung Skill', 'ops-markdown-preview'], ['name: handoff']);
  app.click({ v10View: 'skill:source' }); await sleep(100);
  s.check('skills · hiện nguyên văn SKILL.md kèm frontmatter', app, ['name: handoff', '# Handoff']);
  s.check('skills · inspector ẩn metadata kỹ thuật', app,
    ['THÔNG TIN SKILL', 'Trạng thái nạp'], ['Digest registry', '1a8bc36286ce']);
  s.check('skills · inspector khôi phục công dụng và thứ tự chạy', app,
    ['Công dụng', 'Dùng khi cần chuyển yêu cầu sang nhân viên.', 'Thứ tự ưu tiên', 'Kỹ năng trong thứ tự', 'Thay đổi giá'],
    ['src/ecommerce_callcenter_agent/skills', '431982fca273af17']);
  s.check('skills · không khẳng định đã áp dụng cho agent', app, ['ÁP DỤNG CHO AGENT', 'Kỹ năng được chọn']);
  app.click({ v10View: 'skill:preview' }); await sleep(150);
  s.check('skills · xem trước render Markdown', app, ['ops-markdown-preview']);
  s.assert('skills · xem trước không sửa nội dung nguồn', !app.html().includes('contenteditable'));
  app.click({ v10View: 'skill:source' }); await sleep(150);
  s.assert('skills · không có nút ghi lên skill gốc',
    !/data-v10-action="skill-(save|delete|update)"/.test(app.html()));
  s.assert('skills · không phát sinh request ghi',
    !app.calls.some(c => c.method !== 'GET' && /\/skills/.test(c.url)));
  app.click({ v10Action: 'skill-source-update' }); await sleep(200);
  s.check('skills · cập nhật tạo bản nháp trên trình duyệt', app, ['Biên tập Skills']);
  s.assert('skills · bản nháp giữ nguyên thao tác riêng của nó',
    app.html().includes('data-v10-action="skill-add"') && app.html().includes('data-v10-action="skill-save-changes"'));
  app.nav('/workspace/learning'); await sleep(80);
  app.click({ v10Action: 'c5-load' }); await sleep(250);
  s.check('/learning · danh sách đề xuất', app, ['Xác nhận đặt hàng', 'Chờ xử lý', 'Trạng thái kho đề xuất'], ['order_confirmation']);

  /* 27–29 · Chi tiết + duyệt đề xuất */
  app.click({ appAction: 'c5-select', pid: 'EX-1' }); await sleep(200);
  s.assert('GET chi tiết proposal', app.called('GET', '/improvement/proposals/EX-1'));
  s.check('chi tiết đề xuất đọc từ endpoint detail', app, ['Mẫu phản hồi của trợ lý', 'Lưu ý khi tư vấn', 'Vì sao hiệu quả', 'phản hồi được dùng để xem xét đề xuất']);
  app.input({ appInput: 'c5-reason', __value: 'Nội dung hợp lệ.' });
  app.click({ appAction: 'c5-review', value: 'approve' }); await sleep(250);
  s.assert('POST review kèm lý do', app.callsMatching('/review').some(c => c.body && c.body.reason === 'Nội dung hợp lệ.' && c.body.decision === 'approve'));

  /* 30–32 · Cài đặt và Playground */
  app.nav('/workspace/settings'); await sleep(120);
  s.check('/settings', app, ['Địa chỉ API', 'Mã nhân viên', 'Không phải đăng nhập']);
  app.nav('/workspace/playground'); await sleep(120);
  s.assert('playground excludes web chat', !app.html().includes('web_chat'));
  s.check('/playground', app, ['Đầu vào', 'Inspector', 'Ctrl + Enter']);
  app.click({ pgTab: 'arch' }); await sleep(40);
  s.check('playground · bản đồ kiến trúc', app, ['CÁC TẦNG CỦA HỆ THỐNG', 'AgentRuntime', 'POST /agent/message']);
  app.click({ pgTab: 'result' });
  app.setField('#pg-message', 'Cho em gặp nhân viên trực tiếp với ạ');
  app.setField('#pg-context', '{}');
  app.click({ action: 'pg-run' }); await sleep(120);
  s.check('playground · xem trước cục bộ', app, ['Chuyển nhân viên', 'customer_asked', 'handoff_transfer']);
  s.assert('xem trước không gọi mạng', !app.called('POST', '/conversations$'));
  app.click({ pgTab: 'flow' }); await sleep(40);
  s.check('playground · dòng xử lý', app, ['ĐƯỜNG ĐI QUA HỆ THỐNG', 'Input Guard', 'agent/nodes/tool.py']);

  /* 33–35 · Không gian khách */
  app.nav('/chat'); await sleep(200);
  s.assert('customer channel selector excludes web chat', !app.html().includes('web_chat'));
  s.check('/chat · chưa có phiên (Hotline: chỉ có gọi)', app, ['Gọi hotline', 'Trung tâm hỗ trợ'], ['Bắt đầu hội thoại', 'Hàng đợi', 'Playground', 'Handoff Brief']);
  app.change({ appChange: 'cx-channel', __value: 'chat_fanpage' }); await sleep(80);
  s.check('/chat · Facebook: chỉ có chat', app, ['Bắt đầu hội thoại'], ['Gọi hotline']);
  app.change({ appChange: 'cx-channel', __value: 'zalo_oa' }); await sleep(80);
  s.check('/chat · Zalo: chỉ có chat', app, ['Bắt đầu hội thoại'], ['Gọi hotline']);
  app.click({ appAction: 'cx-open' }); await sleep(300);
  s.assert('POST tạo hội thoại', app.called('POST', '/conversations$'));
  s.check('/chat · phiên mới', app, ['Trợ lý AI', 'Nhập câu hỏi'], ['Bàn giao', 'Hồ sơ khách']);

  s.collectErrors(app);
  app.restore();
  const unknown=createApp({fetchImpl:makeServer({handoff:{...HANDOFF,brief_snapshot:{...HANDOFF.brief_snapshot,escalation_reason:'new_unknown_code',conversation_summary:'Thông tin [[PHONE_1]] cần hỗ trợ',next_action:'Liên hệ theo lịch hẹn.'}}})});
  await sleep(150); unknown.nav('/workspace/queue'); await sleep(200);
  unknown.click({appAction:'handoff-detail',handoff:'h-1'}); await sleep(150);
  const safe=unknown.html().replace(/<[^>]*>/g,' ');
  s.assert('fallback an toàn',safe.includes('Chưa xác định')&&safe.includes('[thông tin đã ẩn]')&&!safe.includes('new_unknown_code')&&!safe.includes('[[PHONE_1]]'));
  s.assert('giữ nội dung lịch hẹn',safe.includes('Liên hệ theo lịch hẹn.'));
  s.collectErrors(unknown); unknown.restore();

  /* 36 · Handoff Chat Zalo/Facebook có Copilot mở đầu, cảnh báo 2 chiều & chặn gửi giá sai */
  const cid = '8f3a91c4-0000-4000-8000-000000000001';
  const chatCop = createApp({ fetchImpl: makeServer({
    copilotHoldWrongPrice: true,
    copilotByConv: {
      [cid]: {
        opening: 'Dạ em chào anh Nguyễn A, em tiếp nối tư vấn mẫu Máy lọc không khí AirPure X qua Zalo cho mình nhé ạ.',
        alerts: [{ turn_id: 'm-1', speaker: 'customer', product_name: 'Máy lọc không khí AirPure X', rule: 'Con số 3.500.000 ₫ không khớp dữ liệu của hệ thống', expected: '4.890.000 ₫' }],
        suggestions: [{ turn_id: 'm-1', text: 'Dạ mẫu Máy lọc không khí AirPure X hiện có giá 4.890.000 ₫ ạ.' }],
      },
    },
  }) });
  await sleep(150);
  chatCop.click({ conversation: cid }); await sleep(150);
  chatCop.click({ appAction: 'accept', handoff: 'h-1', cid }); await sleep(220);
  s.check('chat handoff: có vị trí Copilot cạnh composer, cảnh báo bên ngữ cảnh', chatCop, [
    'id="c6-copilot"', 'CẢNH BÁO COPILOT', 'Khách nêu giá lệch hệ thống', '4.890.000 ₫'
  ]);
  chatCop.click({ contextTab: 'profile' });
  s.check('cảnh báo vẫn đọc được khi xem Hồ sơ', chatCop, ['Diện tích phòng', 'Khách nêu giá lệch hệ thống']);
  chatCop.click({ contextTab: 'history' });
  s.check('cảnh báo vẫn đọc được khi xem Lịch sử', chatCop, ['Các lần liên hệ', 'Khách nêu giá lệch hệ thống']);
  chatCop.click({ contextTab: 'handoff' });
  chatCop.setField('#staff-input', 'Dạ máy AirPure X giảm còn 2.000.000đ ạ');
  chatCop.click({ appAction: 'staff-send' }); await sleep(180);
  s.check('chat handoff copilot: chặn nhân viên gõ sai giá trước khi gửi', chatCop, [
    'CẢNH BÁO COPILOT', 'Máy lọc không khí AirPure X', '4.890.000 ₫', 'Vẫn gửi', 'Sửa tay'
  ]);
  s.check('cảnh báo phủ Copilot và ô soạn tin giữ giao diện thường', chatCop, [
    'chat-guard is-overlay', 'id="c6-copilot" inert', 'data-app-action="conv-staff-dismiss"'
  ], ['class="guard-note"', 'class="has-issue"']);
  chatCop.click({ appAction: 'conv-staff-dismiss' });
  s.check('đóng cảnh báo để xem Copilot và có thể mở lại', chatCop, [
    'data-app-action="conv-staff-review"'
  ], ['chat-guard is-overlay', 'id="c6-copilot" inert']);
  chatCop.click({ appAction: 'conv-staff-review' });
  s.check('mở lại cảnh báo vẫn giữ thao tác gửi', chatCop, [
    'chat-guard is-overlay', 'data-app-action="conv-staff-force"'
  ]);
  chatCop.click({ appAction: 'conv-staff-force' }); await sleep(200);
  s.check('chat handoff copilot: bấm Vẫn gửi sẽ gửi tin nhắn đi', chatCop, ['Dạ máy AirPure X giảm còn 2.000.000đ ạ'], ['data-app-action="conv-staff-force"']);
  s.check('Bàn giao hiện cảnh báo khách và giá sai nhân viên đã gửi', chatCop, [
    'Nhân viên đã gửi giá lệch hệ thống', 'Khách nêu giá lệch hệ thống',
    'Con số 2.000.000 ₫ không khớp dữ liệu của hệ thống'
  ]);
  s.collectErrors(chatCop); chatCop.restore();

  return s.report();
};

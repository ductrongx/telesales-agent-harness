/* Kiểm thử giao diện: điều hướng, dữ liệu, trạng thái rỗng/lỗi, và các luồng nghiệp vụ. */
const { createApp, suite, sleep } = require('./harness.cjs');
const { makeServer } = require('./fixtures.cjs');

module.exports = async function run() {
  const s = suite('UI');
  const app = createApp({ fetchImpl: makeServer() });
  await sleep(150);

  /* 1–5 · Màn hội thoại */
  s.check('/workspace · danh sách hội thoại', app, ['Danh sách hội thoại', 'Ngữ cảnh khách hàng', 'phiên đã tải']);
  s.assert('gọi GET /conversations khi khởi động', app.called('GET', '/conversations\\?'));
  app.click({ conversation: '8f3a91c4-0000-4000-8000-000000000001' }); await sleep(150);
  s.check('mở phiên · tin nhắn thật', app, ['Cho em hỏi giá máy lọc', 'Dạ em kiểm tra ngay']);
  s.check('ngữ cảnh · bàn giao (schema brief thật)', app, ['Handoff Brief', 'Lý do bàn giao', 'khach_yeu_cau_gap_nguoi',
    'Câu hỏi còn treo', 'Bước tiếp theo', 'Giá đã báo', '4.890.000 ₫', 'Nhận phiên'], ['[object Object]']);
  s.assert('gọi staff_context khi mở phiên', app.called('GET', '/staff/conversations/.*/context'));

  /* 6–8 · Ba tab ngữ cảnh */
  app.click({ contextTab: 'profile' }); await sleep(40);
  s.check('ngữ cảnh · hồ sơ', app, ['Diện tích phòng', '25 m²', '5.000.000 ₫', 'Khách đã phủ nhận', 'Ngân sách cần xác nhận lại',
    'Sản phẩm khách quan tâm'], ['product interest']);
  app.click({ contextTab: 'history' }); await sleep(40);
  s.check('ngữ cảnh · lịch sử', app, ['Giá đã báo', 'không phải giá hiện hành', 'ORD-1']);
  app.click({ contextTab: 'handoff' }); await sleep(40);
  s.check('quay lại tab bàn giao', app, ['Handoff Brief']);

  /* 9–11 · Nhận phiên → trả lời */
  app.click({ appAction: 'accept', handoff: 'h-1', cid: '8f3a91c4-0000-4000-8000-000000000001' }); await sleep(250);
  s.assert('POST accept handoff', app.called('POST', '/staff/handoffs/h-1/accept'));
  s.check('sau khi nhận · chuyển về màn hội thoại', app, ['Ngữ cảnh khách hàng', 'Nhân viên xử lý']);
  app.setField('#staff-input', 'Em xác nhận bảo hành 24 tháng ạ.');
  app.click({ appAction: 'staff-send' }); await sleep(250);
  s.assert('POST tin nhắn nhân viên', app.called('POST', '/staff/conversations/.*/messages'));
  s.check('tin nhân viên hiển thị', app, ['Em xác nhận bảo hành 24 tháng']);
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
  s.check('tab Tất cả hiển thị yêu cầu', app, ['Nguyễn A', 'khach_yeu_cau_gap_nguoi']);
  app.click({ appAction: 'handoff-detail', handoff: 'h-1' }); await sleep(200);
  s.assert('GET chi tiết handoff', app.called('GET', '/staff/handoffs/h-1$'));
  s.check('chi tiết handoff hiển thị', app, ['turn_id', 'provider / ticket']);

  /* 18–20 · Cuộc gọi, kênh, liên hệ */
  app.nav('/workspace/calls'); await sleep(120);
  s.check('/workspace/calls', app, ['Cuộc gọi hotline', 'không có tổng đài']);
  app.nav('/workspace/channels'); await sleep(120);
  s.check('/workspace/channels', app, ['Kênh tương tác', 'Zalo OA']);
  app.nav('/workspace/contacts'); await sleep(120);
  s.check('/workspace/contacts', app, ['Liên hệ', 'cus-77']);

  /* 21–23 · Audio */
  app.nav('/workspace/recordings'); await sleep(120);
  s.check('/workspace/recordings · trạng thái rỗng', app, ['Audio', 'Chưa chọn tệp', 'Gửi phân tích']);
  app.input({ __id: 'audio-upload', __files: [{ name: 'call.wav', size: 120000 }] }); await sleep(40);
  app.click({ appAction: 'audio-run' }); await sleep(250);
  s.assert('upload dùng endpoint chuẩn /audio/recordings', app.called('POST', '/audio/recordings'));
  s.check('kết quả audio', app, ['dạ em nghe ạ', 'Tổng thời gian', 'Lượt nói']);
  s.check('audio · hiện số người nói từ diarization', app, ['2 người', '2 lượt']);
  app.click({ appAction: 'audio-tab', value: 'turns' }); await sleep(40);
  s.check('audio · lượt nói giữ vai trò unknown', app, ['speaker_0', 'speaker_1', 'unknown']);
  app.click({ appAction: 'audio-tab', value: 'entities' }); await sleep(40);
  s.check('audio · thực thể kèm trích dẫn bằng chứng', app, ['room_area_m2', 'phòng hai mươi lăm mét']);
  s.check('audio · giá trị khách đã bỏ không hiện như khẳng định', app, ['khách đã bỏ']);
  s.check('audio · nêu đúng giới hạn 20 MiB', app, ['Tối đa 20 MiB']);
  const sentBefore = app.callsMatching('/audio/recordings').length;
  app.input({ __id: 'audio-upload', __files: [{ name: 'qua-lon.wav', size: 20 * 1048576 + 1 }] }); await sleep(40);
  app.click({ appAction: 'audio-run' }); await sleep(120);
  s.check('audio · tệp vượt 20 MiB bị chặn ngay tại trình duyệt', app, ['vượt giới hạn 20 MiB']);
  s.assert('audio · tệp quá lớn không được gửi lên máy chủ',
    app.callsMatching('/audio/recordings').length === sentBefore);
  app.input({ __id: 'audio-upload', __files: [{ name: 'vua-du.wav', size: 20 * 1048576 }] }); await sleep(40);
  app.click({ appAction: 'audio-run' }); await sleep(250);
  s.assert('audio · tệp đúng 20 MiB vẫn được gửi',
    app.callsMatching('/audio/recordings').length === sentBefore + 1);

  /* 24–26 · Tri thức và cải tiến */
  app.nav('/workspace/knowledge/documents'); await sleep(120);
  s.check('/documents · nháp cục bộ', app, ['Tài liệu RAG', 'Chưa index']);
  app.nav('/workspace/skills'); await sleep(120);
  s.check('/skills', app, ['Project Skills']);
  app.nav('/workspace/learning'); await sleep(80);
  app.click({ v10Action: 'c5-load' }); await sleep(250);
  s.check('/learning · danh sách đề xuất', app, ['order_confirmation', 'Chờ duyệt', 'Người duyệt mặc định']);

  /* 27–29 · Chi tiết + duyệt đề xuất */
  app.click({ appAction: 'c5-select', pid: 'EX-1' }); await sleep(200);
  s.assert('GET chi tiết proposal', app.called('GET', '/improvement/proposals/EX-1'));
  s.check('chi tiết đề xuất đọc từ endpoint detail', app, ['Mẫu phản hồi của trợ lý', 'Giới hạn an toàn', 'Vì sao hiệu quả', 'Phản hồi nguồn']);
  app.input({ appInput: 'c5-reason', __value: 'Nội dung hợp lệ.' });
  app.click({ appAction: 'c5-review', value: 'approve' }); await sleep(250);
  s.assert('POST review kèm lý do', app.callsMatching('/review').some(c => c.body && c.body.reason === 'Nội dung hợp lệ.' && c.body.decision === 'approve'));

  /* 30–32 · Cài đặt và Playground */
  app.nav('/workspace/settings'); await sleep(120);
  s.check('/settings', app, ['Địa chỉ API', 'Mã nhân viên', 'Không phải đăng nhập']);
  app.nav('/workspace/playground'); await sleep(120);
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
  s.check('/chat · chưa có phiên', app, ['Bắt đầu hội thoại', 'Trung tâm hỗ trợ'], ['Hàng đợi', 'Playground', 'Handoff Brief']);
  app.click({ appAction: 'cx-open' }); await sleep(300);
  s.assert('POST tạo hội thoại', app.called('POST', '/conversations$'));
  s.check('/chat · phiên mới', app, ['Trợ lý AI', 'Nhập câu hỏi'], ['Bàn giao', 'Hồ sơ khách']);

  s.collectErrors(app);
  app.restore();
  return s.report();
};

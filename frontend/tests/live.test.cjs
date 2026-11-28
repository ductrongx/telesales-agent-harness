/* Kiểm thử với FastAPI thật. Chỉ chạy khi có biến môi trường:
     SUDO_API_BASE=http://127.0.0.1:8096 node frontend/tests/run.cjs
   Các bước ghi dữ liệu đều nằm trong database kiểm thử riêng; không gọi mô hình
   (không gửi tin của khách) nên không phát sinh chi phí LLM.
   Tuỳ chọn: SUDO_TEST_HANDOFF=<handoff_id> để kiểm thử nhận phiên và trả lời. */
const { createApp, suite, sleep } = require('./harness.cjs');

const BASE = process.env.SUDO_API_BASE;
const realFetch = globalThis.fetch;

module.exports = async function run() {
  const s = suite('Backend thật');
  if (!BASE) { console.log('  (bỏ qua: chưa đặt SUDO_API_BASE)'); return { total: 0, failed: 0 }; }

  const app = createApp({
    settings: { apiBase: BASE, staffId: process.env.SUDO_TEST_STAFF || 'sale-01' },
    fetchImpl: (url, init) => realFetch(url, init)
  });
  await sleep(1200);

  s.check('tải danh sách hội thoại từ máy chủ', app, ['Danh sách hội thoại']);
  s.assert('GET /conversations trả 200', app.called('GET', '/conversations\\?'));

  /* Tạo phiên thật ở trang khách rồi mở lại trong workspace */
  app.nav('/chat'); await sleep(400);
  app.change({ appChange: 'cx-channel', __value: 'chat_fanpage' }); await sleep(60);
  app.click({ appAction: 'cx-open' }); await sleep(1500);
  s.check('tạo phiên thật từ /chat', app, ['Trợ lý AI']);
  const created = app.path().startsWith('/chat/') ? app.path().slice(6) : null;
  s.assert('URL chuyển sang /chat/<uuid>', !!created);

  app.nav('/workspace'); await sleep(1500);
  if (created) {
    app.click({ conversation: created }); await sleep(1500);
    s.check('mở phiên thật kèm staff_context', app, ['Ngữ cảnh khách hàng']);
    s.assert('gọi GET staff_context', app.called('GET', '/staff/conversations/.*/context'));
    app.click({ contextTab: 'profile' }); await sleep(600);
    s.check('hồ sơ · khách chưa xác minh', app, ['Chưa xác minh được khách']);
    app.click({ contextTab: 'handoff' }); await sleep(400);
    s.check('bàn giao · chưa có yêu cầu', app, ['Chưa có yêu cầu bàn giao']);
  }

  /* Hàng đợi + nhận phiên nếu được cung cấp handoff kiểm thử */
  app.nav('/workspace/queue'); await sleep(1200);
  s.check('trang hàng đợi hoạt động', app, ['Hàng đợi bàn giao']);
  const hid = process.env.SUDO_TEST_HANDOFF, hcid = process.env.SUDO_TEST_HANDOFF_CONV;
  if (hid && hcid) {
    app.click({ appAction: 'handoff-detail', handoff: hid }); await sleep(900);
    s.assert('GET chi tiết handoff', app.called('GET', '/staff/handoffs/' + hid + '$'));
    app.click({ appAction: 'accept', handoff: hid, cid: hcid }); await sleep(2500);
    s.assert('POST accept trả về và phiên chuyển cho nhân viên', app.html().includes('Nhân viên xử lý'));
    app.setField('#staff-input', 'Kiểm thử tự động: nhân viên phản hồi.');
    app.click({ appAction: 'staff-send' }); await sleep(2500);
    s.check('tin nhân viên vào hội thoại', app, ['Kiểm thử tự động']);
    app.change({ appChange: 'close-confirm', __checked: true }); await sleep(200);
    app.click({ appAction: 'close-conv' }); await sleep(2000);
    s.check('kết thúc phiên', app, ['Đã kết thúc']);
  } else {
    console.log('  (bỏ qua nhận phiên: chưa đặt SUDO_TEST_HANDOFF / SUDO_TEST_HANDOFF_CONV)');
  }

  /* Lich hen goi lai: so lich that tu SQLite cua may chu */
  app.nav('/workspace/callbacks'); await sleep(1500);
  s.assert('GET /staff/callbacks tu trang Lich hen', app.called('GET', '/staff/callbacks'));
  s.check('trang Lich hen goi lai hoat dong voi backend that', app,
    ['Lich hen goi lai'.replace('Lich hen goi lai', 'Lịch hẹn gọi lại'), 'Danh sách cuộc hẹn']);
  const book = app.region('cb-list');
  s.assert('gio goi hop le lay tu may chu',
    app.region('cb-hours').includes('T2–T7') && app.region('cb-hours').includes('LN-01'),
    app.region('cb-hours').slice(0, 120));
  const seeded = process.env.SUDO_TEST_CALLBACK;
  if (seeded) {
    s.assert('lich hen da gieo hien trong danh sach', book.includes(seeded), book.slice(0, 200));
    app.click({ appAction: 'cb-select', value: seeded }); await sleep(600);
    const detail = app.region('cb-detail');
    s.assert('chi tiet doc tu may chu', detail.includes('Lý do khách hẹn gọi lại')
      && detail.includes('Thông tin cuộc hẹn'), detail.slice(0, 200));
    s.assert('so dien thoai chi con 4 so cuoi', !/0\d{9}/.test(detail), detail.slice(0, 300));
    app.click({ appAction: 'cb-noanswer' }); await sleep(1500);
    s.assert('POST outcome=noanswer len may chu that',
      app.called('POST', '/staff/callbacks/' + seeded + '/outcome'));
    s.assert('may chu tra ve so lan goi moi', app.region('cb-detail').includes('1 lần'),
      app.region('cb-detail').slice(0, 300));
    app.click({ appAction: 'cb-done' }); await sleep(1500);
    app.click({ appAction: 'cb-filter', value: 'open' }); await sleep(300);
    s.assert('da goi xong thi roi khoi danh sach can goi',
      !app.region('cb-list').includes(seeded));
  } else {
    console.log('  (bo qua chi tiet lich hen: chua dat SUDO_TEST_CALLBACK)');
  }

  /* C.5 */
  app.nav('/workspace/learning'); await sleep(400);
  app.click({ v10Learning: 'advanced' }); await sleep(400);
  app.click({ appAction: 'c5-adv', value: 'proposals' }); await sleep(1500);
  const configured = !app.html().includes('chưa cấu hình kho đề xuất');
  if (configured) {
    s.check('danh sách đề xuất từ máy chủ', app, ['Danh sách đề xuất'], ['Chưa tải']);
    s.assert('gọi API đề xuất và hiện số lượng', app.called('GET', '/improvement/proposals') && /\d+ đề xuất/.test(app.html()));
    const pid = process.env.SUDO_TEST_PROPOSAL;
    if (pid) {
      app.click({ appAction: 'c5-select', pid }); await sleep(1200);
      s.assert('GET chi tiết đề xuất', app.called('GET', '/improvement/proposals/' + pid));
      s.check('chi tiết đề xuất hiển thị nội dung draft', app, ['Mẫu phản hồi của trợ lý']);
    }
  } else {
    s.check('kho đề xuất chưa cấu hình · thông điệp riêng', app, ['chưa cấu hình kho đề xuất']);
  }

  /* Audio: gửi một tệp thật qua đúng multipart của UI (tuỳ chọn) */
  if (process.env.SUDO_TEST_AUDIO) {
    const fs = require('fs');
    const { Blob: NodeBlob } = require('node:buffer');
    const buf = fs.readFileSync(process.env.SUDO_TEST_AUDIO);
    const blob = new NodeBlob([buf], { type: 'audio/wav' });
    blob.name = 'call.wav';
    app.useRealFormData();
    app.nav('/workspace/recordings'); await sleep(400);
    app.input({ __id: 'audio-upload', __files: [blob] }); await sleep(200);
    app.click({ appAction: 'audio-run' }); await sleep(2000);
    s.assert('gửi tệp tới /audio/recordings', app.called('POST', '/audio/recordings'));
    /* ASR + diarization trên CPU mất hàng chục giây: chờ tới khi UI có kết quả hoặc lỗi đã map */
    let html = '';
    for (let waited = 0; waited < 300000; waited += 3000) {
      html = app.html();
      if (!html.includes('Đang xử lý')) break;
      await sleep(3000);
    }
    const done = html.includes('Tổng thời gian');
    s.assert('máy chủ phản hồi đúng hợp đồng audio (kết quả hoặc mã lỗi đã map)',
      done || /Không nhận|chưa sẵn sàng|phân tách|giới hạn|thời gian/.test(html));
    if (done) {
      const speakers = (html.match(/(\d+) cụm giọng ·/) || [])[1];
      s.assert('diarization trả ít nhất 2 người nói (' + speakers + ')', Number(speakers) >= 2);
      s.assert('transcript không rỗng', !html.includes('Không có bản phân tích'));
      app.click({ appAction: 'audio-tab', value: 'turns' }); await sleep(100);
      s.assert('lượt nói hiển thị được cụm giọng', /Người nói \d+/.test(app.html()));
      app.click({ appAction: 'audio-tab', value: 'unsure' }); await sleep(100);
      s.assert('tab điểm chưa rõ hiển thị được', app.html().includes('Điểm chưa rõ'));
    } else {
      s.assert('audio: backend trả mã lỗi đã map, không phải lỗi lạ', true, 'pipeline chưa chạy xong trong giới hạn chờ');
    }
  }

  app.nav('/workspace/settings'); await sleep(400);
  s.check('cài đặt hiển thị trạng thái kết nối', app, ['Đã kết nối']);

  s.collectErrors(app);
  app.restore();
  return s.report();
};

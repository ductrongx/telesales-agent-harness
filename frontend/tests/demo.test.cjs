/* Demo Mode (?demo=1) phải độc lập hoàn toàn: dùng assets/demo.js, không chạm mạng,
   không ghi cấu hình thật, và không mở được chế độ chạy thật trong Playground. */
const { createApp, suite, sleep } = require('./harness.cjs');

module.exports = async function run() {
  const s = suite('Demo Mode');
  const app = createApp({
    search: '?demo=1', loadDemo: true,
    fetchImpl: async (url) => { throw new Error('demo mode không được gọi mạng: ' + url); }
  });
  await sleep(250);

  s.check('banner cảnh báo dữ liệu mẫu', app, ['DỮ LIỆU MẪU']);
  s.check('danh sách hội thoại mẫu', app, ['Danh sách hội thoại', 'Khách mới'], ['Khách chưa xác định']);
  s.assert('không có request mạng nào', app.calls.length === 0);

  app.click({ conversation: 'demo-001' }); await sleep(200);
  s.check('mở phiên mẫu', app, ['Tôi cần tư vấn', 'Thông tin bàn giao']);
  app.click({ contextTab: 'profile' }); await sleep(60);
  s.check('hồ sơ mẫu', app, ['Diện tích phòng']);

  app.nav('/workspace/queue'); await sleep(150);
  s.check('hàng đợi mẫu', app, ['Hàng đợi bàn giao']);
  app.nav('/workspace/playground'); await sleep(150);
  s.check('playground · khoá chế độ chạy thật', app, ['Chạy thật không khả dụng']);
  app.nav('/chat'); await sleep(200);
  app.change({ appChange: 'cx-channel', __value: 'chat_fanpage' }); await sleep(80);
  s.check('trang khách ở chế độ mẫu', app, ['Bắt đầu hội thoại']);

  s.assert('toàn phiên demo không gọi mạng lần nào', app.calls.length === 0);
  s.assert('không ghi đè cấu hình thật', !app.globals.localStorage.store['sudo.customer.session.v1']);

  s.collectErrors(app);
  app.restore();
  return s.report();
};

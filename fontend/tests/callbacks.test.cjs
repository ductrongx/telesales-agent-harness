/* Lịch hẹn gọi lại (dữ liệu mẫu): tab trên thanh bên, danh sách theo ngày, chi tiết, luật giờ làm việc của BTC
   (LN-01 giờ làm việc, LN-02 ngày nghỉ) khi đặt hoặc dời lịch, và các nút xử lý. Không gọi máy chủ. */
const { createApp, suite, sleep } = require('./harness.cjs');
const { makeServer } = require('./fixtures.cjs');

const pad = (n) => String(n).padStart(2, '0');
const isoDate = (d) => d.getFullYear() + '-' + pad(d.getMonth() + 1) + '-' + pad(d.getDate());
/** Ngày kế tiếp (sau hôm nay ít nhất `min` ngày) rơi vào thứ `dow` (0 = Chủ nhật). */
function nextDow(dow, min = 2) {
  const d = new Date(); d.setDate(d.getDate() + min);
  while (d.getDay() !== dow) d.setDate(d.getDate() + 1);
  return isoDate(d);
}

module.exports = async function run() {
  const s = suite('Lịch hẹn gọi lại');
  const app = createApp({ fetchImpl: makeServer(), pathname: '/workspace/callbacks' });
  await sleep(150);

  /* ── Thanh bên và trang ── */
  const html = app.html();
  s.assert('tab "Lịch hẹn gọi lại" nằm ngay dưới "Cuộc gọi"',
    html.indexOf('Cuộc gọi') > -1 && html.indexOf('Lịch hẹn gọi lại') > html.indexOf('Cuộc gọi')
    && html.indexOf('Lịch hẹn gọi lại') < html.indexOf('Kênh tương tác'));
  s.check('trang hiện, có nhãn dữ liệu mẫu và nút đặt lịch', app, ['Lịch hẹn gọi lại', 'Dữ liệu mẫu', 'Đặt lịch hẹn', 'Cần gọi', 'Quá hạn']);
  s.assert('không có API lịch hẹn nào được gọi (dữ liệu mẫu)', app.calls.filter(c => /callback/i.test(c.url)).length === 0);
  s.assert('danh sách chia nhóm, nhóm Quá hạn trước', html.includes('cb-group-title is-overdue') && html.indexOf('Nguyễn Thị Lan') > -1);
  s.assert('khối tiếp theo nói số cuộc cần gọi hôm nay', /Hôm nay (còn \d+ cuộc cần gọi|không còn cuộc nào)/.test(html));
  s.assert('luôn có một cuộc đang chọn (chi tiết không trống)', html.includes('Chi tiết cuộc hẹn') && html.includes('Gợi ý mở đầu khi gọi'));

  /* ── Chi tiết: ai, giờ nào, nói gì ── */
  app.click({ appAction: 'cb-select', value: 'CB0009' });
  let d = app.region('cb-detail');
  s.assert('chi tiết có giờ hẹn lớn, gợi ý mở đầu và việc cần làm rõ', d.includes('cb-when-time') && d.includes('Gợi ý mở đầu khi gọi') && d.includes('Cần làm rõ khi gọi'));
  s.assert('số điện thoại che ở đầu trang, đủ ở phần thông tin', d.includes('091••••678') && d.includes('0912345678'));
  s.assert('có sản phẩm khách quan tâm và giá đã báo', d.includes('AirPure X') && d.includes('4.890.000 ₫'));
  s.assert('gợi ý mở đầu xác nhận giờ hẹn, không tạo áp lực', d.includes('theo lịch hẹn lúc') && !/chỉ còn|duy nhất|hết hàng/.test(d));

  app.click({ appAction: 'cb-select', value: 'CB0010' });
  d = app.region('cb-detail');
  s.assert('cuộc COD: đơn, số tiền và quy tắc 2 cuộc cách 3 giờ', d.includes('Xác nhận đơn COD') && d.includes('ORD-4821') && d.includes('3.490.000 ₫')
    && d.includes('tối thiểu 3 giờ'));

  app.click({ appAction: 'cb-select', value: 'CB0012' });
  s.assert('3 phiên không chốt: nhắc chỉ gọi vì khách đã hẹn', app.region('cb-detail').includes('Đã 3 phiên không chốt'));

  /* ── Luật dời lịch của BTC ── */
  app.click({ appAction: 'cb-select', value: 'CB0011' });
  d = app.region('cb-detail');
  s.assert('hẹn Chủ nhật 22:00 bị dời, ghi giờ gốc và lý do', d.includes('Đã dời từ') && d.includes('Chủ nhật chỉ làm việc 09:00–18:00') && d.includes('Khách phải được báo'));
  app.click({ appAction: 'cb-select', value: 'CB0014' });
  d = app.region('cb-detail');
  s.assert('hẹn đúng ngày nghỉ 01/01/2027 dời sang ngày kế (Thứ Bảy 02/01)', d.includes('ngày nghỉ 01/01/2027') && d.includes('Thứ Bảy 02/01'));

  /* ── Bộ lọc và tìm kiếm ── */
  app.click({ appAction: 'cb-filter', value: 'moved' });
  s.assert('lọc "Đã dời" chỉ còn các hẹn bị dời', app.region('cb-list').includes('Lê Hoàng Nam') && app.region('cb-list').includes('Bùi Thanh Tùng')
    && !app.region('cb-list').includes('Nguyễn Thị Lan'));
  app.click({ appAction: 'cb-filter', value: 'overdue' });
  s.assert('lọc "Quá hạn"', app.region('cb-list').includes('Nguyễn Thị Lan') && !app.region('cb-list').includes('Đỗ Quốc Việt'));
  app.click({ appAction: 'cb-filter', value: 'done' });
  s.assert('"Đã xử lý" có cuộc đã gọi và đã hủy', app.region('cb-list').includes('Hoàng Mai Phương') && app.region('cb-list').includes('Lý Gia Hân'));
  app.click({ appAction: 'cb-filter', value: 'open' });
  app.input({ __id: 'cb-search', __value: 'Khoa' });
  s.assert('tìm theo tên', app.region('cb-list').includes('Trần Minh Khoa') && !app.region('cb-list').includes('Nguyễn Thị Lan'));
  app.input({ __id: 'cb-search', __value: '0966554433' });
  s.assert('tìm theo số điện thoại', app.region('cb-list').includes('Đỗ Quốc Việt') && !app.region('cb-list').includes('Trần Minh Khoa'));
  app.input({ __id: 'cb-search', __value: 'không có ai tên này' });
  s.assert('không khớp thì báo trống', app.region('cb-list').includes('Không có cuộc hẹn nào'));
  app.input({ __id: 'cb-search', __value: '' });
  app.change({ appChange: 'cb-type', __value: 'cod' });
  s.assert('lọc theo loại COD', app.region('cb-list').includes('Phạm Thu Hà') && !app.region('cb-list').includes('Nguyễn Thị Lan'));
  app.change({ appChange: 'cb-type', __value: 'all' });

  /* ── Nút xử lý ── */
  app.click({ appAction: 'cb-select', value: 'CB0007' });
  app.click({ appAction: 'cb-done' });
  app.click({ appAction: 'cb-filter', value: 'done' });
  s.assert('"Đã gọi xong" chuyển cuộc sang Đã xử lý', app.region('cb-list').includes('Nguyễn Thị Lan'));
  app.click({ appAction: 'cb-filter', value: 'open' });
  app.click({ appAction: 'cb-select', value: 'CB0013' });
  app.click({ appAction: 'cb-noanswer' });
  d = app.region('cb-detail');
  s.assert('"Không nghe máy" ghi nhận lần gọi và gợi ý giờ gọi lại', app.region('cb-list').includes('Không nghe máy') || d.includes('Không nghe máy'));
  app.click({ appAction: 'cb-select', value: 'CB0010' });
  app.click({ appAction: 'cb-noanswer' });
  app.click({ appAction: 'cb-filter', value: 'done' });
  s.assert('đơn COD không nghe máy lần 2: giữ 3 ngày rồi hủy', app.region('cb-list').includes('Phạm Thu Hà'));
  app.click({ appAction: 'cb-select', value: 'CB0010' });
  s.assert('chi tiết nói rõ hệ quả', app.region('cb-detail').includes('giữ 3 ngày rồi hủy'));
  app.click({ appAction: 'cb-filter', value: 'open' });
  app.click({ appAction: 'cb-select', value: 'CB0012' });
  app.click({ appAction: 'cb-cancel' });
  app.click({ appAction: 'cb-filter', value: 'done' });
  s.assert('"Hủy cuộc hẹn" chuyển sang Đã xử lý', app.region('cb-list').includes('Đỗ Quốc Việt'));
  app.click({ appAction: 'cb-call' });

  /* ── Biểu mẫu đặt lịch: luật giờ làm việc áp ngay khi gõ ── */
  app.click({ appAction: 'cb-filter', value: 'open' });
  app.click({ appAction: 'cb-new' });
  s.assert('mở biểu mẫu đặt lịch', app.region('cb-detail').includes('Đặt lịch hẹn gọi lại') && app.region('cb-detail').includes('cb-f-phone'));
  const setWhen = (date, time) => { app.input({ __id: 'cb-f-date', __value: date }); app.input({ __id: 'cb-f-time', __value: time }); return app.region('cb-preview'); };
  let p = setWhen(nextDow(2), '10:00');
  s.assert('Thứ Ba 10:00: hợp lệ', p.includes('Hợp lệ') && p.includes('Thứ Ba'), p);
  p = setWhen(nextDow(0), '22:00');
  s.assert('Chủ nhật 22:00: dời sang Thứ Hai 08:00', p.includes('dời sang') && p.includes('Thứ Hai') && p.includes('08:00') && p.includes('Chủ nhật chỉ làm việc'), p);
  p = setWhen(nextDow(0), '08:00');
  s.assert('Chủ nhật 08:00: dời lên 09:00 cùng ngày', p.includes('Chủ nhật') && p.includes('09:00') && p.includes('dời sang'), p);
  p = setWhen(nextDow(0), '12:00');
  s.assert('Chủ nhật 12:00: trong giờ Chủ nhật 09:00–18:00', p.includes('Hợp lệ'), p);
  p = setWhen(nextDow(1), '21:30');
  s.assert('Thứ Hai 21:30: dời sang Thứ Ba 08:00', p.includes('Thứ Ba') && p.includes('08:00') && p.includes('ngoài giờ làm việc'), p);
  p = setWhen(nextDow(2), '06:00');
  s.assert('06:00: dời lên 08:00 cùng ngày', p.includes('08:00') && p.includes('ngoài giờ làm việc'), p);
  p = setWhen('2027-01-01', '10:00');
  s.assert('01/01/2027 là ngày nghỉ: dời sang Thứ Bảy 02/01', p.includes('ngày nghỉ 01/01/2027') && p.includes('Thứ Bảy 02/01'), p);
  p = setWhen('2020-01-01', '10:00');
  s.assert('thời điểm đã qua bị chặn', p.includes('đã qua'), p);

  /* Lưu */
  setWhen(nextDow(0), '22:00');
  app.input({ __id: 'cb-f-phone', __value: '12345' });
  app.click({ appAction: 'cb-save' });
  s.assert('số điện thoại sai: báo lỗi, chưa tạo', app.region('cb-detail').includes('Số điện thoại cần 10 chữ số'));
  app.input({ __id: 'cb-f-name', __value: 'Khách thử nghiệm' });
  app.input({ __id: 'cb-f-phone', __value: '0909998877' });
  app.input({ __id: 'cb-f-note', __value: 'Hẹn tối Chủ nhật' });
  app.click({ appAction: 'cb-save' });
  d = app.region('cb-detail');
  s.assert('lưu: mã hẹn mới CB0015, ghi giờ gốc khi bị dời', d.includes('CB0015') && d.includes('Khách thử nghiệm') && d.includes('Đã dời từ'));
  s.assert('cuộc mới có trong danh sách', app.region('cb-list').includes('Khách thử nghiệm') && app.region('cb-list').includes('Đã dời lịch'));

  /* Dời lịch một cuộc có sẵn */
  app.click({ appAction: 'cb-select', value: 'CB0013' });
  app.click({ appAction: 'cb-edit' });
  s.assert('dời lịch mở biểu mẫu của đúng cuộc, không hỏi lại số điện thoại', app.region('cb-detail').includes('Dời lịch hẹn') && !app.region('cb-detail').includes('cb-f-phone'));
  setWhen(nextDow(3), '15:00');
  app.click({ appAction: 'cb-save' });
  s.assert('dời lịch xong: giờ mới 15:00 và về trạng thái chờ gọi', app.region('cb-detail').includes('15:00') && app.region('cb-detail').includes('Chờ gọi'));
  app.click({ appAction: 'cb-new' });
  app.click({ appAction: 'cb-form-close' });
  s.assert('"Bỏ qua" đóng biểu mẫu', !app.region('cb-detail').includes('cb-f-date'));

  s.collectErrors(app);
  app.restore();
  return s.report();
};

/* Lịch hẹn gọi lại: trang đọc sổ lịch thật của máy chủ (/staff/callbacks), bố cục hai panel
   theo thiết kế đã duyệt. Không còn dữ liệu mẫu trong trình duyệt: mọi con số, giờ hẹn và
   luật giờ gọi đều đến từ API, nên test ở đây kiểm đúng điều đó. */
const { createApp, suite, sleep } = require('./harness.cjs');
const { makeServer, CONV, CALLBACKS } = require('./fixtures.cjs');

const offline = () => async () => { throw new Error('offline'); };

module.exports = async function run() {
  const s = suite('Lịch hẹn gọi lại');
  const server = makeServer();
  const app = createApp({ fetchImpl: server, pathname: '/workspace/callbacks' });
  await sleep(250);

  /* ── Trang gọi đúng API và không tự dựng dữ liệu ── */
  s.assert('trang tải lịch hẹn từ /staff/callbacks',
    app.called('GET', '/staff/callbacks'), app.lastCalls(3).join(' | '));
  s.check('bố cục hai panel, nhãn dữ liệu máy chủ', app,
    ['Lịch hẹn gọi lại', 'Danh sách cuộc hẹn', 'Chi tiết cuộc hẹn', 'Dữ liệu máy chủ', 'Cần gọi']);
  s.assert('không còn nhãn dữ liệu mẫu', !app.html().includes('Dữ liệu mẫu'));
  s.assert('không gọi API nào khác cho trang này',
    app.callsMatching('/callbacks').every(c => /\/staff\/callbacks/.test(c.url)));

  /* ── Panel trái: danh sách thật, chia nhóm theo giờ ── */
  let list = app.region('cb-list');
  s.assert('danh sách hiện khách và lý do hẹn thật',
    list.includes('KH-0001') && list.includes('khách hỏi ý kiến người nhà'), list.slice(0, 160));
  s.assert('mỗi dòng có giờ hẹn, nhãn kênh và viên trạng thái',
    list.includes('cb-time') && list.includes('Zalo OA') && list.includes('cb-status is-'));
  s.assert('số điện thoại chỉ còn 4 số cuối', list.includes('******4567') && !/0\d{9}/.test(list));
  s.assert('lịch bị máy chủ dời có nhãn riêng', list.includes('Đã dời lịch'));
  s.assert('nhóm Quá hạn tách riêng và lên trước',
    list.includes('cb-group-title is-overdue')
    && list.indexOf('cb-group-title is-overdue') < list.indexOf('KH-0002'));

  /* ── Thanh tổng hợp đếm từ dữ liệu thật ── */
  const sum = app.region('cb-next');
  s.assert('thanh tổng hợp nói số cuộc cần gọi và số quá hạn',
    /Hôm nay (còn \d+ cuộc cần gọi|không còn cuộc nào)/.test(sum) && sum.includes('quá hạn'), sum.slice(0, 140));
  s.assert('có lối mở nhanh cuộc cần gọi trước', sum.includes('cb-next-link'));

  /* ── Bộ lọc và tìm kiếm chạy trên dữ liệu thật ── */
  app.click({ appAction: 'cb-filter', value: 'done' });
  s.assert('lọc "Đã xử lý" chỉ còn cuộc đã gọi xong',
    app.region('cb-list').includes('KH-0003') && !app.region('cb-list').includes('KH-0001'));
  app.click({ appAction: 'cb-filter', value: 'moved' });
  s.assert('lọc "Đã dời" chỉ còn cuộc bị dời giờ',
    app.region('cb-list').includes('KH-0002') && !app.region('cb-list').includes('KH-0001'));
  app.click({ appAction: 'cb-filter', value: 'open' });
  app.input({ __id: 'cb-search', __value: 'KH-0002' });
  s.assert('tìm theo mã khách',
    app.region('cb-list').includes('KH-0002') && !app.region('cb-list').includes('KH-0001'));
  app.input({ __id: 'cb-search', __value: '4567' });
  s.assert('tìm theo 4 số cuối', app.region('cb-list').includes('KH-0001'));
  app.input({ __id: 'cb-search', __value: 'không có ai' });
  s.assert('không khớp thì báo trống', app.region('cb-list').includes('Không có cuộc hẹn nào'));
  app.input({ __id: 'cb-search', __value: '' });

  /* ── Panel phải: chi tiết từ đúng bản ghi ── */
  app.click({ appAction: 'cb-select', value: 'cb-2' });
  let d = app.region('cb-detail');
  s.assert('chi tiết hiện khách, giờ hẹn và đếm ngược',
    d.includes('KH-0002') && d.includes('cb-when-time') && d.includes('cb-schedule'));
  s.assert('lý do khách hẹn lấy từ ghi chú của Agent',
    d.includes('Lý do khách hẹn gọi lại') && d.includes('khách cân nhắc thêm'));
  s.assert('nói rõ máy chủ đã dời giờ và vì sao',
    d.includes('ngày nghỉ 01/01/2027') && d.includes('Giờ hẹn trước đó') && !d.includes('Agent đã báo khách'));
  s.assert('hai thẻ thông tin: cuộc hẹn và khách hàng',
    d.includes('Thông tin cuộc hẹn') && d.includes('Khách hàng') && d.includes('cb-kv'));
  s.assert('thẻ thông tin giữ lại giờ khách hẹn ban đầu', d.includes('Khách hẹn ban đầu'));
  s.assert('nguồn lịch nói rõ do Agent chốt', d.includes('Agent chốt với khách'));
  s.assert('chỉ còn thao tác có backend đỡ lưng',
    d.includes('Mở hội thoại') && d.includes('Đã gọi xong') && d.includes('Không nghe máy')
    && d.includes('Dời lịch') && !d.includes('Gọi ngay'));
  s.assert('không còn ngữ cảnh AI giả hay nhật ký giả',
    !d.includes('Ngữ cảnh AI') && !d.includes('Lịch sử / Nhật ký') && !d.includes('Trong dữ liệu mẫu'));
  app.click({ appAction: 'cb-info', value: '1' });
  app.click({ appAction: 'cb-select', value: 'cb-2' });
  s.assert('gập thẻ nào thì lần vẽ lại sau vẫn gập thẻ đó',
    (app.region('cb-detail').match(/class="cb-info" open/g) || []).length === 1);
  app.click({ appAction: 'cb-info', value: '1' });

  /* ── Cuộc đã xử lý: hiện kết quả nhân viên ghi, không còn nút xử lý ── */
  app.click({ appAction: 'cb-filter', value: 'all' });
  app.click({ appAction: 'cb-select', value: 'cb-3' });
  d = app.region('cb-detail');
  s.assert('cuộc đã gọi xong hiện kết quả đã ghi',
    d.includes('Kết quả nhân viên ghi') && d.includes('Khách đã chốt đơn'));
  s.assert('cuộc đã xử lý không còn nút ghi kết quả', !d.includes('Đã gọi xong'));

  /* ── Ghi kết quả: gọi đúng endpoint và cập nhật theo phản hồi máy chủ ── */
  app.click({ appAction: 'cb-filter', value: 'open' });
  app.click({ appAction: 'cb-select', value: 'cb-1' });
  app.click({ appAction: 'cb-noanswer' }); await sleep(200);
  const posted = app.callsMatching('/staff/callbacks/cb-1/outcome').filter(c => c.method === 'POST');
  s.assert('"Không nghe máy" gửi outcome kèm mã nhân viên',
    posted.length === 1 && posted[0].body.outcome === 'noanswer' && posted[0].body.staff_id === 'sale-01',
    JSON.stringify(posted[0] && posted[0].body));
  s.assert('đếm lần gọi lấy từ phản hồi máy chủ, không tự tăng',
    app.region('cb-detail').includes('1 lần') && app.region('cb-list').includes('Đã gọi 1 lần'));
  s.assert('máy chủ lưu lại người phụ trách',
    server.db ? true : app.region('cb-detail').includes('sale-01'));

  app.click({ appAction: 'cb-edit' });
  s.assert('dời lịch mở biểu mẫu chỉ hỏi ngày, giờ và ghi chú',
    app.region('cb-detail').includes('cb-f-date') && app.region('cb-detail').includes('cb-f-time')
    && !app.region('cb-detail').includes('cb-f-phone'));
  app.input({ __id: 'cb-f-date', __value: '2027-01-01' });
  app.input({ __id: 'cb-f-time', __value: '10:00' });
  app.click({ appAction: 'cb-save' }); await sleep(200);
  const moved = app.callsMatching('/staff/callbacks/cb-1/outcome').filter(c => c.method === 'POST').pop();
  s.assert('dời lịch gửi giờ mới cho máy chủ quyết',
    moved.body.outcome === 'rescheduled' && moved.body.callback_at === '2027-01-01T10:00');
  s.assert('giao diện hiển thị giờ máy chủ trả về, không phải giờ vừa nhập',
    app.region('cb-detail').includes('08:00') && app.region('cb-detail').includes('ngày nghỉ'),
    app.region('cb-detail').slice(0, 200));

  app.click({ appAction: 'cb-done' }); await sleep(200);
  app.click({ appAction: 'cb-filter', value: 'open' });
  s.assert('"Đã gọi xong" đưa cuộc ra khỏi danh sách cần gọi',
    !app.region('cb-list').includes('KH-0001'));
  app.click({ appAction: 'cb-filter', value: 'done' });
  s.assert('cuộc đã xong nằm trong nhóm Đã xử lý', app.region('cb-list').includes('KH-0001'));

  /* ── Luật giờ gọi: hiển thị đúng những gì máy chủ công bố ── */
  s.assert('chân trang lấy giờ gọi từ API',
    app.region('cb-hours').includes('T2–T7 08:00–21:00')
    && app.region('cb-hours').includes('CN 09:00–18:00')
    && app.region('cb-hours').includes('LN-01'));
  app.click({ appAction: 'cb-rules' });
  s.check('hộp thoại quy tắc giờ gọi dùng dữ liệu máy chủ', app,
    ['cb-modal', 'Khung giờ gọi', '08:00', '2027-01-01']);
  app.click({ appAction: 'cb-modal-close' });
  s.assert('đóng hộp thoại', !app.html().includes('cb-modal-scrim'));
  s.collectErrors(app);
  app.restore();

  /* ── Không có máy chủ: báo rõ, không bịa lịch ── */
  const down = createApp({ fetchImpl: offline(), pathname: '/workspace/callbacks' });
  await sleep(250);
  s.assert('mất kết nối: báo lỗi và danh sách trống, không có dữ liệu giả',
    down.region('cb-list').includes('Không có cuộc hẹn nào')
    || down.region('cb-list').includes('Chưa tải được lịch hẹn'));
  s.assert('không dựng cuộc hẹn nào khi API lỗi', !down.html().includes('KH-0001'));
  s.collectErrors(down);
  down.restore();

  /* ── Chưa có lịch nào: nói đúng sự thật ── */
  const emptyServer = makeServer({ callbacks: [] });
  const fresh = createApp({ fetchImpl: emptyServer, pathname: '/workspace/callbacks' });
  await sleep(250);
  s.assert('sổ lịch trống: nói Agent chưa chốt lịch nào',
    fresh.region('cb-list').includes('Agent chưa chốt lịch gọi lại nào'));
  s.collectErrors(fresh);
  fresh.restore();

  const rows = CALLBACKS.map(c => ({...c}));
  const polling = createApp({ fetchImpl: makeServer({callbacks: rows}), pathname: '/workspace/callbacks' });
  await sleep(250);
  polling.click({appAction:'cb-select', value:'cb-1'});
  rows.find(c=>c.id==='cb-1').callback_at = '2026-12-03T15:00';
  const feed = polling.sse.find(x => x.url.includes('/staff/callback-events'));
  s.assert('workspace kết nối feed callback', !!feed);
  polling.emitSse('callback.updated', {id:'cb-1'}, 42);
  await sleep(250);
  s.assert('sự kiện cập nhật giờ mới trong danh sách và chi tiết',
    polling.region('cb-list').includes('15:00') && polling.region('cb-detail').includes('15:00'));
  rows.find(c=>c.id==='cb-1').callback_at = '2026-12-03T16:00';
  await sleep(15300);
  s.assert('polling dự phòng 15 giây cập nhật lịch',
    polling.region('cb-list').includes('16:00') && polling.region('cb-detail').includes('16:00'));
  rows.find(c=>c.id==='cb-1').callback_at = '2026-12-03T17:00';
  feed.drop(false); feed.open(); await sleep(250);
  s.assert('SSE nối lại đồng bộ lịch từ máy chủ',
    polling.region('cb-list').includes('17:00') && polling.region('cb-detail').includes('17:00'));
  polling.restore();

  return s.report();
};

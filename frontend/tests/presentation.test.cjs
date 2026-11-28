const fs = require('fs');
const path = require('path');
const vm = require('vm');
const { suite } = require('./harness.cjs');

module.exports = async function run() {
  const s = suite('Hiển thị dữ liệu');
  const source = fs.readFileSync(path.join(__dirname, '../assets/app.js'), 'utf8');
  const start = source.indexOf('const dayTime=');
  const end = source.indexOf('const vnum=', start);
  if (start < 0 || end < 0) throw new Error('Không tìm thấy hàm hiển thị');
  const p = vm.runInNewContext(source.slice(start, end) + '\n({dayTime, displayLabel, displayReason, displayText})');
  const reasons = {
    khach_yeu_cau_gap_nguoi: 'Khách yêu cầu gặp nhân viên', customer_asked: 'Khách yêu cầu gặp nhân viên',
    customer_accepted_offer: 'Khách đồng ý gặp nhân viên', cau_hoi_y_te: 'Khách hỏi về an toàn hoặc y tế',
    safety_PB06: 'Khách hỏi về an toàn hoặc y tế', ngoai_pham_vi_tai_lieu: 'Yêu cầu chưa được giải quyết',
    repeat_unresolved: 'Yêu cầu chưa được giải quyết', unsure: 'Chưa xác định', no_customer_words: 'Chưa có yêu cầu của khách'
  };
  for (const [code, label] of Object.entries(reasons)) s.assert('lý do ' + code, p.displayReason(code) === label);
  for (const code of ['future_code', 'unknownnew', 'constructor']) s.assert('fallback ' + code, p.displayReason(code) === 'Chưa xác định');
  s.assert('không lộ token', p.displayText('Liên hệ [[PHONE_1]]') === 'Liên hệ [thông tin đã ẩn]');
  s.assert('ngày không có giờ không bị bịa giờ', p.dayTime('2026-11-22') === '22/11/2026');
  s.assert('ngày sai dùng fallback', p.dayTime('2026-02-30') === '—');
  const previous = process.env.TZ;
  process.env.TZ = 'Asia/Bangkok';
  s.assert('giờ có múi giờ', p.dayTime('2026-11-22T02:03:00Z') === '09:03 · 22/11/2026');
  if (previous === undefined) delete process.env.TZ; else process.env.TZ = previous;
  return s.report();
};

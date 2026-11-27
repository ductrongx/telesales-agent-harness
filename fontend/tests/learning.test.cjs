/* C.5 · hai tab vừa được nối backend thật: Phản hồi và Thiếu hụt tri thức.
   Trước đây hai tab này chỉ mô tả quy trình và xuất một tệp JSON cục bộ. Bộ kiểm thử này
   giữ cho chúng không quay về trạng thái đó: mọi con số, mọi dòng danh sách phải đến từ
   API, và mọi nút phải thực sự gọi endpoint. */
const { createApp, suite, sleep } = require('./harness.cjs');
const { makeServer } = require('./fixtures.cjs');

const broken = () => async (url) => {
  if (/\/improvement\/(feedback|gaps)/.test(String(url))) {
    return { ok: false, status: 503, json: async () => ({ error: { code: 'improvement_not_configured', message: 'Cần cấu hình API_IMPROVEMENT_DB.' } }) };
  }
  return { ok: true, status: 200, json: async () => ({}) };
};

module.exports = async function run() {
  const s = suite('Bài học & Cải tiến');
  const server = makeServer();
  const app = createApp({ fetchImpl: server, pathname: '/workspace/learning' });
  await sleep(300);

  /* ── Sáu tab vẫn nguyên, không thêm tab thứ bảy ── */
  const tabs = ['Đề xuất', 'Phản hồi', 'Thiếu hụt tri thức', 'Ví dụ tốt', 'Bài học', 'Kịch bản'];
  s.check('sáu tab giữ nguyên', app, tabs);
  s.assert('không thêm tab mới',
    (app.html().match(/data-v10-learning="/g) || []).length === 6,
    String((app.html().match(/data-v10-learning="/g) || []).length));

  /* ── Tab Phản hồi: danh sách thật, không còn nháp cục bộ ── */
  app.click({ v10Learning: 'feedback' }); await sleep(300);
  s.assert('mở tab Phản hồi là gọi GET /improvement/feedback',
    app.called('GET', '/improvement/feedback'), app.lastCalls(3).join(' | '));
  let html = app.html();
  s.assert('danh sách hiện phản hồi thật của máy chủ',
    html.includes('Thiếu tri thức') && html.includes('sale-01')
    && html.includes('Agent không trả lời được'), html.slice(0, 200));
  s.assert('hiện cả dòng tín hiệu máy, không chỉ phản hồi người',
    /Tín hiệu máy từ bộ đánh giá: 12/.test(html));
  s.assert('không còn nhãn nháp cục bộ hay lời hứa chưa có endpoint',
    !html.includes('Nháp cục bộ') && !html.includes('chưa có endpoint tiếp nhận'));
  s.assert('nút gửi trỏ vào máy chủ, không phải tải tệp',
    html.includes('Gửi lên máy chủ') && html.includes('data-app-action="c5-fb-send"'));

  /* Gửi một phản hồi thật */
  app.input({ __id: 'c5-fb-desc', appInput: 'c5-fb-desc', __value: 'Agent chưa trả lời được điều kiện bảo hành, số 0901234567.' });
  app.input({ __id: 'c5-fb-question', appInput: 'c5-fb-question', __value: 'Điều kiện bảo hành là gì?' });
  app.click({ appAction: 'c5-fb-send' }); await sleep(400);
  const posted = app.callsMatching('/improvement/feedback$').filter(c => c.method === 'POST');
  s.assert('gửi đúng một POST kèm mã nhân viên và loại phản hồi',
    posted.length === 1 && posted[0].body.reporter_id === 'sale-01'
    && posted[0].body.kind === 'knowledge_gap', JSON.stringify(posted[0] && posted[0].body));
  s.assert('tải lại danh sách sau khi gửi',
    app.callsMatching('/improvement/feedback\\?').length >= 2);
  s.assert('số điện thoại không hiện lại trên giao diện sau khi lưu',
    !/0901234567/.test(app.html()));

  /* Lọc theo loại */
  app.click({ appAction: 'c5-fb-filter', value: 'answer_rating' }); await sleep(300);
  s.assert('lọc theo loại gọi lại API với tham số kind',
    app.called('GET', '/improvement/feedback\\?.*kind=answer_rating'), app.lastCalls(2).join(' | '));
  s.assert('phản hồi 👎 hiện đúng', app.html().includes('Đánh giá gợi ý'));
  app.click({ appAction: 'c5-fb-filter', value: '' }); await sleep(300);

  /* Đánh dấu đã xem */
  app.click({ appAction: 'c5-fb-status', pid: 'fb_op_2', value: 'triaged' }); await sleep(300);
  s.assert('đánh dấu đã xem gửi POST .../status',
    app.called('POST', '/improvement/feedback/fb_op_2/status'));

  /* ── Tab Thiếu hụt tri thức ── */
  app.click({ v10Learning: 'gaps' }); await sleep(300);
  s.assert('mở tab Thiếu hụt là gọi GET /improvement/gaps',
    app.called('GET', '/improvement/gaps'), app.lastCalls(3).join(' | '));
  html = app.html();
  s.assert('danh sách nhóm câu hỏi theo số lần gặp',
    html.includes('Điều kiện bảo hành máy lọc không khí là gì?') && html.includes('bao_hanh'));
  s.assert('không còn panel chỉ mô tả quy trình',
    !html.includes('Phát hiện câu hỏi chưa trả lời được'));

  app.click({ appAction: 'c5-gap-open', pid: 'gap_bh01' }); await sleep(300);
  html = app.html();
  s.assert('chi tiết đọc từ máy chủ kèm bằng chứng',
    app.called('GET', '/improvement/gaps/gap_bh01') && html.includes('Bằng chứng')
    && html.includes('Số lần gặp'), html.slice(0, 160));
  s.assert('ô nhập nguồn tài liệu và lý do xử lý có thật',
    html.includes('c5-gap-sources') && html.includes('c5-gap-note'));

  /* Khép gap mà chưa có nguồn: giao diện chặn trước khi gọi API */
  const before = app.callsMatching('/resolve').length;
  app.input({ __id: 'c5-gap-note', appInput: 'c5-gap-note', __value: 'Đã bổ sung tài liệu bảo hành.' });
  app.click({ appAction: 'c5-gap-resolve' }); await sleep(200);
  s.assert('khép gap không có nguồn chính thức thì không gọi API',
    app.callsMatching('/resolve').length === before);

  app.input({ __id: 'c5-gap-sources', appInput: 'c5-gap-sources', __value: 'dataset/btc/policy/chinh-sach-bao-hanh.md#BH-01' });
  app.click({ appAction: 'c5-gap-resolve' }); await sleep(400);
  const resolved = app.callsMatching('/improvement/gaps/gap_bh01/resolve').filter(c => c.method === 'POST');
  s.assert('khép gap gửi nguồn, lý do và yêu cầu sinh ca kiểm thử',
    resolved.length === 1 && resolved[0].body.policy_source_refs.length === 1
    && resolved[0].body.add_regression_case === true && resolved[0].body.resolved_by === 'sale-01',
    JSON.stringify(resolved[0] && resolved[0].body));

  /* Gap đã xử lý: hiện ca kiểm thử thật, không có form xử lý nữa */
  app.click({ appAction: 'c5-gap-filter', value: 'resolved' }); await sleep(300);
  app.click({ appAction: 'c5-gap-open', pid: 'gap_cod02' }); await sleep(300);
  html = app.html();
  s.assert('gap đã xử lý hiện nguồn tài liệu và ca kiểm thử chống tái phạm',
    html.includes('knowledge_regression') && html.includes('quy-trinh-cod-hoan-hang.md#COD-01'));
  s.assert('nói rõ ca kiểm thử không ghi vào bộ đánh giá đóng băng',
    html.includes('không ghi vào bộ đánh giá đóng băng'));
  s.assert('gap đã xử lý không còn form khép lại', !html.includes('c5-gap-sources'));
  /* ── Tab Ví dụ tốt: kho exemplar và bản phát hành thật ── */
  app.click({ v10Learning: 'exemplar' }); await sleep(300);
  s.assert('mở tab Ví dụ tốt là gọi GET /improvement/exemplars',
    app.called('GET', '/improvement/exemplars'), app.lastCalls(3).join(' | '));
  html = app.html();
  s.assert('danh sách ví dụ đọc từ máy chủ',
    html.includes('Khách băn khoăn về giá') && html.includes('Khách quay lại sau phiên tư vấn'));
  s.assert('nói rõ ví dụ nào agent đang dùng',
    html.includes('Đang dùng') && html.includes('Chưa phát hành'));
  s.assert('bản phát hành và cảnh báo phải khởi động lại',
    html.includes('c5-v1') && html.includes('khởi động lại máy chủ'));
  s.assert('không có nút kích hoạt giả trên giao diện',
    !/data-app-action="c5-(?:ex-activate|release-activate)"/.test(html));
  app.click({ appAction: 'c5-ex-select', pid: 'ex_2' }); await sleep(200);
  s.assert('chi tiết ví dụ chưa phát hành nói rõ agent chưa dùng tới',
    app.html().includes('chưa nằm trong bản phát hành nào'));

  /* ── Tab Bài học: lesson → kỹ năng ứng viên ── */
  app.click({ v10Learning: 'reflection' }); await sleep(300);
  s.assert('mở tab Bài học là gọi GET /improvement/lessons',
    app.called('GET', '/improvement/lessons'), app.lastCalls(3).join(' | '));
  html = app.html();
  s.assert('danh sách bài học thật với số lần gặp',
    html.includes('Không hỏi lại thông tin khách đã cung cấp') && html.includes('Dùng bộ nhớ sai'));
  s.assert('không còn panel mô tả quy trình', !html.includes('Tóm tắt tình huống'));
  app.click({ appAction: 'c5-les-open', pid: 'lesson_1' }); await sleep(300);
  html = app.html();
  s.assert('chi tiết bài học có bằng chứng và cổng an toàn',
    app.called('GET', '/improvement/lessons/lesson_1') && html.includes('Cổng an toàn')
    && html.includes('Không đụng guardrail'), html.slice(0, 160));
  s.assert('có nút đề xuất thành kỹ năng khi đã qua cổng',
    html.includes('Đề xuất thành kỹ năng'));
  app.click({ appAction: 'c5-les-promote' }); await sleep(400);
  s.assert('đề xuất gửi POST .../promote',
    app.called('POST', '/improvement/lessons/lesson_1/promote'));
  html = app.html();
  s.assert('kỹ năng ứng viên hiện ra kèm ô duyệt',
    html.includes('Kỹ năng ứng viên') && html.includes('c5-skill-note'));
  s.assert('nói rõ duyệt xong vẫn chưa có hiệu lực',
    html.includes('chưa có hiệu lực'));
  app.input({ __id: 'c5-skill-note', appInput: 'c5-skill-note', __value: 'Khớp quy trình hiện tại.' });
  app.click({ appAction: 'c5-skill-review', pid: 'skill_1' }); await sleep(400);
  const reviewed = app.callsMatching('/improvement/skills/skill_1/review').filter(c => c.method === 'POST');
  s.assert('duyệt kỹ năng gửi đúng quyết định và người duyệt',
    reviewed.length === 1 && reviewed[0].body.decision === 'approved'
    && reviewed[0].body.reviewer_id === 'sale-01', JSON.stringify(reviewed[0] && reviewed[0].body));

  /* ── Tab Kịch bản: A/B và cổng chất lượng ── */
  app.click({ v10Learning: 'ab' }); await sleep(300);
  s.assert('mở tab Kịch bản là gọi GET /improvement/experiments',
    app.called('GET', '/improvement/experiments'), app.lastCalls(3).join(' | '));
  html = app.html();
  s.assert('danh sách vòng A/B thật', html.includes('Vòng 1 · xử lý phản đối'));
  s.assert('ngưỡng cổng chất lượng được công bố', html.includes('Ngưỡng cổng chất lượng'));
  s.assert('không giả lập tiến độ', !/\d+%\s*(hoàn tất|đang chạy)/.test(html));
  app.click({ appAction: 'c5-exp-select', pid: 'exp_1' }); await sleep(200);
  html = app.html();
  s.assert('kết quả hai nhánh hiện số thật và chênh lệch',
    html.includes('Hoàn thành nhiệm vụ') && html.includes('0.1538') && html.includes('0.0923'));
  s.assert('cổng chất lượng nói rõ không đạt và vì sao',
    html.includes('Không đạt') && html.includes('task_success_rate xấu đi'));
  s.assert('nói rõ bản ứng viên không được kích hoạt',
    html.includes('không được kích hoạt'));
  app.click({ appAction: 'c5-exp-select', pid: 'exp_2' }); await sleep(200);
  s.assert('vòng chưa có số liệu thì nói đúng như vậy',
    app.html().includes('Chưa có số liệu nào'));
  app.click({ appAction: 'c5-exp-filter', value: '' }); await sleep(300);
  app.input({ __id: 'c5-exp-name', appInput: 'c5-exp-name', __value: 'Vòng 3 · bộ nhớ' });
  app.input({ __id: 'c5-exp-candidate', appInput: 'c5-exp-candidate', __value: 'c5-v3' });
  app.input({ __id: 'c5-exp-dataset', appInput: 'c5-exp-dataset', __value: 'frozen-test-v1' });
  app.input({ __id: 'c5-exp-model', appInput: 'c5-exp-model', __value: 'fast' });
  app.click({ appAction: 'c5-exp-create' }); await sleep(400);
  const opened = app.callsMatching('/improvement/experiments$').filter(c => c.method === 'POST');
  s.assert('tạo vòng A/B gửi đủ hai nhánh, bộ dữ liệu và mô hình',
    opened.length === 1 && opened[0].body.candidate_release === 'c5-v3'
    && opened[0].body.dataset_id === 'frozen-test-v1' && opened[0].body.created_by === 'sale-01',
    JSON.stringify(opened[0] && opened[0].body));

  s.collectErrors(app);
  app.restore();

  /* ── Chưa cấu hình kho cải tiến: báo rõ, không bịa danh sách ── */
  const down = createApp({ fetchImpl: broken(), pathname: '/workspace/learning' });
  await sleep(200);
  down.click({ v10Learning: 'feedback' }); await sleep(300);
  s.assert('503 từ máy chủ được báo đúng, không có dữ liệu giả',
    down.html().includes('Không đọc được phản hồi') || down.html().includes('API_IMPROVEMENT_DB'),
    down.html().slice(0, 200));
  down.click({ v10Learning: 'gaps' }); await sleep(300);
  s.assert('tab Thiếu hụt cũng báo lỗi thật',
    down.html().includes('Không đọc được danh sách') || down.html().includes('API_IMPROVEMENT_DB'));
  s.collectErrors(down);
  down.restore();

  return s.report();
};

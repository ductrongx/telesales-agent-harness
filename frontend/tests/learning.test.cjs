/* Bài học & Cải tiến · bốn tab theo công việc của nhân viên telesales, phần quản trị ở "Nâng cao".

   Hai điều bộ kiểm thử này giữ:
   1. Hành vi thật không đổi: mọi con số, mọi dòng danh sách đến từ API, mọi nút thực sự gọi
      endpoint, PII không hiện lại, khép thiếu hụt phải có nguồn, không có nút kích hoạt giả.
   2. Giao diện nói ngôn ngữ của nhân viên: không còn tên endpoint, JSON thô, mã nội bộ hay
      nhãn kỹ thuật ở bốn tab chính; chức năng quản trị nằm sau nút Nâng cao. */
const { createApp, suite, sleep } = require('./harness.cjs');
const { makeServer } = require('./fixtures.cjs');

const broken = () => async (url) => {
  if (/\/improvement\//.test(String(url))) {
    return { ok: false, status: 503, json: async () => ({ error: { code: 'improvement_not_configured', message: 'Cần cấu hình API_IMPROVEMENT_DB.' } }) };
  }
  return { ok: true, status: 200, json: async () => ({}) };
};

/* Thứ không được lộ ra ở bốn tab chính. Chỉ xét chữ người dùng nhìn thấy: mã nội bộ vẫn được
   phép nằm trong thuộc tính data-* để nút bấm biết mình thao tác trên bản ghi nào. */
const TECHNICAL = [/\/improvement\//, /\b(?:GET|POST) \//, /\bfb_op_\d/, /\bgap_[a-z0-9]{4,}/,
  /\blesson_\d/, /\bskill_\d/, /llm_judge/, /\bbao_hanh\b/, /Tín hiệu máy/, /\[J\d{2}\//];
const visibleText = html => html.replace(/<[^>]*>/g, ' ');
const leaks = html => [
  ...TECHNICAL.filter(re => re.test(visibleText(html))).map(String),
  ...(/class="data-json"/.test(html) ? ['JSON thô'] : []),
];

module.exports = async function run() {
  const s = suite('Bài học & Cải tiến');
  const server = makeServer();
  const app = createApp({ fetchImpl: server, pathname: '/workspace/learning' });
  await sleep(400);

  /* ── Kiến trúc: bốn tab chính + Nâng cao, không thêm trang tổng quan ── */
  let html = app.html();
  s.check('bốn tab theo công việc', app, ['Cần xử lý', 'Phản hồi', 'Bài học tư vấn', 'Cải tiến đã áp dụng', 'Nâng cao']);
  const tabKeys = [...html.matchAll(/class="ops-tab[^"]*" data-v10-learning="([a-z]+)"/g)].map(m => m[1]);
  s.assert('đúng bốn tab chính, theo thứ tự',
    tabKeys.join(',') === 'todo,feedback,lessons,applied', tabKeys.join(','));
  s.assert('không còn sáu tab kỹ thuật cũ',
    !/data-v10-learning="(?:proposals|gaps|exemplar|reflection|ab)"/.test(html));
  s.assert('không có trang tổng quan hay dashboard', !/Tổng quan|dashboard/i.test(html));

  /* ── Cần xử lý: mặc định, tự đọc dữ liệu thật ── */
  s.assert('mở trang là đọc phản hồi chưa xem',
    app.called('GET', '/improvement/feedback\\?.*status=pending'), app.lastCalls(5).join(' | '));
  s.assert('mở trang là đọc câu hỏi và bài học',
    app.called('GET', '/improvement/gaps') && app.called('GET', '/improvement/lessons'));
  s.assert('câu hỏi agent chưa trả lời được hiện kèm số lần gặp',
    html.includes('Câu hỏi agent chưa trả lời được') && html.includes('Điều kiện bảo hành máy lọc không khí là gì?')
    && html.includes('gặp 3 lần'), html.slice(0, 300));
  s.assert('chủ đề hiện bằng chữ, không phải mã', html.includes('Bảo hành'));
  s.assert('câu hỏi đã xử lý không còn nằm trong việc cần làm',
    !html.includes('Đơn COD trên 2 triệu xác nhận trong bao lâu?'));
  s.assert('phản hồi chưa xem hiện ở việc cần làm',
    html.includes('Phản hồi chưa xem') && html.includes('Gợi ý chốt đơn chưa phù hợp'));
  s.assert('phản hồi đã thành bài học không bị đưa lại vào việc cần làm',
    !html.includes('khách tên [đã ẩn] phải hỏi lại hai lần'));
  s.assert('mục ưu tiên cao hiện trước',
    html.indexOf('Điều kiện bảo hành máy lọc') < html.indexOf('Gợi ý chốt đơn chưa phù hợp'));
  s.assert('có bộ lọc kèm số lượng thật', html.includes('Tất cả (2)') && html.includes('Câu hỏi chưa trả lời (1)'));
  s.assert('tab Cần xử lý không lộ chi tiết kỹ thuật', leaks(html).length === 0, leaks(html).join(' '));

  app.click({ appAction: 'c5-todo-filter', value: 'gap' }); await sleep(100);
  html = app.html();
  s.assert('lọc nhóm câu hỏi chỉ còn câu hỏi',
    html.includes('Điều kiện bảo hành máy lọc') && !html.includes('Gợi ý chốt đơn chưa phù hợp'));
  app.click({ appAction: 'c5-todo-filter', value: 'all' }); await sleep(100);

  app.click({ appAction: 'c5-fb-status', pid: 'fb_op_2', value: 'triaged' }); await sleep(300);
  s.assert('đánh dấu đã xem gửi POST .../status',
    app.called('POST', '/improvement/feedback/fb_op_2/status'));

  /* Từ việc cần làm sang đúng chỗ xử lý */
  app.click({ appAction: 'c5-go', value: 'gaps', pid: 'gap_bh01' }); await sleep(400);
  html = app.html();
  s.assert('nút Xem mở đúng câu hỏi trong khu vực Nâng cao',
    app.called('GET', '/improvement/gaps/gap_bh01') && html.includes('Phản hồi liên quan') && html.includes('Số lần gặp'),
    html.slice(0, 200));

  /* ── Phản hồi: gửi được ngay, chi tiết phụ thu gọn ── */
  app.click({ v10Learning: 'feedback' }); await sleep(300);
  s.assert('mở tab Phản hồi là gọi GET /improvement/feedback',
    app.called('GET', '/improvement/feedback'), app.lastCalls(3).join(' | '));
  html = app.html();
  s.assert('danh sách hiện phản hồi thật của máy chủ',
    html.includes('Agent thiếu thông tin') && html.includes('sale-01')
    && html.includes('Agent không trả lời được'), html.slice(0, 200));
  s.assert('trạng thái phản hồi bằng chữ dễ hiểu', html.includes('Đã thành bài học'));
  s.assert('mở phản hồi xem được câu hỏi và cách xử lý của nhân viên',
    html.includes('Xem phản hồi') && html.includes('Điều kiện bảo hành máy lọc không khí là gì?')
    && html.includes('Tra chính sách bảo hành đang hiệu lực.') && !html.includes('conversation:c-1001#turn:m-9'));
  s.assert('ba câu hỏi chính hiện ngay',
    html.includes('Vấn đề gặp phải') && html.includes('Chuyện gì đã xảy ra?') && html.includes('Agent nên làm gì?'));
  s.assert('trường phụ được thu gọn', /<details[^>]*>[\s\S]*?Thêm chi tiết[\s\S]*?c5-fb-severity[\s\S]*?c5-fb-conv[\s\S]*?<\/details>/.test(html));
  s.assert('nút gửi rõ nghĩa, không nhắc tới máy chủ hay JSON',
    html.includes('Gửi phản hồi') && !html.includes('Gửi lên máy chủ') && !html.includes('c5-fb-export'));
  s.assert('tab Phản hồi không lộ chi tiết kỹ thuật', leaks(html).length === 0, leaks(html).join(' '));
  s.assert('không còn nhãn nháp cục bộ hay lời hứa chưa có endpoint',
    !html.includes('Nháp cục bộ') && !html.includes('chưa có endpoint tiếp nhận'));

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

  app.click({ appAction: 'c5-fb-filter', value: 'answer_rating' }); await sleep(300);
  s.assert('lọc theo loại gọi lại API với tham số kind',
    app.called('GET', '/improvement/feedback\\?.*kind=answer_rating'), app.lastCalls(2).join(' | '));
  s.assert('phản hồi 👎 hiện đúng', app.html().includes('Đánh giá câu trả lời'));
  app.click({ appAction: 'c5-fb-filter', value: '' }); await sleep(300);

  /* ── Bài học tư vấn: bài học và hội thoại mẫu, viết bằng ngôn ngữ nghiệp vụ ── */
  app.click({ v10Learning: 'lessons' }); await sleep(300);
  s.assert('mở tab Bài học tư vấn là gọi GET /improvement/lessons',
    app.called('GET', '/improvement/lessons'), app.lastCalls(3).join(' | '));
  html = app.html();
  s.assert('danh sách bài học thật với số lần gặp',
    html.includes('Không hỏi lại thông tin khách đã cung cấp') && html.includes('Dùng sai thông tin đã có')
    && html.includes('gặp 3 lần'));
  app.click({ appAction: 'c5-les-open', pid: 'lesson_1' }); await sleep(300);
  html = app.html();
  s.assert('chi tiết bài học dùng ngôn ngữ nghiệp vụ',
    app.called('GET', '/improvement/lessons/lesson_1') && html.includes('Tình huống')
    && html.includes('Nên làm') && html.includes('Áp dụng khi') && html.includes('Không áp dụng khi'),
    html.slice(0, 160));
  s.assert('chi tiết bài học không hiện checklist kỹ thuật',
    !html.includes('Cổng an toàn trước khi áp dụng') && !html.includes('no_guardrail_change'));
  s.assert('có nút đề xuất thành kỹ năng khi đã qua cổng', html.includes('Đề xuất thành kỹ năng'));
  app.click({ appAction: 'c5-les-promote' }); await sleep(400);
  s.assert('đề xuất gửi POST .../promote',
    app.called('POST', '/improvement/lessons/lesson_1/promote'));
  html = app.html();
  s.assert('kỹ năng ứng viên hiện ra kèm ô duyệt',
    html.includes('Kỹ năng ứng viên') && html.includes('c5-skill-note'));
  s.assert('kỹ năng ứng viên đọc được như các bước, không phải JSON',
    html.includes('Các bước') && html.includes('1. Đọc tóm tắt cuộc gọi trước khi hỏi') && !html.includes('class="data-json"'));
  s.assert('nói rõ duyệt xong vẫn chưa có hiệu lực', html.includes('chưa có hiệu lực'));
  app.input({ __id: 'c5-skill-note', appInput: 'c5-skill-note', __value: 'Khớp quy trình hiện tại.' });
  app.click({ appAction: 'c5-skill-review', pid: 'skill_1' }); await sleep(400);
  const reviewed = app.callsMatching('/improvement/skills/skill_1/review').filter(c => c.method === 'POST');
  s.assert('duyệt kỹ năng gửi đúng quyết định và người duyệt',
    reviewed.length === 1 && reviewed[0].body.decision === 'approved'
    && reviewed[0].body.reviewer_id === 'sale-01', JSON.stringify(reviewed[0] && reviewed[0].body));
  s.assert('tab Bài học tư vấn không lộ chi tiết kỹ thuật', leaks(app.html()).length === 0, leaks(app.html()).join(' '));

  app.click({ appAction: 'c5-learn-view', value: 'examples' }); await sleep(300);
  s.assert('hội thoại mẫu đọc từ máy chủ',
    app.called('GET', '/improvement/exemplars') && app.html().includes('Khách băn khoăn về giá')
    && app.html().includes('Khách quay lại sau phiên tư vấn'));
  s.assert('nói rõ hội thoại mẫu nào agent đang dùng',
    app.html().includes('Đang áp dụng') && app.html().includes('Chưa áp dụng'));
  app.click({ appAction: 'c5-ex-select', pid: 'ex_1' }); await sleep(200);
  html = app.html();
  s.assert('hội thoại mẫu hiện các bước, không phải JSON',
    html.includes('Các bước nên làm') && html.includes('Xác nhận nhu cầu trước khi báo giá')
    && !html.includes('class="data-json"'));
  app.click({ appAction: 'c5-ex-select', pid: 'ex_2' }); await sleep(200);
  s.assert('hội thoại mẫu chưa áp dụng nói rõ agent chưa dùng tới',
    app.html().includes('chưa được áp dụng cho agent'));
  s.assert('không có nút kích hoạt giả trên giao diện',
    !/data-app-action="c5-(?:ex-activate|release-activate)"/.test(app.html()));

  /* ── Cải tiến đã áp dụng: đọc bản phát hành và câu hỏi đã xử lý thật ── */
  app.click({ v10Learning: 'applied' }); await sleep(100);
  app.click({ appAction: 'c5-ov-reload' }); await sleep(400);
  html = app.html();
  s.assert('đọc bản phát hành thật', app.called('GET', '/improvement/releases'));
  s.assert('kỹ năng vừa duyệt hiện ở nhóm chờ phát hành',
    html.includes('Đã duyệt, chờ phát hành') && html.includes('Không hỏi lại thông tin khách đã cung cấp')
    && html.includes('Chờ phát hành'), html.slice(0, 300));
  s.assert('bản đang áp dụng chưa có kỹ năng nào thì nói đúng như vậy',
    html.includes('chưa có cách xử lý mới nào') && html.includes('Kèm 1 hội thoại mẫu'));
  s.assert('câu hỏi đã có câu trả lời hiện kèm ghi chú xử lý',
    html.includes('Đơn COD trên 2 triệu xác nhận trong bao lâu?') && html.includes('Đã bổ sung mốc 4 giờ làm việc.'));
  s.assert('tab Cải tiến đã áp dụng không lộ chi tiết kỹ thuật', leaks(html).length === 0, leaks(html).join(' '));

  /* ── Nâng cao: chức năng quản trị còn nguyên, chỉ được chuyển chỗ ── */
  app.click({ v10Learning: 'advanced' }); await sleep(300);
  html = app.html();
  s.check('bốn khu vực quản trị', app, ['Duyệt đề xuất', 'Câu hỏi thiếu tài liệu', 'Bản phát hành', 'Thử nghiệm A/B']);
  s.assert('nói rõ đây là khu vực của người phụ trách', html.includes('người phụ trách chất lượng'));

  app.click({ appAction: 'c5-adv', value: 'gaps' }); await sleep(300);
  app.click({ appAction: 'c5-gap-filter', value: 'open' }); await sleep(300);
  s.assert('danh sách câu hỏi thiếu tài liệu từ máy chủ',
    app.called('GET', '/improvement/gaps') && app.html().includes('Điều kiện bảo hành máy lọc không khí là gì?'));
  app.click({ appAction: 'c5-gap-open', pid: 'gap_bh01' }); await sleep(300);
  html = app.html();
  s.assert('ô nhập nguồn tài liệu và lý do xử lý có thật',
    html.includes('c5-gap-sources') && html.includes('c5-gap-note'));
  const before = app.callsMatching('/resolve').length;
  app.input({ __id: 'c5-gap-note', appInput: 'c5-gap-note', __value: 'Đã bổ sung tài liệu bảo hành.' });
  app.click({ appAction: 'c5-gap-resolve' }); await sleep(200);
  s.assert('khép câu hỏi không có nguồn chính thức thì không gọi API',
    app.callsMatching('/resolve').length === before);
  app.input({ __id: 'c5-gap-sources', appInput: 'c5-gap-sources', __value: 'dataset/btc/policy/chinh-sach-bao-hanh.md#BH-01' });
  app.click({ appAction: 'c5-gap-resolve' }); await sleep(400);
  const resolved = app.callsMatching('/improvement/gaps/gap_bh01/resolve').filter(c => c.method === 'POST');
  s.assert('khép câu hỏi gửi nguồn, lý do và yêu cầu sinh ca kiểm thử',
    resolved.length === 1 && resolved[0].body.policy_source_refs.length === 1
    && resolved[0].body.add_regression_case === true && resolved[0].body.resolved_by === 'sale-01',
    JSON.stringify(resolved[0] && resolved[0].body));
  s.assert('khép câu hỏi đang mở tự chuyển sang bản ghi đã xử lý',
    app.html().includes('Đã xử lý') && !app.html().includes('Không đọc được danh sách')
    && !app.called('GET', '/improvement/gaps/null'));
  app.click({ appAction: 'c5-gap-filter', value: 'resolved' }); await sleep(300);
  app.click({ appAction: 'c5-gap-open', pid: 'gap_cod02' }); await sleep(300);
  html = app.html();
  s.assert('câu hỏi đã xử lý có tóm tắt nguồn và bước kiểm tra lại',
    html.includes('Đã đối chiếu 1 nguồn chính sách chính thức')
    && html.includes('Đã lưu câu hỏi để kiểm tra lại và tránh lặp lỗi'));
  s.assert('chi tiết câu hỏi không lộ đường dẫn và JSON hồi quy',
    !html.includes('knowledge_regression') && !html.includes('quy-trinh-cod-hoan-hang.md#COD-01'));
  s.assert('câu hỏi đã xử lý không còn form khép lại', !html.includes('c5-gap-sources'));
  s.assert('khu vực quản trị cũng không còn tên endpoint', !/(?:GET|POST) \/improvement/.test(html));

  app.click({ appAction: 'c5-adv', value: 'releases' }); await sleep(300);
  html = app.html();
  s.assert('bản phát hành và cảnh báo phải khởi động lại',
    html.includes('c5-v1') && html.includes('khởi động lại máy chủ') && html.includes('Đang áp dụng'));

  app.click({ appAction: 'c5-adv', value: 'ab' }); await sleep(300);
  s.assert('mở Thử nghiệm A/B là gọi GET /improvement/experiments',
    app.called('GET', '/improvement/experiments'), app.lastCalls(3).join(' | '));
  html = app.html();
  s.assert('danh sách vòng A/B thật', html.includes('Vòng 1 · xử lý phản đối'));
  s.assert('ngưỡng cổng chất lượng được công bố', html.includes('Ngưỡng cổng chất lượng'));
  s.assert('không giả lập tiến độ', !/\d+%\s*(hoàn tất|đang chạy)/.test(html));
  app.click({ appAction: 'c5-exp-select', pid: 'exp_1' }); await sleep(200);
  html = app.html();
  s.assert('kết quả hai nhánh hiện số thật và chênh lệch',
    html.includes('Hoàn thành nhiệm vụ') && html.includes('15,38% → 9,23%') && html.includes('điểm %'));
  s.assert('cổng chất lượng nói rõ không đạt và vì sao',
    html.includes('Không đạt') && html.includes('Hoàn thành nhiệm vụ xấu đi 6,15 điểm %'));
  s.assert('nói rõ cách xử lý chưa đủ điều kiện áp dụng', html.includes('Cách xử lý mới chưa đạt điều kiện áp dụng'));
  s.assert('chi tiết A/B không hiện mã chỉ số, mã băm và đường dẫn báo cáo',
    !html.includes('task_success_rate') && !html.includes('Mã băm bộ dữ liệu') && !html.includes('runs/c5/round0/report.json'));
  app.click({ appAction: 'c5-exp-select', pid: 'exp_2' }); await sleep(200);
  s.assert('vòng chưa có số liệu thì nói đúng như vậy', app.html().includes('Chưa có số liệu nào'));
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
  await sleep(300);
  s.assert('tab mặc định báo lỗi thật khi máy chủ trả 503, không có dữ liệu giả',
    down.html().includes('Không tải được việc cần xử lý') && !down.html().includes('Tất cả ('),
    down.html().slice(0, 200));
  down.click({ v10Learning: 'feedback' }); await sleep(300);
  s.assert('tab Phản hồi báo lỗi thật', down.html().includes('Không đọc được phản hồi'));
  down.click({ v10Learning: 'applied' }); await sleep(300);
  s.assert('tab Cải tiến đã áp dụng báo lỗi thật', down.html().includes('Không tải được cải tiến'));
  s.collectErrors(down);
  down.restore();

  return s.report();
};

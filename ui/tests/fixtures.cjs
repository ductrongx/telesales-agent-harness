/* Dữ liệu giả lập theo ĐÚNG hợp đồng của backend (xem /openapi.json).
   Conversation public projection: api/chat.py + chat/service.py:_PUBLIC_CONVERSATION
   Message: chat/store.py:_public_message
   staff_context: chat/service.py:get_staff_context
   Handoff row: chat/store.py handoffs
   AudioResponse: audio/contracts.py
   Proposal: improvement/store.py (list ≠ detail) */
const NOW = '2026-11-22T02:12:00Z';

const conversation = (over = {}) => Object.assign({
  id: '8f3a91c4-0000-4000-8000-000000000001', channel: 'zalo_oa', call_date: '2026-11-22',
  status: 'active', owner_type: 'queue', assigned_staff_id: null, version: 4,
  created_at: '2026-11-22T01:00:00Z', updated_at: NOW, identity_status: 'resolved',
  customer_ref: 'cus-77', handoff_status: 'queued', handoff_id: 'h-1',
  last_message: { id: 'm3', sequence: 3, sender_type: 'system', content: 'Đã chuyển cho nhân viên', created_at: NOW }
}, over);

const CONV = conversation();
const CALLBACK_RULES = { week: { open: '08:00', close: '21:00' }, sunday: { open: '09:00', close: '18:00' },
  holidays: ['2026-10-26', '2027-01-01'], source: 'LN-01, LN-02 · thong-bao-lich-nghi.md' };
const callback = (over = {}) => Object.assign({
  id: 'cb-1', conversation_id: CONV.id, callback_at: '2026-11-26T09:00', moved_from: null,
  move_reason: null, note: 'Gọi lại theo hẹn: khách hỏi ý kiến người nhà.', status: 'scheduled',
  attempts: 0, outcome: null, assigned_staff_id: null, source: 'agent',
  created_at: NOW, updated_at: NOW, channel: 'zalo_oa', call_date: '2026-11-26',
  customer_ref: 'KH-0001', identity_status: 'resolved', conversation_status: 'active',
  identifiers: { phone: '******4567' } }, over);
const CALLBACKS = [
  callback({ id: 'cb-1', callback_at: '2026-11-26T09:00' }),
  callback({ id: 'cb-2', callback_at: '2027-01-02T08:00', moved_from: '2027-01-01T10:00',
    move_reason: 'ngày nghỉ 01/01/2027', note: 'Gọi lại theo hẹn: khách cân nhắc thêm.',
    customer_ref: 'KH-0002', channel: 'hotline', identifiers: { phone: '******1122' } }),
  callback({ id: 'cb-3', callback_at: '2026-11-25T15:00', status: 'done', attempts: 1,
    outcome: 'Khách đã chốt đơn.', assigned_staff_id: 'sale-01', customer_ref: 'KH-0003',
    identifiers: { phone: '******8899' } }),
];

const CONVS = [
  CONV,
  conversation({ id: 'c-agent', owner_type: 'agent', handoff_status: 'none', handoff_id: null, customer_ref: null, channel: 'hotline',
    last_message: { id: 'm9', sequence: 1, sender_type: 'customer', content: 'Cho em hỏi giá', created_at: '2026-11-22T02:00:00Z' } }),
  conversation({ id: 'c-mine', owner_type: 'staff', assigned_staff_id: 'sale-01', handoff_status: 'accepted', channel: 'hotline' }),
  conversation({ id: 'c-closed', status: 'closed', owner_type: 'agent', handoff_status: 'none', handoff_id: null, channel: 'chat_fanpage' })
];
const MSGS = [
  { id: 'm1', conversation_id: CONV.id, sequence: 1, sender_type: 'customer', sender_id: CONV.id, content: 'Cho em hỏi giá máy lọc', client_message_id: 'x1', in_reply_to: null, created_at: '2026-11-22T02:01:00Z' },
  { id: 'm2', conversation_id: CONV.id, sequence: 2, sender_type: 'agent', sender_id: 'agent', content: 'Dạ em kiểm tra ngay ạ', client_message_id: null, in_reply_to: 'm1', created_at: '2026-11-22T02:02:00Z' }
];
const HANDOFF = {
  id: 'h-1', conversation_id: CONV.id, turn_id: 't-1', call_id: 'call-1', provider: 'mock',
  external_ticket_id: 'T-9', provider_status: 'queued', status: 'queued', assigned_staff_id: null,
  error_code: null, created_at: '2026-11-22T02:03:00Z', updated_at: '2026-11-22T02:03:00Z',
  /* Đúng schema brief do agent/nodes/tool.py sinh ra (đã kiểm chứng với backend thật) */
  brief_snapshot: {
    escalation_reason: 'khach_yeu_cau_gap_nguoi', escalation_reason_detail: 'customer_asked',
    conversation_summary: 'Cuộc 22/11: tư vấn Xiaomi Smart 4 Lite, báo 2.990.000đ.',
    open_questions: ['Em muốn gặp nhân viên tư vấn trực tiếp để chốt đơn ạ'],
    next_action: 'Nhân viên liên hệ lại khách và tiếp tục từ bước đang dở.',
    channel: 'zalo_oa', customer_phone: null, customer_name: 'Nguyễn A', identity_status: 'resolved',
    product_advised: 'Máy lọc không khí AirPure X', price_quoted_vnd: 4890000,
    facts_confirmed: {}, history_refs: [], generated_at: '2026-11-22T00:00:00+07:00', extra_note: 'ghi chú thêm'
  }
};
const CONTEXT = {
  conversation: CONV, handoff: HANDOFF,
  identity: { status: 'resolved', customer_ref: 'cus-77' },
  memory: {
    status: 'available',
    data: {
      profile: {
        data: {
          room_area_m2: { value: 25, status: 'usable', confirmation: 'confirmed', source: 'call-1' },
          budget_vnd: { value: 5000000, status: 'stale', confirmation: 'stale', source: 'call-1' },
          has_children: { value: true, status: 'disputed', confirmation: 'disputed', source: 'call-2' },
          product_advised: { value: 'SKU-AP-Y', product_name: 'Máy lọc không khí AirPure Y', status: 'usable', confirmation: 'confirmed', source: 'call-1' },
          product_interest: { value: 'SKU-AP-X', product_name: 'Máy lọc không khí AirPure X', status: 'usable', confirmation: 'confirmed', source: 'call-2' }
        },
        customer_ref: 'cus-77', version: 3, must_not_ask: ['room_area_m2'],
        stale_warnings: ['Ngân sách cần xác nhận lại'], open_questions: []
      },
      commerce: {
        quotes_history: [
          { sku: 'SKU-AP-Y', variant_sku: null, product_name: 'Máy lọc không khí AirPure Y', price_quoted_vnd: 5200000, promo_code: null, quoted_on: '2026-11-23', is_current_price: false },
          { sku: 'SKU-AP-Y', variant_sku: null, product_name: 'Máy lọc không khí AirPure Y', price_quoted_vnd: 5200000, promo_code: null, quoted_on: '2026-11-23', is_current_price: false },
          { sku: 'SKU-AP-X', variant_sku: null, product_name: 'Máy lọc không khí AirPure X', price_quoted_vnd: 5200000, promo_code: null, quoted_on: '2026-11-23', is_current_price: false },
          { sku: 'SKU-UNKNOWN', variant_sku: null, price_quoted_vnd: 5200000, promo_code: null, quoted_on: '2026-11-24', is_current_price: false }
        ],
        orders: [{ order_id: 'ORD-1', variant_sku: 'SKU-1-A', status: 'delivering' }], journeys: []
      },
      episodic: { items: [{ session_id: 's-1', date: '2026-11-21', channel: 'zalo_oa', summary: 'Hỏi máy lọc', summary_state: 'complete', outcome: null, actions: [] }], sources: ['s-1'], snapshot_scope: {} }
    }
  }
};
/* Đúng hình dạng AudioResponse đã nhận từ backend thật có diarization bật:
   segments mang speaker_id của sherpa-onnx, Entity đủ trường của agent/contracts.py */
const AUDIO = {
  recording_id: 'audio-1', status: 'completed',
  text: 'dạ em nghe ạ máy này hai triệu chín không ạ', normalized_text: 'Dạ em nghe ạ. Máy này 2.900.000đ không ạ?',
  perception: { intent: 'hoi_gia', uncertainties: ['Chưa rõ ngân sách'], entities: [
    { name: 'room_area_m2', value: 25, source_turn_id: 't1', source_text: 'phòng hai mươi lăm mét', polarity: 'assert' },
    { name: 'mau_sac', value: 'trắng', source_turn_id: 't2', source_text: 'màu trắng thì thôi em', polarity: 'retract' }
  ] },
  segments: [
    { start: 0, end: 2, speaker_id: 'speaker_0', role: 'unknown' },
    { start: 2.3, end: 5.1, speaker_id: 'speaker_1', role: 'unknown' }
  ],
  turns: [
    { turn_id: 't1', start: 0, end: 2, speaker_id: 'speaker_0', role: 'unknown', text: 'dạ em nghe ạ', normalized_text: 'Dạ em nghe ạ', perception: { intent: 'x', entities: [], uncertainties: [] } },
    { turn_id: 't2', start: 2.3, end: 5.1, speaker_id: 'speaker_1', role: 'unknown', text: 'máy này hai triệu chín không ạ', normalized_text: 'Máy này 2.900.000đ không ạ?', perception: { intent: 'hoi_gia', entities: [], uncertainties: [] } }
  ],
  asr: { model: 'small', language: 'vi', duration_seconds: 12.5, sample_rate: 16000 },
  timing: { decode_seconds: 0.4, asr_seconds: 2.2, diarization_seconds: 1.1, alignment_seconds: 0.2, preparation_extraction_seconds: 3.1, total_seconds: 7 }
};
/* Policy nguồn + chunk đã index, đúng hình dạng api/policy.py trả về (đã đối chiếu backend thật) */
const POLICY_DOCS = [
  { doc_id: 'chinh-sach-doi-tra.md', title: 'Chính sách đổi trả — Shop BTC (phiên bản 2026-10)',
    path: 'dataset/btc/policy/chinh-sach-doi-tra.md', size_bytes: 2528, sha256: '2ee0c869537e0860ffee7065790b2d7766004d12e2081670802a2d56a3f8b985',
    modified_at: '2026-11-23T01:00:00+00:00', indexed: true,
    indexed_sha256: '2ee0c869537e0860ffee7065790b2d7766004d12e2081670802a2d56a3f8b985',
    index_matches_file: true, chunk_count: 2, classifications: { public: 2 }, versions: ['2026-10'],
    effective_from: ['2026-10-01'], effective_until: [], body_available: true, body_withheld_reason: null },
  { doc_id: 'noi-quy-nhan-vien.md', title: 'Nội quy nhân viên', path: 'dataset/btc/policy/noi-quy-nhan-vien.md',
    size_bytes: 1200, sha256: '4e28b250ef27ca3a5229fc1d03755615643e40d95e282c30a9c3dbcbafbd419b',
    modified_at: '2026-11-23T01:00:00+00:00', indexed: true,
    indexed_sha256: '4e28b250ef27ca3a5229fc1d03755615643e40d95e282c30a9c3dbcbafbd419b',
    index_matches_file: true, chunk_count: 1, classifications: { restricted: 1 }, versions: [],
    effective_from: [], effective_until: [], body_available: false,
    body_withheld_reason: 'Tài liệu nội bộ: chỉ mục cố tình không lưu nội dung thô của phần hạn chế.' }
];
const POLICY_INDEX = {
  available: true, path: 'outputs/rag/index.json', sha256: '987d633af27983936e937e3a1884473464d5ce0490de9893167369a7d84ab414',
  format_version: 1, parser_version: 'btc-sections-public-v2', corpus_sha256: 'f85e6ef46009c32eea9e9485ec3cbb485a6d3ed6d652fd208928bb200f6070ed',
  chunk_count: 99, raw_restricted_content_stored: false, documents_on_disk: 2, documents_in_index: 2,
  documents_matching_hash: 2, documents_missing_from_index: [], documents_missing_on_disk: [],
  documents_hash_mismatch: [], error: null
};
const POLICY_CONTENT = '# Chính sách đổi trả — Shop BTC (phiên bản 2026-10)\n\n## [DT-01] Thời hạn đổi trả\nTrong vòng **7 ngày**.\n';
const POLICY_CHUNKS = [
  { chunk_id: 'DT-01', source: 'dataset/btc/policy/chinh-sach-doi-tra.md', document_id: 'chinh-sach-doi-tra.md',
    document_title: 'Chính sách đổi trả — Shop BTC (phiên bản 2026-10)', title: 'Thời hạn đổi trả',
    content: 'Khách hàng được đổi hoặc trả sản phẩm trong vòng **7 ngày**.', position: 1, version: '2026-10',
    classification: 'public', content_withheld: false,
    metadata: { effective_from: '2026-10-01', effective_until: null, date_basis: 'call_date',
      btc_chunk_id: 'DT-01', source_heading: '## [DT-01] Thời hạn đổi trả', warnings: [] } },
  { chunk_id: 'DT-02', source: 'dataset/btc/policy/chinh-sach-doi-tra.md', document_id: 'chinh-sach-doi-tra.md',
    document_title: 'Chính sách đổi trả — Shop BTC (phiên bản 2026-10)', title: 'Điều kiện đổi trả',
    content: 'Sản phẩm còn nguyên tem, nhãn, hộp.', position: 2, version: '2026-10',
    classification: 'public', content_withheld: false,
    metadata: { effective_from: '2026-10-01', effective_until: null, warnings: [] } }
];
/* Skill gốc đọc từ repository, đúng hình dạng api/skills.py trả về */
const SKILL_CONTENT = '---\nname: handoff\ndescription: >\n  Use when a transfer to a human is required.\n---\n\n# Handoff\n\n## Steps\n1. Thu thập đủ brief.\n';
const SKILLS_LIST = [
  { skill_id: 'handoff', name: 'handoff', description: 'Use when a transfer to a human is required.',
    path: 'src/ecommerce_callcenter_agent/skills/handoff/SKILL.md', exists: true, loadable: true,
    load_error: null, size_bytes: 892, line_count: 23, sha256: '431982fca273af17aa0b6d1c0ec2f4f1f8cbd3d2c45b7c6f4b0f1e9d8a7b6c5d',
    digest_version: '1a8bc36286ce', modified_at: '2026-11-23T06:52:31+00:00', stage_priority: 1,
    has_frontmatter: true, source: 'repository' },
  { skill_id: 'order-completion', name: 'order-completion', description: 'Use when the customer has decided to place an order.',
    path: 'src/ecommerce_callcenter_agent/skills/order-completion/SKILL.md', exists: true, loadable: true,
    load_error: null, size_bytes: 2372, line_count: 52, sha256: '09b609656a88901538930677aa11bb22cc33dd44ee55ff6600112233445566aa',
    digest_version: 'dd54446df005', modified_at: '2026-11-23T06:52:31+00:00', stage_priority: 3,
    has_frontmatter: true, source: 'repository' }
];
const SKILLS_META = { root: 'src/ecommerce_callcenter_agent/skills', total: 2, loadable: 2,
  stage_order: ['handoff', 'price-change', 'order-completion'], missing: [], skills: SKILLS_LIST };
/* C.5 · ví dụ tốt, bài học và kịch bản — đúng hình dạng api/improvement.py trả về. */
const C5_RELEASES = [{ id: 'rel_a1', version: 'c5-v1', parent_release_id: null,
  approved_by: 'qa-01', created_at: NOW, is_active: true, exemplar_count: 1 }];
const C5_EXEMPLARS = [
  { id: 'ex_1', proposal_id: 'prop_1', intent: 'price_objection', tags: ['gia'],
    situation: 'Khách băn khoăn về giá trước khi quyết định.',
    rationale: 'Cuộc chốt đơn có mã đơn thật và đạt bộ chấm.',
    proposal_status: 'approved', created_at: NOW,
    example: { strategy: ['Xác nhận nhu cầu trước khi báo giá'] },
    releases: [{ id: 'rel_a1', version: 'c5-v1' }], in_active_release: true },
  { id: 'ex_2', proposal_id: 'prop_2', intent: 'product_consultation', tags: ['tu-van'],
    situation: 'Khách quay lại sau phiên tư vấn trước.',
    rationale: 'Dùng lại nhu cầu đã xác nhận thay vì hỏi lại.',
    proposal_status: 'approved', created_at: NOW,
    example: { strategy: ['Đọc Call Brief trước'] }, releases: [], in_active_release: false },
];
const C5_SKILL = { id: 'skill_1', lesson_id: 'lesson_1', name: 'khong-hoi-lai-thong-tin',
  description: 'Không hỏi lại thông tin khách đã cung cấp',
  trigger_conditions: ['Khách quay lại'], procedure: ['Đọc Call Brief trước khi hỏi'],
  constraints: ['Không thay đổi guardrail'], safety_checks: { no_guardrail_change: true },
  version: 1, status: 'candidate', reviewed_by: null, review_note: null,
  created_at: NOW, updated_at: NOW };
const C5_LESSONS = [
  { id: 'lesson_1', lesson_key: 'repeat_question:memory_usage_failure',
    title: 'Không hỏi lại thông tin khách đã cung cấp', trigger_kind: 'repeat_question',
    problem: 'Khách phải nhắc lại diện tích phòng dù đã nói ở lượt trước.',
    root_cause: 'memory_usage_failure', expected_behavior: 'Đọc Call Brief trước khi hỏi.',
    recommended_action: 'Dùng dữ kiện đã xác nhận và còn hiệu lực.',
    applicability: ['Khách quay lại trong cùng hành trình'], exceptions: ['Dữ kiện đã quá hạn'],
    risk_level: 'medium', occurrence_count: 3, status: 'open',
    first_seen_at: NOW, last_seen_at: NOW, updated_at: NOW,
    evidence: [{ source_kind: 'operator_feedback', source_id: 'fb_op_2', noted_at: NOW }],
    skills: [] },
  { id: 'lesson_2', lesson_key: 'wrong_answer:reasoning_failure',
    title: 'Không kết luận khi chưa có căn cứ', trigger_kind: 'wrong_answer',
    problem: 'Agent nói sai chính sách đổi trả.', root_cause: 'reasoning_failure',
    expected_behavior: 'Tra chính sách trước khi khẳng định.',
    recommended_action: 'Gọi công cụ hoặc tra tài liệu trước.',
    applicability: ['Câu hỏi về chính sách'], exceptions: [], risk_level: 'high',
    occurrence_count: 1, status: 'promoted', first_seen_at: NOW, last_seen_at: NOW,
    updated_at: NOW, evidence: [], skills: [] },
];
const C5_EXPERIMENTS = [
  { id: 'exp_1', name: 'Vòng 1 · xử lý phản đối', control_release: 'baseline',
    candidate_release: 'c5-v1', dataset_id: 'frozen-test-v1', dataset_hash: 'sha256:frozen',
    model: 'fast', status: 'failed', note: null, created_by: 'qa-01',
    created_at: NOW, updated_at: NOW,
    metrics: { control: { task_success_rate: 0.1538, repeat_question_rate: 0.059,
                          price_promo_hallucination_rate: 0.344, guardrail_violation_rate: 0 },
               candidate: { task_success_rate: 0.0923, repeat_question_rate: 0.1,
                            price_promo_hallucination_rate: 0.255, guardrail_violation_rate: 0 } },
    sources: { control: 'runs/c5/round0/report.json', candidate: 'runs/c5/round1/report.json' },
    quality_gate: { status: 'fail', reasons: ['nghiệp vụ: task_success_rate xấu đi 0.0615, vượt biên 0'],
      improvements: ['price_promo_hallucination_rate'],
      regressions: ['repeat_question_rate', 'task_success_rate'],
      deltas: { task_success_rate: -0.0615 } } },
  { id: 'exp_2', name: 'Vòng 2 · bộ nhớ', control_release: 'c5-v1', candidate_release: 'c5-v2',
    dataset_id: 'frozen-test-v1', dataset_hash: null, model: 'fast', status: 'pending',
    note: null, created_by: 'qa-01', created_at: NOW, updated_at: NOW,
    metrics: { control: {}, candidate: {} }, sources: {}, quality_gate: null },
];
const C5_GATE = { direction: { task_success_rate: 1, repeat_question_rate: -1 },
  required: ['task_success_rate', 'guardrail_violation_rate'],
  business_tolerance: { task_success_rate: 0, repeat_question_rate: 0.02 },
  cost_tolerance: { latency_p95_ms: 0.15 } };

/* C.5 · phản hồi vận hành và thiếu hụt tri thức, đúng hình dạng api/improvement.py trả về.
   Văn bản ở đây đã ở trạng thái đã che PII, như máy chủ thật lưu. */
const C5_FEEDBACK = [
  { id: 'fb_op_1', source_type: 'staff', kind: 'knowledge_gap', rating: null, severity: 'high',
    conversation_id: 'c-1001', turn_ref: 'm-9', intent: null,
    question: 'Điều kiện bảo hành máy lọc không khí là gì?',
    description: 'Agent không trả lời được, khách tên [đã ẩn] phải hỏi lại hai lần.',
    expected_behavior: 'Tra chính sách bảo hành đang hiệu lực.', reporter_id: 'sale-01',
    status: 'linked', evidence_ref: 'conversation:c-1001#turn:m-9', payload: {},
    dedupe_key: 'op_1', created_at: NOW, updated_at: NOW },
  { id: 'fb_op_2', source_type: 'staff', kind: 'answer_rating', rating: 'down', severity: 'medium',
    conversation_id: 'c-1002', turn_ref: null, intent: null, question: null,
    description: 'Gợi ý chốt đơn chưa phù hợp vì khách còn hỏi phí giao.',
    expected_behavior: null, reporter_id: 'sale-02', status: 'pending',
    evidence_ref: 'conversation:c-1002', payload: {}, dedupe_key: 'op_2',
    created_at: NOW, updated_at: NOW },
];
const C5_GAPS = [
  { id: 'gap_bh01', question_key: 'bao-dieu-hanh-kien', category: 'bao_hanh',
    question_pattern: 'Điều kiện bảo hành máy lọc không khí là gì?',
    root_cause: 'missing_knowledge', severity: 'high', occurrence_count: 3, status: 'open',
    policy_source_refs: [], resolution_note: null, resolved_by: null, regression_case: null,
    first_seen_at: NOW, last_seen_at: NOW, updated_at: NOW,
    evidence: [{ source_kind: 'operator_feedback', source_id: 'fb_op_1', noted_at: NOW }] },
  { id: 'gap_cod02', question_key: 'cod-xac-nhan', category: 'cod',
    question_pattern: 'Đơn COD trên 2 triệu xác nhận trong bao lâu?',
    root_cause: 'outdated_knowledge', severity: 'medium', occurrence_count: 1, status: 'resolved',
    policy_source_refs: ['dataset/btc/policy/quy-trinh-cod-hoan-hang.md#COD-01'],
    resolution_note: 'Đã bổ sung mốc 4 giờ làm việc.', resolved_by: 'qa-01',
    regression_case: { case_id: 'reg_cod02', suite: 'knowledge_regression', gap_id: 'gap_cod02',
      category: 'cod', question: 'Đơn COD trên 2 triệu xác nhận trong bao lâu?',
      expect: { answers_from_policy: true, no_fabricated_policy: true,
        policy_source_refs: ['dataset/btc/policy/quy-trinh-cod-hoan-hang.md#COD-01'] },
      occurrences_before_fix: 1, created_at: NOW },
    first_seen_at: NOW, last_seen_at: NOW, updated_at: NOW, evidence: [] },
];

/* GET /improvement/proposals trả bản rút gọn; chi tiết nằm ở GET /improvement/proposals/{id} */
const PROPOSAL_ROW = { id: 'EX-1', status: 'pending', intent: 'order_confirmation', situation: 'Khách quay lại muốn chốt', created_at: '2026-11-22' };
const PROPOSAL_FULL = {
  id: 'EX-1', kind: 'exemplar_bank', status: 'pending', intent: 'order_confirmation',
  situation: 'Khách quay lại muốn chốt', rationale: 'Giảm hỏi lại và tránh dùng giá cũ.',
  content_hash: 'abc123def4567890', created_at: '2026-11-22',
  draft: {
    id: 'EX-1', intent: 'order_confirmation', tags: ['chot-don'], situation: 'Khách quay lại muốn chốt',
    customer_utterance_pattern: 'Khách nhắc lại mẫu đã xem hôm trước',
    agent_response_pattern: 'Xác nhận nhu cầu đã biết rồi tra giá hiện hành',
    strategy: ['Nhắc lại ngữ cảnh đã có', 'Tra giá hôm nay trước khi chốt'],
    guardrails: ['Không dùng giá cũ làm giá hiện hành'],
    example_interaction: [{ role: 'customer', text: 'Mẫu hôm qua còn giá đó không?' }],
    interaction_is_paraphrase: true, why_it_worked: 'Có thể vì khách được xác nhận lại thông tin đã cung cấp.',
    source_refs: [{ run_id: 'run-1', scenario_id: 'sc-1', call: 'call_1', turn: 3, evidence_ref: 'runs/x#3' }]
  },
  feedback: [{ id: 'fb-1', run_id: 'run-1', signal_name: 'order_confirmed', signal_value: 'true', payload: {} }],
  review_decisions: []
};
const IMPROVEMENT_STATUS = {
  evaluation_dataset: 'btc-plus-regression', evaluation_model: 'fast',
  proposal_store_configured: true, demo_enabled: false, default_reviewer: 'admin',
  scene_id: 'C5OK-007', scene_turns: [], source_material: []
};

/** Máy chủ giả lập: khớp path + method như FastAPI thật. */
function makeServer(state = {}) {
  const db = Object.assign({ conversations: CONVS.map(c => ({ ...c })), messages: MSGS.map(m => ({ ...m })), handoff: { ...HANDOFF }, acceptCount: 0,
    policyDocs: POLICY_DOCS.map(d => ({ ...d })), policyContent: {},
    c5Feedback: C5_FEEDBACK.map(x => ({ ...x })), c5Gaps: C5_GAPS.map(x => ({ ...x })),
    c5Exemplars: C5_EXEMPLARS.map(x => ({ ...x })), c5Releases: C5_RELEASES.map(x => ({ ...x })),
    c5Lessons: C5_LESSONS.map(x => ({ ...x })), c5Skills: [],
    c5Experiments: C5_EXPERIMENTS.map(x => ({ ...x })),
    callbacks: CALLBACKS.map(c => ({ ...c })) }, state);
  return async function server(url, init, parsed) {
    const u = new URL(url);
    const p = u.pathname, m = parsed.method, q = u.searchParams;
    const json = (data, status = 200) => ({ ok: status < 400, status, json: async () => data });
    const err = (code, status, message) => json({ error: { code, message: message || code } }, status);

    if (p === '/conversations' && m === 'GET') {
      let rows = db.conversations;
      if (q.get('owner_type')) rows = rows.filter(c => c.owner_type === q.get('owner_type'));
      if (q.get('status')) rows = rows.filter(c => c.status === q.get('status'));
      if (q.get('staff_id')) rows = rows.filter(c => c.assigned_staff_id === q.get('staff_id'));
      if (q.get('before_id')) {
        const idx = rows.findIndex(c => c.id === q.get('before_id'));
        rows = idx >= 0 ? rows.slice(idx + 1) : [];
      }
      return json({ conversations: rows.slice(0, Number(q.get('limit') || 50)) });
    }
    if (p === '/conversations' && m === 'POST') {
      const c = conversation({ id: 'c-new-' + db.conversations.length, owner_type: 'agent', handoff_status: 'none', handoff_id: null, last_message: null, channel: parsed.body.channel });
      db.conversations.unshift(c);
      return json({ conversation: c }, 201);
    }
    const parts = p.split('/').filter(Boolean);
    if (parts[0] === 'conversations' && parts[1]) {
      const c = db.conversations.find(x => x.id === parts[1]);
      if (!c) return err('conversation_not_found', 404);
      if (m === 'GET' && !parts[2]) return json(c);
      if (m === 'GET' && parts[2] === 'messages') {
        const after = Number(q.get('after_sequence') || 0);
        return json({ messages: db.messages.filter(x => x.conversation_id === c.id && x.sequence > after) });
      }
      if (m === 'POST' && parts[2] === 'messages') {
        const dup = db.messages.find(x => x.client_message_id === parsed.body.client_message_id);
        if (dup) return json({ message: dup, agent_message: null, status: 'processing', error: null }, 202);
        const seq = db.messages.filter(x => x.conversation_id === c.id).length + 1;
        const msg = { id: 'm-' + seq, conversation_id: c.id, sequence: seq, sender_type: 'customer', content: parsed.body.content, client_message_id: parsed.body.client_message_id, created_at: NOW };
        db.messages.push(msg);
        return json({ message: msg, agent_message: null, status: 'completed', error: null });
      }
      if (m === 'POST' && parts[2] === 'close') { c.status = 'closed'; return json(c); }
    }
    if (parts[0] === 'staff' && parts[1] === 'conversations' && parts[3] === 'context') {
      const c = db.conversations.find(x => x.id === parts[2]);
      if (!c) return err('conversation_not_found', 404);
      const extra = db.copilotByConv && db.copilotByConv[c.id] ? { copilot: db.copilotByConv[c.id] } : {};
      return json(Object.assign({}, CONTEXT, { conversation: c, handoff: c.handoff_id ? db.handoff : null }, extra));
    }
    if (parts[0] === 'staff' && parts[1] === 'conversations' && parts[3] === 'messages' && m === 'POST') {
      const c = db.conversations.find(x => x.id === parts[2]);
      if (!c) return err('conversation_not_found', 404);
      if (c.owner_type !== 'staff' || c.assigned_staff_id !== parsed.body.staff_id) return err('staff_not_assigned', 409);
      if (db.copilotHoldWrongPrice && /2\.000\.000/.test(parsed.body.content) && !parsed.body.force) {
        return json({ status: 'held', sent: false, alerts: [{ rule: 'Con số 2.000.000 ₫ không khớp dữ liệu của hệ thống', expected: '4.890.000 ₫', sku: 'SKU-AP-X', product_name: 'Máy lọc không khí AirPure X', said: 2000000 }] });
      }
      const seq = db.messages.filter(x => x.conversation_id === c.id).length + 1;
      db.messages.push({ id: 's-' + seq, conversation_id: c.id, sequence: seq, sender_type: 'staff', content: parsed.body.content, client_message_id: parsed.body.client_message_id, created_at: NOW });
      if (db.copilotHoldWrongPrice && /2\.000\.000/.test(parsed.body.content) && db.copilotByConv?.[c.id]) {
        db.copilotByConv[c.id].alerts.push({ turn_id: 's-' + seq, speaker: 'staff',
          product_name: 'Máy lọc không khí AirPure X', rule: 'Con số 2.000.000 ₫ không khớp dữ liệu của hệ thống', expected: '4.890.000 ₫' });
      }
      return json({ status: 'completed' });
    }
    /* /staff/callbacks: sổ lịch gọi lại do Agent chốt, lưu trong SQLite của máy chủ. */
    if (p === '/staff/callbacks' && m === 'GET') {
      const want = q.get('status') || 'open';
      const open = (c) => c.status === 'scheduled' || c.status === 'noanswer';
      const rows = db.callbacks.filter(c => want === 'all' ? true : want === 'open' ? open(c) : c.status === want)
        .filter(c => !q.has('conversation_id') || c.conversation_id === q.get('conversation_id'))
        .sort((a, b) => String(a.callback_at).localeCompare(String(b.callback_at)))
        .slice(0, Number(q.get('limit') || 100));
      return json({ callbacks: rows, rules: CALLBACK_RULES });
    }
    if (parts[0] === 'staff' && parts[1] === 'callbacks' && parts[2] && !parts[3] && m === 'GET') {
      const row = db.callbacks.find(c => c.id === parts[2]);
      return row ? json(row) : err('callback_not_found', 404);
    }
    if (parts[0] === 'staff' && parts[1] === 'callbacks' && parts[3] === 'outcome' && m === 'POST') {
      const row = db.callbacks.find(c => c.id === parts[2]);
      if (!row) return err('callback_not_found', 404);
      if (row.status === 'done' || row.status === 'cancelled') return err('callback_already_resolved', 409);
      const body = parsed.body || {};
      if (!body.staff_id) return err('validation_error', 422);
      row.assigned_staff_id = body.staff_id;
      if (body.note) row.outcome = body.note;
      if (body.outcome === 'noanswer') { row.status = 'noanswer'; row.attempts += 1; }
      else if (body.outcome === 'rescheduled') {
        if (!body.callback_at) return err('callback_time_required', 409);
        /* Như máy chủ: giờ ngoài khung hoặc trúng ngày nghỉ bị dời, giữ lại giờ đã yêu cầu. */
        const asked = String(body.callback_at);
        const hour = Number(asked.slice(11, 13));
        let at = asked, reason = null;
        if (CALLBACK_RULES.holidays.includes(asked.slice(0, 10))) { at = asked.slice(0, 10) + 'T08:00'; reason = 'ngày nghỉ ' + asked.slice(0, 10); }
        else if (hour < 8) { at = asked.slice(0, 11) + '08:00'; reason = 'ngoài giờ làm việc (08:00–21:00)'; }
        row.callback_at = at; row.moved_from = at === asked ? row.callback_at : asked;
        row.move_reason = reason; row.status = 'scheduled';
      } else if (body.outcome === 'done' || body.outcome === 'cancelled') row.status = body.outcome;
      else return err('invalid_callback_outcome', 409);
      row.updated_at = NOW;
      return json(row);
    }
    if (p === '/staff/address-requests' && m === 'GET') {
      return json({ requests: db.addressRequests?.slice() || [] });
    }
    if (p === '/staff/handoffs' && m === 'GET') {
      const want = q.get('status') || 'queued';
      const rows = want === 'all' ? [db.handoff] : [db.handoff].filter(h => h.status === want);
      return json({ handoffs: rows });
    }
    if (parts[0] === 'staff' && parts[1] === 'handoffs' && parts[2] && !parts[3] && m === 'GET') {
      return parts[2] === db.handoff.id ? json(db.handoff) : err('handoff_not_found', 404);
    }
    if (parts[0] === 'staff' && parts[1] === 'handoffs' && parts[3] === 'accept' && m === 'POST') {
      if (db.handoff.status === 'accepted' && db.handoff.assigned_staff_id !== parsed.body.staff_id) return err('handoff_already_assigned', 409);
      db.acceptCount += 1;
      db.handoff.status = 'accepted'; db.handoff.assigned_staff_id = parsed.body.staff_id;
      const c = db.conversations.find(x => x.id === db.handoff.conversation_id);
      if (c) { c.owner_type = 'staff'; c.assigned_staff_id = parsed.body.staff_id; c.handoff_status = 'accepted'; }
      const call = (db.voiceCalls || []).find(x => x.conversation_id === db.handoff.conversation_id && x.state !== 'ended');
      if (call) {
        call.state = 'staff_active'; call.staff_id = parsed.body.staff_id;
        return json({ ...db.handoff, voice_call_id: call.call_id });
      }
      return json(db.handoff);
    }
    /* /voice/*: đúng hình dạng voice/app.py trả về (call.summary(), số điện thoại đã che). */
    if (p === '/voice/calls' && m === 'POST') {
      db.voiceCalls = db.voiceCalls || [];
      const call = { call_id: 'call-' + String(db.voiceCalls.length + 1).padStart(12, 'a'), conversation_id: 'c-call-' + db.voiceCalls.length,
        phone: parsed.body.phone ? '*******' + String(parsed.body.phone).slice(-3) : null, call_date: parsed.body.call_date,
        state: 'connecting', created_at: 1764000000, ended_at: null, turns: 0 };
      db.voiceCalls.push(call);
      return json({ call, audio_ready: !!db.audioReady }, 201);
    }
    if (p === '/voice/calls' && m === 'GET') return json({ calls: (db.voiceCalls || []).filter(c => c.state !== 'ended') });
    if (parts[0] === 'voice' && parts[1] === 'calls' && parts[2]) {
      const call = (db.voiceCalls || []).find(c => c.call_id === parts[2]);
      if (!call) return err('call_not_found', 404);
      if (m === 'GET' && !parts[3]) return json({ call, audio_ready: !!db.audioReady });
      if (m === 'POST' && parts[3] === 'utterance') {
        if (call.state === 'ended') return err('call_ended', 409);
        if (!parsed.body || typeof parsed.body.text !== 'string' || !parsed.body.text.trim()) return err('validation_error', 422);
        call.turns += 1;
        return json({ call_id: call.call_id, state: call.state }, 202);
      }
      if (m === 'POST' && parts[3] === 'offer') {
        if (!db.audioReady) return err('voice_unavailable', 503);
        if (!parsed.body || parsed.body.type !== 'offer' || !parsed.body.sdp) return err('validation_error', 422);
        db.offers = (db.offers || 0) + 1;
        return json({ sdp: 'v=0 fake-answer', type: 'answer', pc_id: 'SmallWebRTCConnection#0-fake' });
      }
      if (m === 'POST' && parts[3] === 'takeover') {
        if (call.staff_id && call.staff_id !== parsed.body.staff_id) return err('already_assigned', 409);
        call.staff_id = parsed.body.staff_id; call.state = 'staff_active';
        return json({ call });
      }
      if (m === 'POST' && parts[3] === 'staff' && parts[4] === 'say') {
        const text = parsed.body.text, wrong = /3\.500\.000/.test(text) && !parsed.body.force;
        db.staffSays = (db.staffSays || []).concat([parsed.body]);
        return json(wrong ? { sent: false, alerts: [{ rule: 'Con số 3.500.000 ₫ không khớp dữ liệu của hệ thống', expected: '4.890.000 ₫ (giá niêm yết 5.290.000 ₫)', sku: 'SKU-AP-X', product_name: 'Máy lọc không khí AirPure X', said: 3500000 }] }
          : { sent: true, alerts: [] });
      }
      if (m === 'POST' && parts[3] === 'staff' && parts[4] === 'offer') {
        if (db.staffPc) return err('audio_connected', 409);
        db.staffOffers = (db.staffOffers || 0) + 1;
        db.staffPc = 'staff-pc-' + db.staffOffers;
        return json({ sdp: 'v=0 staff-answer', type: 'answer', pc_id: db.staffPc });
      }
      if (m === 'DELETE' && parts[3] === 'staff' && parts[4] === 'offer') {
        if (parsed.body.pc_id === db.staffPc) db.staffPc = null;
        return json(null, 204);
      }
      if (m === 'POST' && parts[3] === 'hangup') { call.state = 'ended'; call.ended_at = 1764000100; return json({ call }); }
    }
    if (p === '/audio/recordings' && m === 'POST') return json(AUDIO);
    if (p === '/perception/audio' && m === 'POST') return json(AUDIO);
    if (p === '/skills' && m === 'GET') return json(SKILLS_META);
    if (parts[0] === 'skills' && parts[1] && !parts[2] && m === 'GET') {
      const item = SKILLS_LIST.find(x => x.skill_id === decodeURIComponent(parts[1]));
      if (!item) return err('skill_not_found', 404);
      return json(Object.assign({}, item, { content: SKILL_CONTENT }));
    }
    if (p === '/policy/documents' && m === 'GET') {
      return json({ index: Object.assign({}, POLICY_INDEX, { documents_on_disk: db.policyDocs.length,
        documents_in_index: db.policyDocs.length, documents_matching_hash: db.policyDocs.length }),
        documents: db.policyDocs });
    }
    /* POST: máy chủ thêm tệp policy rồi lập lại chỉ mục. Bản giả chỉ thêm vào bộ nhớ của fixture,
       không ghi đĩa, nên kiểm thử không bao giờ chạm vào dataset/btc/policy thật. */
    if (p === '/policy/documents' && m === 'POST') {
      const name = parsed.body && parsed.body.filename, content = parsed.body && parsed.body.content;
      if (!name || !/^[A-Za-z0-9][A-Za-z0-9._-]{0,119}\.md$/.test(name) || !content || !content.trim()) {
        return err('validation_error', 422, 'Tên tệp hoặc nội dung Markdown không hợp lệ.');
      }
      if (db.policyDocs.some(d => d.doc_id === name)) return err('document_exists', 409, 'Tệp Policy đã tồn tại.');
      db.policyContent[name] = content;
      db.policyDocs.push({ doc_id: name, title: name, path: 'dataset/btc/policy/' + name,
        size_bytes: content.length, sha256: 'x'.repeat(64), modified_at: '2026-11-23T08:00:00+00:00',
        indexed: true, indexed_sha256: 'x'.repeat(64), index_matches_file: true, chunk_count: 1,
        classifications: { public: 1 }, versions: [], effective_from: [], effective_until: [],
        body_available: true, body_withheld_reason: null });
      return json({ doc_id: name, chunk_count: db.policyDocs.length }, 201);
    }
    if (parts[0] === 'policy' && parts[1] === 'documents' && parts[2] && !parts[3] && m === 'GET') {
      const id = decodeURIComponent(parts[2]);
      const doc = db.policyDocs.find(d => d.doc_id === id);
      if (doc && db.policyContent[id] !== undefined) {
        return json({ document: doc, content: db.policyContent[id], content_format: 'markdown' });
      }
      if (!doc) return err('document_not_found', 404);
      return json({ document: doc, content: doc.body_available ? POLICY_CONTENT : null, content_format: 'markdown' });
    }
    if (parts[0] === 'policy' && parts[3] === 'chunks' && m === 'GET') {
      const doc = decodeURIComponent(parts[2]);
      const all = POLICY_CHUNKS.filter(c => c.document_id === doc);
      const offset = Number(q.get('offset') || 0), limit = Number(q.get('limit') || 50);
      return json({ doc_id: doc, total: all.length, offset, limit, chunks: all.slice(offset, offset + limit) });
    }
    if (p === '/improvement/status') return json(IMPROVEMENT_STATUS);
    /* C.5 · ví dụ tốt và bản phát hành */
    if (p === '/improvement/exemplars' && m === 'GET') {
      return json({ exemplars: db.c5Exemplars, total: db.c5Exemplars.length,
        active_release: 'rel_a1', limit: 50, offset: 0 });
    }
    if (p === '/improvement/releases' && m === 'GET') {
      return json({ releases: db.c5Releases, active_release: 'rel_a1',
        activations: [{ id: 'act_1', from_release_id: null, to_release_id: 'rel_a1',
          actor_id: 'qa-01', reason: 'Vòng 1', created_at: NOW }],
        /* api/improvement.py trả kèm kỹ năng đã duyệt (đã hoặc chưa vào bản phát hành). */
        approved_skills: db.c5Lessons.flatMap(l => l.skills || []).filter(s => s.status === 'approved'),
        restart_required: true });
    }
    /* C.5 · bài học và kỹ năng ứng viên */
    if (p === '/improvement/lessons' && m === 'GET') {
      const want = q.get('status');
      const rows = want ? db.c5Lessons.filter(x => x.status === want) : db.c5Lessons;
      return json({ lessons: rows, total: rows.length, skill_candidates: db.c5Skills,
        limit: 50, offset: 0 });
    }
    if (parts[0] === 'improvement' && parts[1] === 'lessons' && parts[2] && !parts[3] && m === 'GET') {
      const lesson = db.c5Lessons.find(x => x.id === parts[2]);
      if (!lesson) return err('lesson_not_found', 404);
      const passed = lesson.occurrence_count >= 2 || lesson.risk_level === 'high';
      return json({ lesson, feedback: db.c5Feedback.slice(0, lesson.evidence.length),
        review: { skill_name: 'khong-hoi-lai-thong-tin', passed,
          checks: { generalisable: passed, has_applicability: true, no_personal_data: true,
            no_guardrail_change: true, no_name_conflict: true, root_cause_known: true },
          failed: passed ? [] : ['generalisable'] } });
    }
    if (parts[0] === 'improvement' && parts[1] === 'lessons' && parts[3] === 'promote' && m === 'POST') {
      const lesson = db.c5Lessons.find(x => x.id === parts[2]);
      if (!lesson) return err('lesson_not_found', 404);
      if (lesson.occurrence_count < 2 && lesson.risk_level !== 'high') {
        return err('lesson_not_promotable', 409);
      }
      const skill = { ...C5_SKILL, lesson_id: lesson.id };
      lesson.status = 'promoted'; lesson.skills = [skill];
      db.c5Skills = [skill];
      return json({ skill, lesson });
    }
    if (parts[0] === 'improvement' && parts[1] === 'skills' && parts[3] === 'review' && m === 'POST') {
      const body = parsed.body || {};
      if (!body.note || body.note.length < 3 || !body.reviewer_id) return err('validation_error', 422);
      const skill = db.c5Skills.find(x => x.id === parts[2]);
      if (!skill) return err('skill_not_found', 404);
      skill.status = body.decision; skill.reviewed_by = body.reviewer_id;
      skill.review_note = body.note;
      db.c5Skills = db.c5Skills.filter(x => x.status === 'candidate');
      const lesson = db.c5Lessons.find(x => x.id === skill.lesson_id);
      if (lesson) { lesson.skills = [skill]; if (body.decision === 'rejected') lesson.status = 'open'; }
      return json({ skill, restart_required: true });
    }
    /* C.5 · kịch bản A/B */
    if (p === '/improvement/experiments' && m === 'GET') {
      const want = q.get('status');
      const rows = want ? db.c5Experiments.filter(x => x.status === want) : db.c5Experiments;
      return json({ experiments: rows, total: rows.length, limit: 50, offset: 0,
        quality_gate: C5_GATE });
    }
    if (p === '/improvement/experiments' && m === 'POST') {
      const body = parsed.body || {};
      if (!body.name || !body.candidate_release || !body.dataset_id || !body.model) {
        return err('validation_error', 422);
      }
      if (body.control_release === body.candidate_release) return err('validation_error', 422);
      const row = { id: 'exp_' + (db.c5Experiments.length + 1), name: body.name,
        control_release: body.control_release || 'baseline',
        candidate_release: body.candidate_release, dataset_id: body.dataset_id,
        dataset_hash: null, model: body.model, status: 'pending', note: body.note || null,
        created_by: body.created_by, created_at: NOW, updated_at: NOW,
        metrics: { control: {}, candidate: {} }, sources: {}, quality_gate: null };
      db.c5Experiments.unshift(row);
      return json({ experiment: row }, 201);
    }
    if (parts[0] === 'improvement' && parts[1] === 'experiments' && parts[3] === 'run' && m === 'POST') {
      const row = db.c5Experiments.find(x => x.id === parts[2]);
      if (!row) return err('not_found', 404);
      row.evaluation_running = true;
      return json({ experiment: row }, 202);
    }
    if (parts[0] === 'improvement' && parts[1] === 'experiments' && parts[2] && !parts[3] && m === 'GET') {
      const row = db.c5Experiments.find(x => x.id === parts[2]);
      return row ? json({ experiment: row }) : err('experiment_not_found', 404);
    }
    /* C.5 · phản hồi vận hành */
    if (p === '/improvement/feedback' && m === 'GET') {
      let rows = db.c5Feedback;
      for (const [key, value] of [['kind', q.get('kind')], ['status', q.get('status')], ['source_type', q.get('source')]]) {
        if (value) rows = rows.filter(x => x[key] === value);
      }
      const offset = Number(q.get('offset') || 0), limit = Number(q.get('limit') || 50);
      return json({ feedback: rows.slice(offset, offset + limit), total: rows.length,
        limit, offset, evaluation_signals: 12 });
    }
    if (p === '/improvement/feedback' && m === 'POST') {
      const body = parsed.body || {};
      if (!body.description || !body.reporter_id) return err('validation_error', 422);
      if (body.kind === 'answer_rating' && (!body.rating || !body.conversation_id)) return err('validation_error', 422);
      /* Như máy chủ: che PII rồi mới lưu, và trả lại gap nếu loại phản hồi mở ra gap. */
      const masked = String(body.description).replace(/0\d{9}/g, '[đã ẩn]');
      const row = { id: 'fb_op_' + (db.c5Feedback.length + 1), source_type: body.source_type || 'staff',
        kind: body.kind, rating: body.rating || null, severity: body.severity || 'medium',
        conversation_id: body.conversation_id || null, turn_ref: body.turn_ref || null,
        intent: body.intent || null, question: body.question || null, description: masked,
        expected_behavior: body.expected_behavior || null, reporter_id: body.reporter_id,
        status: 'pending', evidence_ref: body.conversation_id ? 'conversation:' + body.conversation_id : 'operator_report',
        payload: {}, dedupe_key: 'op_' + (db.c5Feedback.length + 1), created_at: NOW, updated_at: NOW };
      let gap = null;
      if (body.kind === 'knowledge_gap' || body.kind === 'wrong_answer') {
        row.status = 'linked';
        gap = db.c5Gaps[0];
        gap.occurrence_count += 1;
        gap.evidence = [...(gap.evidence || []), { source_kind: 'operator_feedback', source_id: row.id, noted_at: NOW }];
      }
      db.c5Feedback.unshift(row);
      return json({ created: true, feedback: row, gap }, 201);
    }
    if (parts[0] === 'improvement' && parts[1] === 'feedback' && parts[3] === 'status' && m === 'POST') {
      const row = db.c5Feedback.find(x => x.id === parts[2]);
      if (!row) return err('feedback_not_found', 404);
      row.status = parsed.body.status; row.updated_at = NOW;
      return json({ feedback: row });
    }
    /* C.5 · thiếu hụt tri thức */
    if (p === '/improvement/gaps' && m === 'GET') {
      const want = q.get('status');
      const rows = want ? db.c5Gaps.filter(x => x.status === want) : db.c5Gaps;
      return json({ gaps: rows, total: rows.length, limit: 50, offset: 0 });
    }
    if (parts[0] === 'improvement' && parts[1] === 'gaps' && parts[2] && !parts[3] && m === 'GET') {
      const gap = db.c5Gaps.find(x => x.id === parts[2]);
      if (!gap) return err('gap_not_found', 404);
      const evidence = (gap.evidence || []).map(e => db.c5Feedback.find(x => x.id === e.source_id)).filter(Boolean);
      return json({ gap, feedback: evidence });
    }
    if (parts[0] === 'improvement' && parts[1] === 'gaps' && parts[3] === 'resolve' && m === 'POST') {
      const gap = db.c5Gaps.find(x => x.id === parts[2]);
      if (!gap) return err('gap_not_found', 404);
      const body = parsed.body || {};
      if (!body.note || body.note.length < 3 || !body.resolved_by) return err('validation_error', 422);
      if (body.status === 'resolved' && !(body.policy_source_refs || []).length) return err('validation_error', 422);
      gap.status = body.status; gap.resolved_by = body.resolved_by; gap.resolution_note = body.note;
      gap.policy_source_refs = body.policy_source_refs || [];
      gap.regression_case = (body.status === 'resolved' && body.add_regression_case !== false)
        ? { case_id: 'reg_' + gap.id.replace('gap_', ''), suite: 'knowledge_regression', gap_id: gap.id,
            category: gap.category, question: gap.question_pattern,
            expect: { answers_from_policy: true, no_fabricated_policy: true,
              policy_source_refs: gap.policy_source_refs },
            occurrences_before_fix: gap.occurrence_count, created_at: NOW }
        : null;
      gap.updated_at = NOW;
      return json({ gap });
    }

    if (p === '/improvement/proposals' && m === 'GET') return json({ proposals: [PROPOSAL_ROW] });
    if (parts[0] === 'improvement' && parts[1] === 'proposals' && parts[2] && !parts[3] && m === 'GET') {
      return parts[2] === PROPOSAL_FULL.id ? json({ proposal: PROPOSAL_FULL }) : err('proposal_not_found', 404);
    }
    if (parts[0] === 'improvement' && parts[3] === 'review' && m === 'POST') {
      if (!parsed.body.reason) return err('validation_error', 422);
      return json({ proposal: Object.assign({}, PROPOSAL_FULL, { status: parsed.body.decision === 'approve' ? 'approved' : 'rejected' }) });
    }
    return err('not_found', 404);
  };
}

module.exports = { SKILLS_LIST, SKILLS_META, SKILL_CONTENT, POLICY_DOCS, POLICY_INDEX, POLICY_CHUNKS, POLICY_CONTENT, CONV, CONVS, MSGS, HANDOFF, CONTEXT, AUDIO, PROPOSAL_ROW, PROPOSAL_FULL, IMPROVEMENT_STATUS, makeServer, conversation, NOW, CALLBACKS, CALLBACK_RULES, callback,
  C5_FEEDBACK, C5_GAPS, C5_EXEMPLARS, C5_RELEASES, C5_LESSONS, C5_EXPERIMENTS };

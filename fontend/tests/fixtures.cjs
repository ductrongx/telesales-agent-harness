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
const CONVS = [
  CONV,
  conversation({ id: 'c-agent', owner_type: 'agent', handoff_status: 'none', handoff_id: null, customer_ref: null, channel: 'web_chat',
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
          product_interest: { value: 'SKU-AP-Y', status: 'usable', confirmation: 'confirmed', source: 'call-2' }
        },
        customer_ref: 'cus-77', version: 3, must_not_ask: ['room_area_m2'],
        stale_warnings: ['Ngân sách cần xác nhận lại'], open_questions: []
      },
      commerce: {
        quotes_history: [{ sku: 'SKU-1', variant_sku: 'SKU-1-A', price_quoted_vnd: 4790000, promo_code: null, quoted_on: '2026-11-21', is_current_price: false }],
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
  proposal_store_configured: true, demo_enabled: false, default_reviewer: 'admin',
  scene_id: 'C5OK-007', scene_turns: [], source_material: []
};

/** Máy chủ giả lập: khớp path + method như FastAPI thật. */
function makeServer(state = {}) {
  const db = Object.assign({ conversations: CONVS.map(c => ({ ...c })), messages: MSGS.map(m => ({ ...m })), handoff: { ...HANDOFF }, acceptCount: 0 }, state);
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
      return json(Object.assign({}, CONTEXT, { conversation: c, handoff: c.handoff_id ? db.handoff : null }));
    }
    if (parts[0] === 'staff' && parts[1] === 'conversations' && parts[3] === 'messages' && m === 'POST') {
      const c = db.conversations.find(x => x.id === parts[2]);
      if (!c) return err('conversation_not_found', 404);
      if (c.owner_type !== 'staff' || c.assigned_staff_id !== parsed.body.staff_id) return err('staff_not_assigned', 409);
      const seq = db.messages.filter(x => x.conversation_id === c.id).length + 1;
      db.messages.push({ id: 's-' + seq, conversation_id: c.id, sequence: seq, sender_type: 'staff', content: parsed.body.content, client_message_id: parsed.body.client_message_id, created_at: NOW });
      return json({ status: 'completed' });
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
      return json(db.handoff);
    }
    if (p === '/audio/recordings' && m === 'POST') return json(AUDIO);
    if (p === '/perception/audio' && m === 'POST') return json(AUDIO);
    if (p === '/improvement/status') return json(IMPROVEMENT_STATUS);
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

module.exports = { CONV, CONVS, MSGS, HANDOFF, CONTEXT, AUDIO, PROPOSAL_ROW, PROPOSAL_FULL, IMPROVEMENT_STATUS, makeServer, conversation, NOW };

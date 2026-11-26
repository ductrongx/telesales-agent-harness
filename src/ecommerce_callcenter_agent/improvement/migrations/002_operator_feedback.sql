-- C.5 · nguồn phản hồi của người vận hành, và danh sách thiếu hụt tri thức suy ra từ nó.
--
-- Vì sao là bảng mới chứ không mở rộng feedback_events: bảng đó mô tả tín hiệu từ một lần
-- chạy bộ đánh giá (run_id, scenario_id, call đều NOT NULL) và đang bị khóa ngoại từ
-- proposal_feedback cùng hai trigger bất biến. Phản hồi của nhân viên trỏ vào một hội thoại
-- thật, không vào kịch bản, nên nó là một dòng tín hiệu khác chứ không phải cùng một hình
-- dạng dữ liệu. API đọc hợp nhất hai dòng; không bảng nào phải đổi contract.
--
-- Mọi trường văn bản tự do đã đi qua PII masking TRƯỚC khi tới đây: cơ sở dữ liệu cải tiến
-- không bao giờ giữ dữ liệu cá nhân của khách, chỉ giữ tham chiếu tới hội thoại.
CREATE TABLE IF NOT EXISTS operator_feedback (
  id TEXT PRIMARY KEY,
  source_type TEXT NOT NULL CHECK(source_type IN ('staff', 'customer', 'system')),
  kind TEXT NOT NULL CHECK(kind IN (
    'answer_rating',      -- nhân viên bấm 👍/👎 trên một gợi ý của hệ thống
    'knowledge_gap',      -- nhân viên báo thiếu tri thức nghiệp vụ
    'wrong_answer',       -- câu trả lời sai hoặc không phù hợp
    'repeat_question',    -- khách phải nhắc lại thông tin đã nói
    'handoff_reason')),   -- lý do phải chuyển người sau khi nhận handoff
  rating TEXT CHECK(rating IN ('up', 'down')),
  severity TEXT NOT NULL CHECK(severity IN ('low', 'medium', 'high')),
  conversation_id TEXT,              -- tham chiếu sang chat store, không sao chép nội dung
  turn_ref TEXT,                     -- id tin nhắn hoặc lượt, dạng chuỗi mờ
  intent TEXT,
  question TEXT,                     -- câu hỏi khách đã đặt, đã che PII
  description TEXT NOT NULL,         -- hiện tượng, đã che PII
  expected_behavior TEXT,            -- hành vi đúng mà nhân viên mong đợi, đã che PII
  reporter_id TEXT NOT NULL,         -- nhãn ghi nhận, KHÔNG phải danh tính đã xác thực
  status TEXT NOT NULL CHECK(status IN ('pending', 'triaged', 'linked', 'dismissed')),
  evidence_ref TEXT NOT NULL,        -- trỏ tới hội thoại/lượt, không chứa nội dung
  payload_json TEXT NOT NULL,
  dedupe_key TEXT NOT NULL UNIQUE,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS operator_feedback_kind_idx
  ON operator_feedback(kind, status, created_at);
CREATE INDEX IF NOT EXISTS operator_feedback_conversation_idx
  ON operator_feedback(conversation_id);

-- Một thiếu hụt tri thức là một NHÓM câu hỏi cùng chủ đề, không phải một lần báo lẻ.
-- question_key là khóa gom nhóm xác định bằng code (chuẩn hóa dấu, bỏ từ dừng), nên hai
-- lần báo cùng một câu hỏi làm tăng occurrence_count thay vì tạo thêm việc cho người duyệt.
CREATE TABLE IF NOT EXISTS knowledge_gaps (
  id TEXT PRIMARY KEY,
  question_key TEXT NOT NULL UNIQUE,
  question_pattern TEXT NOT NULL,
  category TEXT NOT NULL,
  root_cause TEXT NOT NULL CHECK(root_cause IN (
    'missing_knowledge', 'retrieval_failure', 'outdated_knowledge',
    'conflicting_policy', 'reasoning_failure', 'unclassified')),
  severity TEXT NOT NULL CHECK(severity IN ('low', 'medium', 'high')),
  occurrence_count INTEGER NOT NULL DEFAULT 1,
  status TEXT NOT NULL CHECK(status IN ('open', 'sourcing', 'resolved', 'dismissed')),
  policy_source_refs_json TEXT NOT NULL DEFAULT '[]',  -- tài liệu chính thức nhân viên cung cấp
  resolution_note TEXT,
  resolved_by TEXT,
  regression_case_json TEXT,         -- ca kiểm thử sinh ra để lần sau không tái phạm
  first_seen_at TEXT NOT NULL,
  last_seen_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS knowledge_gaps_status_idx
  ON knowledge_gaps(status, occurrence_count DESC);

-- Bằng chứng của một gap: từ phản hồi người vận hành hoặc từ tín hiệu của bộ đánh giá.
CREATE TABLE IF NOT EXISTS gap_evidence (
  gap_id TEXT NOT NULL REFERENCES knowledge_gaps(id) ON DELETE CASCADE,
  source_kind TEXT NOT NULL CHECK(source_kind IN ('operator_feedback', 'feedback_event')),
  source_id TEXT NOT NULL,
  noted_at TEXT NOT NULL,
  PRIMARY KEY (gap_id, source_kind, source_id)
);

-- C.5 · hai cơ chế còn lại của đề bài: Reflection (bài học → kỹ năng) và A/B kịch bản.
--
-- Đề bài: "M2 Reflection — sau mỗi cuộc gọi, agent tự viết bài học rút ra có cấu trúc,
-- được kiểm tra rồi mới ghi vào bộ nhớ" và "M2 A/B test kịch bản — chạy song song 2 biến
-- thể cách xử lý phản đối, so sánh tỷ lệ chốt, giữ cái tốt hơn".
--
-- Hai điều được cài vào schema chứ không chỉ viết trong tài liệu:
--  * Một bài học KHÔNG tự thành kỹ năng. Nó phải đi qua skill_candidates và một người
--    duyệt, và kể cả khi được duyệt thì vẫn chưa có hiệu lực cho tới khi vào release.
--  * Một thí nghiệm không có kết quả thì không có kết luận. Cột quality_gate_json để
--    trống cho tới khi có số thật từ bộ đánh giá; không có đường nào ghi "pass" mà không
--    kèm số liệu của cả hai nhánh.

CREATE TABLE IF NOT EXISTS lessons (
  id TEXT PRIMARY KEY,
  lesson_key TEXT NOT NULL UNIQUE,         -- khóa gom nhóm xác định bằng code
  title TEXT NOT NULL,
  trigger_kind TEXT NOT NULL,              -- tình huống làm bài học này có hiệu lực
  problem TEXT NOT NULL,                   -- đã che PII
  root_cause TEXT NOT NULL CHECK(root_cause IN (
    'memory_usage_failure', 'retrieval_failure', 'reasoning_failure',
    'tone_or_style', 'process_violation', 'unclassified')),
  expected_behavior TEXT NOT NULL,
  recommended_action TEXT NOT NULL,
  applicability_json TEXT NOT NULL DEFAULT '[]',
  exceptions_json TEXT NOT NULL DEFAULT '[]',
  risk_level TEXT NOT NULL CHECK(risk_level IN ('low', 'medium', 'high')),
  occurrence_count INTEGER NOT NULL DEFAULT 1,
  status TEXT NOT NULL CHECK(status IN ('open', 'promoted', 'dismissed')),
  first_seen_at TEXT NOT NULL,
  last_seen_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS lessons_status_idx ON lessons(status, occurrence_count DESC);

CREATE TABLE IF NOT EXISTS lesson_evidence (
  lesson_id TEXT NOT NULL REFERENCES lessons(id) ON DELETE CASCADE,
  source_kind TEXT NOT NULL CHECK(source_kind IN ('operator_feedback', 'feedback_event')),
  source_id TEXT NOT NULL,
  noted_at TEXT NOT NULL,
  PRIMARY KEY (lesson_id, source_kind, source_id)
);

-- Kỹ năng ỨNG VIÊN. Không phải kỹ năng đang chạy: thư mục skills/ của runtime vẫn là
-- nguồn duy nhất cho những gì agent thực sự đọc, và chỉ release mới đưa được vào đó.
CREATE TABLE IF NOT EXISTS skill_candidates (
  id TEXT PRIMARY KEY,
  lesson_id TEXT NOT NULL REFERENCES lessons(id),
  name TEXT NOT NULL,
  description TEXT NOT NULL,
  trigger_conditions_json TEXT NOT NULL DEFAULT '[]',
  procedure_json TEXT NOT NULL DEFAULT '[]',
  constraints_json TEXT NOT NULL DEFAULT '[]',
  safety_checks_json TEXT NOT NULL DEFAULT '{}',   -- kết quả từng cổng an toàn, để người duyệt đọc
  version INTEGER NOT NULL DEFAULT 1,
  status TEXT NOT NULL CHECK(status IN ('candidate', 'approved', 'rejected')),
  reviewed_by TEXT,
  review_note TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS skill_candidate_lesson ON skill_candidates(lesson_id, version);
CREATE INDEX IF NOT EXISTS skill_candidates_status_idx ON skill_candidates(status, created_at);

-- Một vòng A/B: nhánh đối chứng, nhánh ứng viên, cùng một bộ test đóng băng.
CREATE TABLE IF NOT EXISTS experiments (
  id TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  control_release TEXT NOT NULL,           -- 'baseline' hoặc id/version của release
  candidate_release TEXT NOT NULL,
  dataset_id TEXT NOT NULL,
  dataset_hash TEXT,                       -- điền khi gắn kết quả, từ chính tệp báo cáo
  model TEXT NOT NULL,
  status TEXT NOT NULL CHECK(status IN ('pending', 'running', 'completed', 'failed')),
  quality_gate_json TEXT,                  -- chỉ có khi đã có số của cả hai nhánh
  note TEXT,
  created_by TEXT NOT NULL,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS experiments_status_idx ON experiments(status, created_at DESC);

CREATE TABLE IF NOT EXISTS experiment_metrics (
  experiment_id TEXT NOT NULL REFERENCES experiments(id) ON DELETE CASCADE,
  arm TEXT NOT NULL CHECK(arm IN ('control', 'candidate')),
  metric TEXT NOT NULL,
  value REAL NOT NULL,
  sample_size INTEGER,
  source_ref TEXT NOT NULL,                -- tệp báo cáo đã sinh ra con số này
  PRIMARY KEY (experiment_id, arm, metric)
);

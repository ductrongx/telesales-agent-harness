-- Lịch hẹn gọi lại mà Agent đã chốt với khách, để người thật gọi.
-- Cùng hình dạng với bảng handoffs: một hàng cho một việc cần người làm, có cursor riêng
-- để phân trang ổn định, và trạng thái do nhân viên cập nhật.
-- callback_at là giờ địa phương của tổng đài, 'YYYY-MM-DDTHH:MM', không hậu tố múi giờ.
-- note và outcome đi qua PII vault như nội dung tin nhắn: trên đĩa chỉ có token.
CREATE TABLE callbacks(
 id TEXT PRIMARY KEY,
 conversation_id TEXT NOT NULL REFERENCES conversations(id),
 turn_id TEXT NOT NULL,
 external_callback_id TEXT,
 callback_at TEXT NOT NULL,
 moved_from TEXT,
 move_reason TEXT,
 note TEXT NOT NULL,
 status TEXT NOT NULL,
 attempts INTEGER NOT NULL DEFAULT 0,
 outcome TEXT,
 assigned_staff_id TEXT,
 source TEXT NOT NULL,
 created_at TEXT NOT NULL,
 updated_at TEXT NOT NULL,
 cursor INTEGER NOT NULL);
CREATE TABLE callback_cursors(id INTEGER PRIMARY KEY AUTOINCREMENT);
-- Gọi lại tool trong cùng một lượt (retry của khách, hoặc host phát lại) không tạo hàng mới.
CREATE UNIQUE INDEX callback_turn ON callbacks(conversation_id,turn_id,callback_at);
-- Và một thời điểm chỉ được chờ gọi một lần trong một hội thoại, dù đến từ lượt nào.
CREATE UNIQUE INDEX one_open_callback ON callbacks(conversation_id,callback_at)
 WHERE status IN ('scheduled','noanswer');
CREATE INDEX callbacks_due ON callbacks(status,callback_at);
CREATE INDEX callbacks_cursor ON callbacks(cursor);

# Bước 12 — Tài liệu, commit, bàn giao (E)

## Mục tiêu
Người khác cài và chạy được voice từ README; số liệu tái lập được; nhánh vào `main` sạch.

## Việc cần làm
1. `VOICE_REALTIME_DESIGN.md`: cập nhật theo bản cuối (quyết định D1–D5, số đo cuối, bỏ các phương án không làm).
2. `docs/ARCHITECTURE.md`: mục Voice (sơ đồ, ranh giới với `audio/`, L1–L5).
3. `README.md` / `docs/SETUP.md`: `uv sync --extra tts --extra voice`, `scripts/voice/setup_models.py`, yêu cầu GPU/driver,
   cách demo một máy và hai máy (HTTPS cho máy thứ hai).
4. `BENCHMARK.md`: bảng voice (TTFA, TTFA-nội dung, Call Brief, WER/Entity theo điều kiện, chi phí/phút).
5. Commit (khi được cho phép): theo nhóm bước; không đưa model, `outputs/`, `runs/` vào git.
6. Merge `feat/voice-realtime` về `main`: lấy thay đổi mới của `main` trước (lõi agent đang được sửa song song), chạy
   lại snapshot + toàn bộ unit test sau merge.
7. Dọn worktree: hai junction `models/asr`, `models/zerotts` trỏ về `main` — gỡ trước khi xóa worktree.

## Đã làm (tài liệu)
`README.md` (mục "Gọi hotline bằng giọng"), `docs/SETUP.md` (extra `voice`, lỗi thường gặp), `docs/ARCHITECTURE.md` (mục 8b),
`BENCHMARK.md` (mục B), `VOICE_REALTIME_DESIGN.md` (phụ lục D). Chưa: merge về `main`, gỡ hai junction.

## Xong khi
Cài mới theo README chạy được demo; toàn bộ test qua trên `main` sau merge.

# Ngữ cảnh phiên làm việc: refactor v6 (cập nhật 2026-11-20)

File này để người làm tiếp (hoặc phiên Claude sau) nắm nhanh: đã làm gì, đang ở đâu, còn gì.
Nguồn thiết kế: `THIET-KE-KIEN-TRUC-HARNESS-MEMORY.md` (v6, mục 17–18). Spec từng việc: `docs/plans/`.

## 1. Quy tắc làm việc đã thống nhất

- **Không tự commit, không tự push.** Chỉ commit/push khi người dùng bảo.
- Commit không có dòng `Co-Authored-By` của Claude.
- Chạy test bằng `unittest`, không có pytest:
  `PYTHONUTF8=1 SUDO_MEM0_RUNTIME=0 uv run python -m unittest discover -s tests` (khoảng 10–18 phút).
- Không sửa `dataset/btc/**`. Không đổi schema `TraceRow`.

## 2. Trạng thái git

- Nhánh `main`, **local trước origin 3 commit** (chưa push): `8717263` (prompt caching), `4c92b17` (CRM overlay), `785f451` (docs/plans).
- Đã push lên origin đến `2fa1abb` (merge plan 01 audio + baseline).
- **Khoảng 68 file thay đổi chưa commit**: toàn bộ plan 03, 04, 05, 06, các skill/stage/W2 của plan 02, bản sửa prompt `self_registered`, và các file checklist trong `docs/plans/`.
- `THIET-KE-KIEN-TRUC-HARNESS-MEMORY.md` có thay đổi cũ từ trước, **không thuộc các plan**, cố ý để ngoài mọi commit.
- Không còn worktree phụ nào (đã xóa các worktree `agent-*` và worktree đối chứng).

## 3. Đã làm xong (code + test)

| Plan | Nội dung chính | Cờ môi trường |
|---|---|---|
| 01 audio offline | `audio/` có bộ trích xuất riêng, `/audio/recordings`, `scripts/audio/extract_recording.py` | |
| 01 baseline | `UsageMeter` đếm cached token; số đo vòng 0 ở `docs/evidence/baseline-v0/` | |
| 02 prompt caching | Exemplar chèn trước data block; bỏ lịch sử theo cụm 4 block | |
| 02 CRM overlay | Tool trusted `crm.register_customer`, overlay RAM, reason `self_registered`; quy tắc `self_registered` nằm ở `SELF_REGISTERED_NOTE` (`agent/request.py`), không ở system prompt | `CRM_OVERLAY_SALT` |
| 02 skill documents | 8 skill mới trong `src/ecommerce_callcenter_agent/skills/`, `ALLOWED` có 9 tên | |
| 02 stage reducer | `agent/stage.py`: bảng luật R00–R13, `next_stage_post`, `signals_from_state` | |
| 02 W2 tóm tắt | `memory/episode_summary.py`, `close_session` tự dựng summary + outcome (summary phải dài 20–800 ký tự) | |
| 03 stream | `agent/streaming.py`, `run_stream()`, sự kiện chat `message_delta`, eval đo TTFT theo câu đầu | `SUDO_STREAM` (mặc định tắt) |
| 04 ngân sách thời gian | Trần 3 vòng tool, ngân sách mềm 6.5 s, từ chối tool khi thiếu giờ, timeout theo loại tool | `SUDO_TURN_BUDGET_S`, `SUDO_R_FINAL_S` |
| 04 perceive song song | `perceive_rules`, `merge_extraction`, chế độ `parallel`, `scripts/dev/compare_perceive_modes.py` | `SUDO_PERCEIVE` (`llm` mặc định), `SUDO_EXTRACT_MODEL`, `SUDO_EXTRACT_WAIT_S` |
| 05 stage/prefetch/skill | Node stage trong graph, prefetch tool đọc, chọn skill theo stage, `scripts/dev/stage_accuracy.py` | `SUDO_STAGE=off|shadow|active`, `SUDO_PREFETCH=1`, `SUDO_SKILL_RUNTIME=active` |
| 06 handoff bắt buộc | Host dựng brief và gọi `handoff_transfer` khi verdict `required` (`agent/handoff_brief.py`) | |

Trạng thái test mới nhất: **2317 test, chỉ còn 4 lỗi có sẵn từ baseline**:
`test_no_test_leak`, `A2SharedPhoneTests...refusal_is_recorded`, `CLITests...timeout_is_distinguished`, `test_evidence_sanitation`.
`test_chat_store.test_identity_binding_and_monitor_keyset` đôi khi lỗi (chập chờn, không do refactor).

## 4. Lỗi/phát hiện quan trọng đã xử lý (để khỏi lặp lại)

- **W2:** `Episode` từ chối summary ngắn hơn 20 ký tự → `close_session` raise → hỏng hàng loạt test eval. Đã thêm `MIN_SUMMARY_CHARS`.
- **Stage reducer:** "máy lọc **không** khí" bị coi là từ chối; danh mục chưa nhận từ lời khách; "đắt" chưa nhận là phản đối giá. Đã sửa trong `agent/stage.py`.
- **Ngân sách mềm vs chuyển máy:** lời gọi do host phát (`origin == "harness_handoff"`) được miễn ngân sách mềm, vì chuyển máy bắt buộc là việc an toàn.
- **Khởi động nguội:** lần retrieval đầu của một process mất vài giây (nạp model RAG), ăn hết ngân sách mềm 6.5 s nếu test chạy riêng. Test dùng tool thật phải cố định `TURN_SOFT_BUDGET_S` (xem `tests/test_commerce_host_boundary.py`). API production có warm-up.
- **Windows:** `C:\Windows\System32\onnxruntime.dll` (1.17.1) bị `sherpa_onnx` nạp nhầm → diarization thật lỗi `API version [28]`. Cách tạm: nạp trước DLL của venv bằng `ctypes.WinDLL(<venv>\Lib\site-packages\onnxruntime\capi\onnxruntime.dll)`. **Chưa sửa trong repo** (plan 01 không cho sửa `diarization.py`).
- **Trùng lặp code:** `audio/extract.py` là bản copy của `perception/extract.py` (16 hàm trùng tên, 3 hàm đã lệch nhau: `_resolve_catalog_sku`, `_checked_result`, `_review_drafts`). Đề xuất: gom helper chung (ví dụ `extraction/common.py`) bằng một plan riêng. `audio/` vẫn import `perception/audio_text.py` và `audio_dates.py`.
- Bash tool hay cắt heredoc có dấu nháy/tiếng Việt: ghi file bằng công cụ Write rồi chạy.

## 5. Số liệu đã có (BTC public sample, cấu hình `full`)

| | Vòng 0 | Code mới (6 lần, trước khi dời `self_registered` ra khỏi system prompt) | Đối chứng `2fa1abb` (3 lần) |
|---|---|---|---|
| RQR % | 0.0–11.5 | 0.0–16.7 | 0.0–9.7 |
| CCR % | 47.6–61.9 | 33.3–52.4 (TB 44.5) | 42.9–61.9 (TB 52.4) |
| TSR % | 14.3 | 14.3 | 14.3 |
| `cached_ratio` | 80.6% | 81.0% | 81.9% |
| TTFT p95 | 6.16 s | 6.7 s | 6.8 s |

CCR mới hơi thấp hơn nhưng chồng lấn; chưa chạy lại sau bản sửa prompt. Kịch bản khách mới (`dataset/generated/test_set/private_new_customer`): `full` tốt hơn `baseline` (CCR 0 → 66.7, TSR 0 → 100).
Mọi lần chạy BTC mới sau plan 04 trở đi **chưa có** (xem mục 6).

## 6. Chưa làm / việc cho ngày mai

**Điều kiện chặn: tài khoản OpenAI hết credit** (`You have no credits remaining`). Cần nạp trước khi chạy bất kỳ eval nào.

1. **Eval bộ `private` 4 worker** (người dùng vừa yêu cầu, chưa chạy được). Script mẫu: `docs/evidence/baseline-v0/drive_baseline.sh`.
   ```
   uv run python run_eval.py --scenarios dataset/generated/test_set/private --config full --out runs/x/full.jsonl --workers 4
   SUDO_MEM0_RUNTIME=0 uv run python run_eval.py --scenarios dataset/generated/test_set/private --config baseline_no_memory --out runs/x/base.jsonl --workers 4
   uv run python evals/reference_eval.py --scenarios dataset/generated/test_set/private --trace runs/x/full.jsonl --baseline runs/x/base.jsonl
   ```
   Số vòng 0 của bộ này: RQR 3.8%, CCR 37.5%, TSR 66.7%, HR giá&KM 23.8%.
2. **Cổng chặn eval BTC** (3 lần `full`, so khoảng min–max của vòng 0) cho plan 02, 03, 04, 05, 06; checklist từng plan đã ghi rõ mục nào còn trống.
3. **Bảng A/B/C/D của plan 05** (`SUDO_STAGE=shadow` → `+SUDO_PREFETCH=1` → `+SUDO_STAGE=active` → `+SUDO_SKILL_RUNTIME=active`), chỉ bật mặc định phần không làm tụt chỉ số.
4. **Plan 04 perceive:** chạy `scripts/dev/compare_perceive_modes.py` (cần model thật) và đo `parallel`; chỉ đổi mặc định sang `parallel` nếu Total p95 giảm và chỉ số không tụt.
5. **Plan 03:** đo TTFT p95 ≤ 3 s với `SUDO_STREAM=1`; kiểm `SUDO_STREAM=0` giống vòng 0.
6. **Plan 05:** một người gán tay 50 lượt vào `docs/evidence/stage-labels.json` (`{"scenario","call","turn","stage"}`) rồi chạy `scripts/dev/stage_accuracy.py --trace <capture.jsonl>`; cần ≥ 90%.
7. **Plan 06:** đo TSR nhóm `expected_outcome: "chuyen_may"` và tỷ lệ chuyển máy thừa.
8. **Plan 02 skill:** chạy `SUDO_SKILL_RUNTIME=shadow` trên 1 kịch bản; **plan 02 W2:** mở `.sqlite3` sau eval kiểm `summary_text`/`outcome`.
9. **Plan 07 (audio nạp bộ nhớ):** mang nhãn "LÀM SAU", chưa đụng tới.
10. Chưa quyết định: sửa `diarization.py` cho lỗi DLL Windows; plan gom code trùng `audio/extract.py` ↔ `perception/extract.py`.
11. **Commit/push:** gom thành mỗi plan một commit (đề nghị), rồi push `main`. Chưa làm vì quy tắc ở mục 1.

## 7. Điểm cần chú ý khi chạy eval

- Mem0 đã gỡ (2026-11-21): bộ nhớ chỉ là SQLite; biến `SUDO_MEM0_*` trong `.env` không còn tác dụng.
- Trace/`report.json` sinh ra ở thư mục gốc đã được gitignore (`runs/`, `/report.json`).
- Trần 3 vòng tool đổi `remaining_tool_rounds` trong prompt (thay đổi có chủ đích của plan 04).
- Dòng quy tắc handoff thêm vào `prompts/chat.py` (plan 06) làm system prompt đổi một lần; không còn thay đổi prompt nào khác ảnh hưởng mọi request.

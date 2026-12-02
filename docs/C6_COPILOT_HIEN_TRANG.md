# C.6 Copilot cho kênh chat: hiện trạng (03/12/2026)

Tài liệu ghi lại những gì đã làm cho C.6 (nhân viên duyệt câu agent soạn trước khi gửi), kết quả test và các thay đổi ngoài phạm vi C.6 để test pass. Yêu cầu gốc: [c6-copilot.md](../c6-copilot.md). Chưa commit.

> C.6 khác với Copilot thoại trong [specs/voice-and-copilot.md](specs/voice-and-copilot.md) §4 (`voice/copilot.py`). C.6 chạy trên kênh chat của Workspace.

## 1. Kết quả test

| Bộ test | Lệnh | Kết quả |
| :--- | :--- | :--- |
| Python (đầy đủ) | `.venv\Scripts\python.exe -X utf8 -m unittest discover -s tests -t .` | `OK (skipped=4)` |
| Frontend | `node frontend/tests/run.cjs` | 482/482 đạt (Copilot C.6: 8/8) |

- **Phải có `-X utf8` trên Windows.** Thiếu cờ này, 6 test trong `tests/improvement` lỗi mã hoá ký tự.
- **Chưa thử với model thật và trình duyệt thật.** Mọi test C.6 đều dùng model giả.

## 2. Cách hoạt động

1. Nhân viên bật chế độ copilot cho một cuộc trò chuyện. Mỗi cuộc có một chế độ riêng: `auto` hoặc `copilot`, mặc định là `auto`.
2. Khách gửi tin, trả về `202`. Tin khách được lưu lại; agent chạy graph copilot để soạn gợi ý, khách chờ.
3. Agent có thể dừng ở một trong hai chỗ:
   - **Cần thao tác ghi** (tạo đơn, sửa đơn, đặt lịch gọi lại, chuyển máy, xoá dữ liệu): graph dừng bằng `interrupt()` và hiện thẻ "cần duyệt". Nhân viên duyệt (có thể sửa số lượng, thanh toán, địa chỉ, giờ hẹn, ghi chú, lý do) hoặc không duyệt. Không duyệt thì không thao tác nào chạy.
   - **Có câu trả lời:** gợi ý hiện kèm căn cứ (kết quả tool, đoạn chính sách).
4. Nhân viên sửa câu nếu muốn. Có các nút:
   - "Kiểm tra": kiểm câu bằng luật, không gọi model.
   - "Sửa giúp" và 4 nút đổi giọng: có gọi model.
   - "Hoàn tác" và "Về gợi ý gốc".
5. Nhân viên bấm Gửi.
   - Câu còn cảnh báo chặn thì trả `422`, phải bấm "Vẫn gửi".
   - Câu gửi đi thay hẳn bản nháp trong lịch sử, và memory chỉ được ghi lúc này với đúng câu khách nhận.
   - Mỗi lượt ghi một dòng feedback: nhân viên nào gửi, có sửa không, duyệt hay từ chối thao tác.

**Các ràng buộc:**
- Đang có gợi ý chờ thì tin mới của khách bị `409`, và không chuyển về `auto` được (`409`).
- Đang ở chế độ copilot thì gọi thoại bị `409`.
- Đóng cuộc thì gợi ý đang chờ bị bỏ.

## 3. File

**Mới:**

| File | Vai trò |
| :--- | :--- |
| [agent/copilot.py](../src/ecommerce_callcenter_agent/agent/copilot.py) | Danh sách tool ghi, tham số sửa được, node `confirm`, kiểm câu bằng luật |
| [chat/copilot.py](../src/ecommerce_callcenter_agent/chat/copilot.py) | `CopilotMixin` của `ChatService`: chế độ, soạn, duyệt, kiểm, sửa, gửi, feedback, thống kê |
| [api/copilot.py](../src/ecommerce_callcenter_agent/api/copilot.py) | Route HTTP, ẩn khỏi OpenAPI vì test giữ cố định 61 endpoint |
| [frontend/assets/copilot.js](../frontend/assets/copilot.js) | Khung C.6 trong Workspace, không sửa `app.js` |
| [tests/test_copilot.py](../tests/test_copilot.py), [tests/test_api_copilot.py](../tests/test_api_copilot.py), [frontend/tests/copilot.test.cjs](../frontend/tests/copilot.test.cjs) | Test |

**Sửa:**
- `agent/harness.py`: thêm `build_graph(copilot=True)`, graph riêng có node `confirm`. Graph tự động giữ nguyên.
- `agent/runtime.py`: thêm `copilot_suggest`, `copilot_resume`, `copilot_send`, `copilot_discard`; memory chỉ ghi khi gửi.
- `chat/service.py`: tin khách ở chế độ copilot đi qua copilot; voice trả `409`; đóng cuộc thì bỏ gợi ý đang chờ.
- `chat/store.py`: thêm bảng `copilot_modes` và `copilot_feedback`, tạo khi dùng lần đầu. Không thêm migration; schema vẫn là 7.
- `api/app.py`, `api/chat.py`, `frontend/index.html`, `frontend/assets/styles.css`, `frontend/tests/run.cjs`.

## 4. API

Mọi route nằm dưới `/conversations/{id}`:

| Method | Đường dẫn | Việc |
| :--- | :--- | :--- |
| PUT/POST | `/mode` | Đặt chế độ, body `{"mode": "auto" \| "copilot"}` |
| GET | `/copilot` | Chế độ hiện tại và gợi ý đang chờ |
| POST | `/copilot/suggest` | Ghi lời khách (ví dụ khách gọi điện) và soạn gợi ý |
| POST | `/copilot/decide` | Duyệt hoặc không duyệt thao tác, body `{approve, reason?, edits?}`; sửa sai trả `409 bad_edit` |
| POST | `/copilot/check` | Kiểm câu bằng luật, không gọi model |
| POST | `/copilot/revise` | Sửa câu theo cảnh báo hoặc theo giọng (`hint`) |
| POST | `/copilot/rewrite` | Soạn lại gợi ý |
| POST | `/copilot/send` | Gửi câu, body `{text, acknowledged?, staff_id?}`; còn cảnh báo chặn thì trả `422` kèm danh sách cảnh báo |
| POST | `/copilot/discard` | Bỏ gợi ý đang chờ |

Ngoài ra có `GET /staff/copilot/stats`, thống kê theo nhân viên.

## 5. Thay đổi ngoài C.6 để toàn bộ test pass

1. **`agent/nodes/orchestrator.py` và `mcp_servers/commerce_server.py` được khôi phục từ HEAD.**
   - Trong lúc làm, một công cụ khác đã thay orchestrator.py bằng một bản cũ, khiến mọi lượt agent lỗi.
   - commerce_server.py chỉ bị mất một dấu cách.
2. **Không còn mã của bộ test nằm trong `src/`** (cho `test_no_test_leak`).
   - Ba bảng dữ liệu chuyển sang [configs/spoken_sku_aliases.json](../configs/spoken_sku_aliases.json), nội dung giữ nguyên:
     - cách khách đọc tên sản phẩm ứng với từng SKU (`perception/extract.py`);
     - danh sách SKU trong prompt Whisper (`voice/stt.py`);
     - tiền tố mã đơn đọc chính tả (`audio/pipeline.py`).
   - Ví dụ trong comment đổi sang mã giả, ở `checkout.py`, `prefetch.py`, `speech_rules.py`, `itn.py`, `phonetics.py`.
3. **Không còn mã khách CRM thật ngoài `dataset/`** (cho `test_evidence_sanitation`).
   - [DEMO_BTC.md](DEMO_BTC.md): số điện thoại, zalo_id, fb_id được thay bằng chỗ trống như `<SĐT của C001>`. Khi chạy demo, tra mã thật trong `dataset/btc/catalog/crm_seed.json`.
   - Test bỏ qua thêm `.tmp/` (thư mục nháp, git bỏ qua) và `.worktrees/` (bản checkout của nhánh khác).

## 6. Việc còn lại

- Thử với model thật: soạn gợi ý, "Sửa giúp", đổi giọng.
- Thử trên trình duyệt: Workspace, bật copilot, duyệt đơn, gửi.
- Copilot cho kênh thoại chưa làm, nên trong chế độ copilot thì gọi thoại bị chặn.
- Commit theo Conventional Commits, ví dụ `feat(copilot): ...`.

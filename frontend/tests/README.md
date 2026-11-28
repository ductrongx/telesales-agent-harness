# Kiểm thử frontend

Chạy bằng Node (không cần cài thêm gói):

```bash
node frontend/tests/run.cjs
```

Thêm kiểm thử với FastAPI thật (nên dùng database kiểm thử riêng):

```bash
# Terminal 1 — backend với DB tạm
API_CHAT_DB=.tmp/chat.sqlite3 API_MEMORY_DB=.tmp/memory.sqlite3 \
API_IMPROVEMENT_DB=.tmp/improvement.sqlite3 API_PORT=8096 \
./.venv/Scripts/python.exe -m ecommerce_callcenter_agent.main

# Terminal 2
SUDO_API_BASE=http://127.0.0.1:8096 node frontend/tests/run.cjs
```

Biến môi trường tuỳ chọn cho `live.test.cjs`:

| Biến | Tác dụng |
|---|---|
| `SUDO_API_BASE` | Bật bộ kiểm thử backend thật |
| `SUDO_TEST_STAFF` | Mã nhân viên dùng khi nhận phiên (mặc định `sale-01`) |
| `SUDO_TEST_HANDOFF` + `SUDO_TEST_HANDOFF_CONV` | Kiểm thử nhận phiên → trả lời → kết thúc trên một handoff đang chờ |
| `SUDO_TEST_PROPOSAL` | Kiểm thử đọc chi tiết một đề xuất C.5 |
| `SUDO_TEST_AUDIO` | Đường dẫn tệp audio để kiểm thử upload thật. Nếu diarization đã bật, bài kiểm thử chờ tới khi xử lý xong (tối đa 5 phút) và kiểm tra số người nói ≥ 2 |

Bật tách người nói trước khi chạy bài audio (xem [../INTEGRATION_REPORT.md](../INTEGRATION_REPORT.md) §5b):

```bash
./.venv/Scripts/python.exe -m pip install "sherpa-onnx==1.13.8"
./.venv/Scripts/python.exe scripts/download_diarization_models.py
```

Tạo một handoff đang chờ trong DB kiểm thử (đúng cách coordinator ghi):

```python
from ecommerce_callcenter_agent.chat.store import ChatStore
store = ChatStore('.tmp/chat.sqlite3'); store.migrate()
brief = {'customer_name': '...', 'customer_phone': '...', 'call_date': '2026-11-22',
         'intent': '...', 'summary': '...', 'reason': '...', 'attempted': '...',
         'pending_question': '...', 'next_step': '...'}
h = store.start_handoff('<conversation_id>', turn_id='t-1', call_id='c-1', brief=brief, provider='mock')
store.settle_handoff(h['id'], status='queued', external_ticket_id='HO-TEST-01')
```

## Các tệp

| Tệp | Nội dung |
|---|---|
| `harness.cjs` | DOM tối giản + ghi lại mọi request để chạy `assets/app.js` trong Node |
| `fixtures.cjs` | Máy chủ giả lập theo đúng hợp đồng `/openapi.json` (conversation, message, staff_context, handoff, audio, proposal) |
| `ui.test.cjs` | 45 kiểm thử giao diện: điều hướng, dữ liệu, 3 tab ngữ cảnh, nhận phiên, trả lời, audio (số người nói, polarity thực thể), C.5, playground, trang khách |
| `contract.test.cjs` | 20 kiểm thử hợp đồng: query lọc phía máy chủ, phân trang `before_id`, cursor `after_sequence`, body đúng schema, định danh số điện thoại vào khoá `phone`, tên sự kiện SSE thật, không gọi endpoint lạ hoặc đã deprecated |
| `states.test.cjs` | 23 kiểm thử trạng thái: loading, rỗng, lỗi có mã, mất kết nối, chống gửi trùng, retry cùng `client_message_id`, xung đột 409, SSE, deep-link, màn hình hẹp |
| `demo.test.cjs` | 10 kiểm thử Demo Mode: hiển thị đúng và **không phát sinh request mạng nào** |
| `live.test.cjs` | 17–23 kiểm thử với FastAPI thật (tuỳ biến môi trường) |

Các bài kiểm thử không gửi tin của khách qua mô hình nên không phát sinh chi phí LLM.

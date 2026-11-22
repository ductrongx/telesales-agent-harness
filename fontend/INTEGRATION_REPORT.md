# Báo cáo tích hợp & nghiệm thu Frontend ↔ Backend

Lần nghiệm thu cuối: **2026-11-22**. Backend dùng để kiểm chứng là FastAPI của chính repo, chạy ở
cổng tạm `8095` với database kiểm thử riêng (`chat`, `memory`, `improvement`). Mô hình thật được
gọi **3 lượt** bằng cấu hình `fast` (DeepSeek, fallback `gpt-4.1-mini`) để kiểm chứng luồng Agent.
Không thao tác trên dữ liệu vận hành, không thêm endpoint hay module backend nào.

## 1. Ba mức xác minh

| Mức | Ý nghĩa |
|---|---|
| **API integration** | Frontend gọi đúng endpoint, đúng method/query/body theo `/openapi.json`; kiểm bằng `contract.test.cjs` |
| **Successful execution** | Request chạy thật trên backend và trả 2xx với dữ liệu hợp lệ |
| **End-to-end verification** | Trạng thái nghiệp vụ ở backend đổi đúng **và** giao diện phản ánh đúng sau đó |

## 2. Toàn bộ endpoint backend (20 operation từ `/openapi.json`)

| Endpoint | Module | Frontend |
|---|---|---|
| `POST /agent/message` | `api/message.py` | Không dùng — trả 409 với phiên do chat API quản lý |
| `POST /audio/recordings` | `api/audio.py` → `AudioPipeline` | Có |
| `POST /perception/audio` | alias **deprecated** | Không dùng |
| `GET /conversations` | `chat/service.py` | Có — `owner_type`, `status`, `staff_id`, `before_id`, `limit` |
| `POST /conversations` | `ChatStore.create_conversation` | Có |
| `GET /conversations/{id}` | `ChatService.get_conversation` | Có |
| `GET /conversations/{id}/messages` | `ChatStore.list_messages` | Có — lặp cursor `after_sequence` |
| `POST /conversations/{id}/messages` | `ChatService.send_message` → Agent | Có |
| `POST /conversations/{id}/close` | `close_conversation` | Có |
| `GET /conversations/{id}/events` | SSE `chat_events` | Có |
| `GET /staff/conversations/{id}/context` | `get_staff_context` + `recall_patch` | Có |
| `POST /staff/conversations/{id}/messages` | `send_staff_message` | Có |
| `GET /staff/handoffs` | `list_handoffs` | Có — `queued/unknown/accepted/all` |
| `GET /staff/handoffs/{id}` | `ChatStore` | Có |
| `POST /staff/handoffs/{id}/accept` | `accept_handoff` | Có |
| `GET /improvement/status` | `api/improvement.py` | Có |
| `GET /improvement/proposals` | `ImprovementStore.proposals` | Có |
| `GET /improvement/proposals/{id}` | `ImprovementStore.proposal` | Có |
| `POST /improvement/proposals/{id}/review` | `ImprovementStore.review` | Có |
| `POST /improvement/c5-demo` | chạy lại pipeline C.5 | **Không nối** — chạy mô hình thật |

## 3. Bảng nghiệm thu cuối cùng

| Chức năng | Endpoint | Mức xác minh | Bằng chứng |
|---|---|---|---|
| Khách mở phiên tư vấn | `POST /conversations` | **End-to-end** | 201, URL đổi `/chat/<uuid>`; `live.test.cjs` |
| **Khách nhắn tin → Agent trả lời** | `POST /conversations/{id}/messages` | **End-to-end** | Lượt thật 22/11: hỏi máy lọc 25m² ⇒ agent trả “Xiaomi Smart 4 Lite, giá hôm nay 2.990.000đ, bảo hành 24 tháng, miễn phí giao hàng” (7,5 s) |
| Perception + Commerce MCP + RAG | (trong lượt agent) | **End-to-end** | Câu trả lời chứa SKU, giá theo ngày và chính sách ⇒ đã qua `catalog_search` / `pricing_get_quote` / `policy_search` |
| **Identity Resolver** | `GET /staff/conversations/{id}/context` | **End-to-end** | Nhập SĐT `0984726714` ⇒ `identity.status = resolved`, `customer_ref = C001` |
| **Working / Profile / Episodic Memory** | như trên | **End-to-end** | `memory.status = available`; facts `room_area_m2=20`, `budget_vnd=4.000.000`, `product_advised=SKU-XM-4L`; `must_not_ask` 3 mục; 1 episode; 1 giá đã báo 2.990.000 ₫ — UI hiển thị đúng nhãn và cảnh báo “không phải giá hiện hành” |
| **AI tự tạo Handoff** | `handoff_transfer` → `GET /staff/handoffs` | **End-to-end** | Khách xin gặp nhân viên ⇒ ticket `HO-7c2739840a63`, `owner_type=queue`, trang khách hiện “Chờ tiếp nhận”, hàng đợi hiện case |
| Đọc Handoff Brief | `GET /staff/handoffs/{id}` | **End-to-end** | Brief thật (`escalation_reason`, `conversation_summary`, `open_questions`, `next_action`, `price_quoted_vnd`) hiển thị đúng nhãn, không lộ JSON thô |
| **Nhân viên nhận phiên** | `POST /staff/handoffs/{id}/accept` | **End-to-end** | 200 ⇒ `owner_type=staff`, UI đổi sang “Nhân viên xử lý”; lần hai trả 409 và UI báo người khác đã nhận |
| **Nhân viên trả lời** | `POST /staff/conversations/{id}/messages` | **End-to-end** | 200, tin hiện trong hội thoại của cả hai không gian |
| **Kết thúc phiên** | `POST /conversations/{id}/close` | **End-to-end** | 200 ⇒ `status=closed`, UI hiện “Đã kết thúc” |
| **SSE realtime** | `GET /conversations/{id}/events` | **End-to-end** | Đóng phiên từ tiến trình khác ⇒ server phát `conversation.closed`, UI tự tải lại (1 → 2 lần gọi `/messages`) |
| Polling dự phòng | — | API integration | `states.test.cjs`: khi SSE lỗi chuyển sang poll 4 s |
| **Phân trang danh sách** | `GET /conversations?before_id` | **End-to-end** | 61 phiên: trang đầu 50 ⇒ “Tải thêm” ⇒ 61, không trùng dòng |
| Bộ lọc inbox | `GET /conversations?owner_type&status&staff_id` | **End-to-end** | Lọc “Đã kết thúc” trả đúng 3 phiên từ máy chủ |
| Hàng đợi theo trạng thái | `GET /staff/handoffs?status=` | Successful execution | 4 tab gọi đúng tham số; `queued/all` chạy thật |
| **Audio · ASR** | `POST /audio/recordings` | Successful execution (một phần) | Bản ghi giọng nói thật 10 s ⇒ ASR chạy, pipeline dừng ở bước tách người nói: 503 `diarization_unavailable`; UI map đúng thông điệp. Tệp không có lời nói ⇒ 422 `no_speech` |
| C.5 · trạng thái kho | `GET /improvement/status` | **End-to-end** | Hiển thị `default_reviewer`, `scene_id`, trạng thái demo |
| C.5 · danh sách + chi tiết | `GET /improvement/proposals[/{id}]` | **End-to-end** | Chi tiết hiển thị `draft`, `strategy`, `guardrails`, `feedback`, `review_decisions` |
| **C.5 · duyệt đề xuất** | `POST /improvement/proposals/{id}/review` | **End-to-end** | `EX-ITEST-001` ⇒ `status=approved`, DB ghi `reviewer_id=qa-reviewer` + lý do |
| Cuộc gọi (hotline) | `GET /conversations` lọc kênh | Successful execution | Trang lọc `channel=hotline`; nêu rõ không có tổng đài |
| Kênh tương tác / Liên hệ | `GET /conversations` tổng hợp | Successful execution | Bảng kênh và danh bạ theo `customer_ref` |
| Cài đặt · kiểm tra kết nối | `GET /conversations?limit=1` | **End-to-end** | Hiển thị “Đã kết nối” kèm giờ cập nhật |
| Playground · xem trước | — (không gọi mạng) | API integration | `ui.test.cjs`: không phát sinh request |
| Playground · chạy thật | `POST /conversations` + `/messages` | BLOCKED_BY_CONFIG | Khoá sau công tắc “Cho phép ghi”; không chạy trong kiểm thử để giới hạn chi phí |
| Demo Mode `?demo=1` | — | MOCK_ONLY | `demo.test.cjs`: 0 request mạng |

## 4. Lỗi frontend phát hiện và đã sửa

| # | Lỗi | Phát hiện nhờ | Sửa |
|---|---|---|---|
| 1 | Nhận phiên từ trang Hàng đợi không mở phiên vừa nhận | chạy thật vòng trước | Điều hướng về màn Hội thoại rồi mở phiên |
| 2 | Phiếu `handoff_status=unknown` không hiển thị ở đâu | rà soát hàng đợi | Tải `status=all` rồi lọc `queued + unknown`, thêm 4 tab trạng thái |
| 3 | Dùng alias deprecated `/perception/audio` | audit `/openapi.json` | Chuyển sang `POST /audio/recordings` |
| 4 | Lịch sử tin dừng ở 100 tin, danh sách không phân trang | audit contract | Lặp cursor `after_sequence`; thêm “Tải thêm” theo `before_id` |
| 5 | Chi tiết đề xuất C.5 đọc từ danh sách rút gọn nên thiếu `draft`, `feedback` | audit schema store | Gọi `GET /improvement/proposals/{id}` |
| 6 | **Handoff Brief hiển thị rỗng với brief thật** — UI dò khoá `reason/intent/summary`, agent lại ghi `escalation_reason/conversation_summary/open_questions/next_action` | chạy thật lượt handoff do AI tạo | Map đúng khoá thật, format danh sách/đối tượng/giá tiền, giữ tương thích khoá cũ |
| 7 | **SSE nghe sai tên sự kiện** (`conversation.updated`, `handoff.updated` không tồn tại) nên bỏ lỡ `conversation.closed`, `handoff.*` | chạy SSE thật | Đăng ký đúng 9 tên sự kiện của `chat/store.py` |
| 8 | **Số điện thoại nhập ở kênh Zalo bị gửi dưới khoá `zalo_id`** nên CRM không resolve được khách | chạy thật với SĐT trong `crm_seed.json` | Nhận diện số điện thoại và gửi `identifiers.phone` ở mọi kênh |
| 9 | Lỗi xử lý audio chỉ hiện ở panel upload, panel kết quả vẫn báo “chưa có dữ liệu” | chạy audio thật | Hiện lỗi ngay trong panel kết quả |
| 10 | Nhãn hồ sơ thiếu (`product_advised` hiện dạng khoá thô) | xem UI với memory thật | Bổ sung nhãn tiếng Việt, áp cả cho `must_not_ask` |

## 5. Giới hạn còn lại

| Hạng mục | Phân loại | Ghi chú |
|---|---|---|
| Tách người nói trong audio | BLOCKED_BY_CONFIG | Thiếu `sherpa_onnx` và model: cài extra `audio` rồi chạy `scripts/download_diarization_models.py`. ASR (`faster_whisper`) đã chạy được |
| Playground chạy thật, `POST /improvement/c5-demo` | Không nối có chủ đích | Tốn chi phí mô hình; c5-demo chạy lại pipeline C.5 |
| Ghi chú nội bộ, tiếp nhận phản hồi, ghi outcome khi đóng phiên | BACKEND_NOT_EXPOSED | Có logic hoặc CLI nhưng không có endpoint |
| Xuất bản tài liệu RAG, cập nhật Project Skills | BACKEND_NOT_EXPOSED | Chỉ mục dựng ngoài giao diện |
| Tạo / kích hoạt / rollback release C.5 | BACKEND_NOT_EXPOSED | Chỉ có CLI; DB chặn sửa release |
| Telephony, nghe trực tiếp, chuyển cuộc gọi | NOT_SUPPORTED | Repo không có module thoại |
| Catalog / đơn hàng qua HTTP, sửa CRM | NOT_SUPPORTED | Commerce MCP không kiểm quyền sở hữu phía máy chủ |
| Xác thực, phân quyền | NOT_SUPPORTED | `staff_id` tự khai ⇒ **chưa sẵn sàng production**, cần proxy TLS + đăng nhập + giới hạn tần suất |
| `conversation.recovery_required` | API integration | Đã đăng ký sự kiện, chưa dựng được tình huống restart để kiểm chứng |

## 6. Kết quả kiểm thử

```
# Không cần backend
node fontend/tests/run.cjs
  ui.test.cjs        42/42      contract.test.cjs  20/20
  states.test.cjs    23/23      demo.test.cjs      10/10
  ═══ 95/95 ═══

# Có FastAPI thật + dữ liệu kiểm thử (handoff đang chờ, đề xuất pending, tệp audio)
SUDO_API_BASE=http://127.0.0.1:8095 SUDO_TEST_HANDOFF=... SUDO_TEST_HANDOFF_CONV=... \
SUDO_TEST_PROPOSAL=... SUDO_TEST_AUDIO=... node fontend/tests/run.cjs
  live.test.cjs      19/19
  ═══ 114/114 ═══
```

Kịch bản chạy thật ngoài bộ test (ghi lại trong lần nghiệm thu này): một lượt tư vấn có gọi
commerce/RAG, một lượt khiến AI tự bàn giao, một lượt với khách có hồ sơ CRM để kiểm chứng
Identity + Memory, một phiên SSE thật, và phân trang trên 61 bản ghi.

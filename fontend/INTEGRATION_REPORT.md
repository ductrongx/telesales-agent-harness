# Báo cáo tích hợp & nghiệm thu Frontend ↔ Backend

Lần nghiệm thu cuối: **2026-11-22**. Backend dùng để kiểm chứng là FastAPI của chính repo, chạy ở
cổng tạm `8095` với database kiểm thử riêng (`chat`, `memory`, `improvement`). Mô hình thật được
gọi **3 lượt** bằng cấu hình `fast` (DeepSeek, fallback `gpt-4.1-mini`) để kiểm chứng luồng Agent.
Không thao tác trên dữ liệu vận hành, không thêm endpoint hay module backend nào.

## 0. Phạm vi đợt nghiệm thu

Tiêu chí nghiệm thu là luồng **UI → FastAPI → LangGraph → Memory / CRM / MCP → Response → UI**,
kèm Handoff, Audio và C.5 trong phần backend đã hỗ trợ.

Authentication/Authorization **không thuộc phạm vi đợt này** (chốt 2026-11-22): không đăng
nhập/đăng xuất, không tài khoản và vai trò, không JWT/OAuth/RBAC, không thêm API, bảng database
hay middleware xác thực. `staff_id` giữ nguyên vai trò định danh nghiệp vụ và backend vẫn kiểm
`assigned_staff_id` để hai nhân viên không cùng tiếp nhận một phiên. Vì `staff_id` không phải
bằng chứng danh tính, hệ thống nên chạy trong môi trường phát triển hoặc mạng nội bộ đáng tin cậy.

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
| **Identity Resolver** | `GET /staff/conversations/{id}/context` | **End-to-end** | Nhập một SĐT có trong `dataset/btc/catalog/crm_seed.json` (không ghi lại số ở đây) ⇒ `identity.status = resolved`, trả đúng `customer_ref` |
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
| **Audio · toàn pipeline** | `POST /audio/recordings` | **End-to-end (thực thi)** | Bản ghi 61 s, hai người nói ⇒ 200 `completed` sau 50,3 s: ASR 34,4 s (`small`, `vi`) → diarization 10,3 s → alignment → trích xuất 4,2 s; UI hiện số người nói, 17 lượt kèm `speaker_id`, bảng thời gian và các điểm chưa rõ. Tệp không có lời nói ⇒ 422 `no_speech` |
| Audio · độ chính xác tiếng Việt | `POST /audio/recordings` | **Chưa kiểm chứng** | Bản ghi kiểm thử là TTS giọng tiếng Anh đọc tiếng Việt (máy không có giọng tiếng Việt): transcript sai nặng nên Perception trả `entities: []`, và diarization gom thành 3 nhóm trên 2 người nói. Cần một bản ghi người Việt thật để nghiệm thu chất lượng |
| C.5 · trạng thái kho | `GET /improvement/status` | **End-to-end** | Hiển thị `default_reviewer`, `scene_id`, trạng thái demo |
| C.5 · danh sách + chi tiết | `GET /improvement/proposals[/{id}]` | **End-to-end** | Chi tiết hiển thị `draft`, `strategy`, `guardrails`, `feedback`, `review_decisions` |
| **C.5 · duyệt đề xuất** | `POST /improvement/proposals/{id}/review` | **End-to-end** | `EX-ITEST-001` ⇒ `status=approved`, DB ghi `reviewer_id=qa-reviewer` + lý do |
| Cuộc gọi (hotline) | `GET /conversations` lọc kênh | Successful execution | Trang lọc `channel=hotline`; nêu rõ không có tổng đài |
| Kênh tương tác / Liên hệ | `GET /conversations` tổng hợp | Successful execution | Bảng kênh và danh bạ theo `customer_ref` |
| Cài đặt · kiểm tra kết nối | `GET /conversations?limit=1` | **End-to-end** | Hiển thị “Đã kết nối” kèm giờ cập nhật |
| Playground · xem trước | — (không gọi mạng) | API integration | `ui.test.cjs`: không phát sinh request |
| Playground · chạy thật | `POST /conversations` + `/messages` | BLOCKED_BY_CONFIG | Khoá sau công tắc “Cho phép ghi”; không chạy trong kiểm thử để giới hạn chi phí |
| Demo Mode `?demo=1` | — | MOCK_ONLY | `demo.test.cjs`: 0 request mạng |

## 3b. Phục vụ UI cùng origin với API

FastAPI phục vụ luôn giao diện: `mount_ui` trong `api/app.py` gắn `/assets` (StaticFiles) và trả
`fontend/index.html` cho `/`, `/chat`, `/chat/{path}`, `/workspace`, `/workspace/{path}`. Không có
endpoint nghiệp vụ nào được thêm và `/openapi.json` vẫn đúng 18 path / 20 operation; các route UI
đặt `include_in_schema=False`.

| Đã kiểm chứng | Bằng chứng |
|---|---|
| Một lệnh, một cổng | `python -m ecommerce_callcenter_agent.main` ⇒ `/workspace`, `/chat`, `/docs`, `/conversations` cùng trên cổng 8000 |
| Deep-link và tải lại trang | Chrome headless mở `/workspace/queue` ⇒ tiêu đề “Hàng đợi bàn giao”, nav đúng mục, asset nạp từ `/assets/` |
| Không cần cấu hình địa chỉ API | Cài đặt hiện “Đang dùng cùng origin”, danh sách phiên tải được mà không nhập gì, không cần `API_CORS_ORIGINS` |
| Asset không tồn tại không trả HTML | `/workspace/assets/styles.css`, `/chat/x/app.js`, `/favicon.ico` ⇒ 404 JSON |
| SSE không đổi | Đóng phiên từ tiến trình khác ⇒ stream trả `event: conversation.closed` |
| Demo Mode không đổi | `/workspace?demo=1` render dữ liệu mẫu, không gọi backend |
| Hợp đồng API không đổi | `tests/test_api_ui.py` khoá số operation = 20 và kiểm tra route nghiệp vụ vẫn ưu tiên |

Bố cục asset trong `index.html` phải dùng đường dẫn từ gốc (`/assets/...`) vì cùng một tệp phục vụ
mọi độ sâu route; bản mở bằng `file://` vẫn dùng đường dẫn tương đối.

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
| 11 | UI không hiển thị **số người nói** — dữ liệu `segments[].speaker_id` của diarization bị bỏ qua, chỉ hiện số lượt | chạy diarization thật | Đếm `speaker_id` khác `unknown` từ `segments` + `turns`, hiện “N người · M lượt” |
| 12 | Thực thể khách **đã từ chối** (`polarity: retract`) hiển thị y như giá trị khách chọn, không có trích dẫn bằng chứng | đối chiếu `Entity` trong `agent/contracts.py` | Hiện nhãn “khách đã bỏ / đang hỏi” và trích dẫn `source_text` |
| 13 | Khoá memory mới `product_interest` (sản phẩm khách chỉ hỏi tới, tách khỏi `product_advised` từ 2026-11-23) và `honorific` hiện dạng khoá thô | đối chiếu `memory/keys.py` sau thay đổi lõi agent | Bổ sung nhãn "Sản phẩm khách quan tâm", "Cách xưng hô" |
| 14 | Backend giờ luôn stream và phát `message_delta` từng câu, UI không nghe nên vẫn chờ cả câu trả lời | đối chiếu `chat/service.py` sau thay đổi lõi agent | Nghe `message_delta`, hiện bản nháp "đang trả lời" ở trang khách và màn nhân viên; bản nháp ẩn khi tin agent (`in_reply_to`) về hoặc có `message.processed`; câu của lượt đã có trả lời khi SSE phát lại không hiện lại |

## 5. Giới hạn còn lại

| Hạng mục | Phân loại | Ghi chú |
|---|---|---|
| Chất lượng ASR / Perception trên tiếng Việt thật | Chưa kiểm chứng | Pipeline đã chạy trọn vẹn, nhưng chỉ với audio tổng hợp giọng không phải tiếng Việt. Cần bản ghi người thật (hoặc audio dataset của nhóm) rồi chạy lại với `SUDO_TEST_AUDIO` |
| Pin `sherpa-onnx>=1.12,<3` trong `pyproject.toml` | Lỗi phía backend — chỉ báo cáo | `audio/diarization.py` truyền `window_shift_ratio`, tham số chỉ có từ **1.13.0**. Cài 1.12.40 ⇒ `TypeError` ⇒ API trả 503 `diarization_failed`. Môi trường này còn bị Windows Smart App Control chặn DLL của 2.0.2. Bản chạy được đã kiểm chứng: **1.13.8** |
| Playground chạy thật, `POST /improvement/c5-demo` | Không nối có chủ đích | Tốn chi phí mô hình; c5-demo chạy lại pipeline C.5 |
| Ghi chú nội bộ, tiếp nhận phản hồi, ghi outcome khi đóng phiên | BACKEND_NOT_EXPOSED | Có logic hoặc CLI nhưng không có endpoint |
| Xuất bản tài liệu RAG, cập nhật Project Skills | BACKEND_NOT_EXPOSED | Chỉ mục dựng ngoài giao diện |
| Tạo / kích hoạt / rollback release C.5 | BACKEND_NOT_EXPOSED | Chỉ có CLI; DB chặn sửa release |
| Telephony, nghe trực tiếp, chuyển cuộc gọi | NOT_SUPPORTED | Repo không có module thoại |
| Catalog / đơn hàng qua HTTP, sửa CRM | NOT_SUPPORTED | Commerce MCP không kiểm quyền sở hữu phía máy chủ |
| Đăng nhập, tài khoản, phân quyền | Ngoài phạm vi (chốt 2026-11-22) | Không làm trong đợt này: không JWT/OAuth/RBAC, không thêm API hay middleware xác thực. `staff_id` chỉ là định danh nghiệp vụ, không phải bằng chứng danh tính ⇒ chạy trong môi trường phát triển hoặc mạng nội bộ đáng tin cậy |
| `conversation.recovery_required` | API integration | Đã đăng ký sự kiện, chưa dựng được tình huống restart để kiểm chứng |

## 5b. Bật tách người nói (diarization)

Chức năng đã có trong `audio/diarization.py`; chỉ thiếu gói và model. Các bước đã chạy trong
môi trường kiểm thử, **không sửa một dòng backend nào**:

```powershell
# 1. Extra `audio` trong pyproject.toml là alias rỗng — sherpa-onnx đã là dependency mặc định
.\.venv\Scripts\python.exe -m pip install "sherpa-onnx==1.13.8"   # 1.12.x thiếu window_shift_ratio
# 2. Model về models/diarization/sherpa-onnx (Git bỏ qua thư mục này)
.\.venv\Scripts\python.exe scripts\download_diarization_models.py
```

Không cần biến môi trường nào: `DiarizationConfig` mặc định đã trỏ đúng backend `sherpa-onnx`
và thư mục `models/diarization/sherpa-onnx`. Tải về gồm `sherpa-onnx-pyannote-segmentation-3-0/model.onnx`
(5,9 MB) và `nemo_en_titanet_small.onnx` (40 MB).

Hai chỗ chặn đã gặp và cách xử lý:

| Hiện tượng | Nguyên nhân | Xử lý |
|---|---|---|
| 503 `diarization_unavailable` | `sherpa-onnx` 2.0.2 cài được nhưng DLL `_sherpa_onnx.pyd` bị Windows Smart App Control chặn (CodeIntegrity event 3077) | Dùng bản 1.13.8, nạp được dưới chính sách hiện tại |
| 503 `diarization_failed` | 1.12.40 chưa có tham số `window_shift_ratio` mà `diarization.py` truyền vào ⇒ `TypeError` | Nâng lên 1.13.0+; pin trong `pyproject.toml` nên siết lại (lỗi backend, chỉ báo cáo) |

## 6. Kết quả kiểm thử

```
# Không cần backend
node fontend/tests/run.cjs
  ui.test.cjs        45/45      contract.test.cjs  20/20
  states.test.cjs    30/30      demo.test.cjs      10/10
  ═══ 105/105 ═══

# Có FastAPI thật + dữ liệu kiểm thử (handoff đang chờ, đề xuất pending, tệp audio)
SUDO_API_BASE=http://127.0.0.1:8095 SUDO_TEST_HANDOFF=... SUDO_TEST_HANDOFF_CONV=... \
SUDO_TEST_PROPOSAL=... SUDO_TEST_AUDIO=... node fontend/tests/run.cjs
  live.test.cjs      23/23
  ═══ 121/121 ═══
```

Kịch bản chạy thật ngoài bộ test (ghi lại trong lần nghiệm thu này): một lượt tư vấn có gọi
commerce/RAG, một lượt khiến AI tự bàn giao, một lượt với khách có hồ sơ CRM để kiểm chứng
Identity + Memory, một phiên SSE thật, và phân trang trên 61 bản ghi.

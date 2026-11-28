# Đặc tả Hợp đồng 3 MCP Server & Ranh giới Phân quyền

> Đặc tả kỹ thuật chi tiết cho tầng giao tiếp công cụ theo chuẩn **Model Context Protocol (MCP)** (`src/ecommerce_callcenter_agent/mcp_servers/`, `src/ecommerce_callcenter_agent/tools/` và `configs/mcp.json`), bổ trợ cho Mục 5 của [ARCHITECTURE.md](../ARCHITECTURE.md).

---

## 1. Kiến trúc 3 Máy chủ MCP & Quy ước Ánh xạ Tên Công cụ

Toàn bộ năng lực tra cứu dữ liệu, giao dịch đơn hàng, tìm kiếm chính sách và đọc/ghi bộ nhớ dài hạn được đóng gói thành **3 máy chủ MCP độc lập** giao tiếp qua `stdio` JSON-RPC với kiểm tra lược đồ chặt (`additionalProperties: false`):

| Máy chủ MCP | Module triển khai | Số công cụ | Nguồn dữ liệu / Hậu phương | Đối tượng được phép gọi |
| :--- | :--- | :---: | :--- | :--- |
| **`mcp-commerce`** | `mcp_servers/commerce_server.py` | 10 | Bọc trực tiếp `dataset/btc/eval/mock_tools.py` | 9 tool `model_safe` (qua `Action Guard`) + 1 tool `trusted` |
| **`mcp-rag`** | `mcp_servers/rag_server.py` | 1 | Chỉ mục `outputs/rag/index.json` + Jina v3 Hybrid | `model_safe` (Host tự tiêm ngày hiệu lực) |
| **`mcp-memory`** | `mcp_servers/memory_server.py` | 8 | Kho `memory.sqlite3` (4 tầng bộ nhớ) | **100% `trusted`** (chỉ Harness gọi, ẩn khỏi LLM) |

### Ánh xạ 2 chiều định danh công cụ (LLM/MCP ↔ Chuẩn chấm BTC)
Các API gọi hàm của nhà cung cấp LLM yêu cầu tên hàm chỉ chứa chữ cái, số và dấu gạch dưới (`^[a-zA-Z0-9_-]+$`), trong khi bộ chấm `evals/reference_eval.py` của BTC kiểm tra tên công cụ phân cấp có dấu chấm:
- Khi đăng ký với LLM: sử dụng tên gạch dưới (`pricing_get_quote`, `order_create`, `policy_search`…).
- Khi thực thi và ghi nhật ký đánh giá (`ToolResult.business_name`): tự động ánh xạ ngược về đúng tên chuẩn của BTC (`pricing.get_quote`, `order.create`, `policy.search`…).

---

## 2. Ranh giới Phân quyền & Tham số do Host Tiêm Cưỡng bức

Để ngăn chặn triệt để lỗi mô hình tự điền nhầm số điện thoại của khách khác, tra cứu sai ngày nghiệp vụ hoặc đọc lén hồ sơ khi chưa xác minh danh tính, tầng `tools/` và `guardrails/action.py` áp dụng cơ chế **Host-Injected Parameters**:

| Tham số nhạy cảm | Công cụ áp dụng | Quy tắc cưỡng bức tại tầng Host |
| :--- | :--- | :--- |
| `customer_phone` | `order.create`, `schedule.callback`, `handoff.transfer` | LLM không được tự truyền tùy ý; Host ghi đè bằng SĐT đã xác thực của phiên hiện tại. |
| `on` *(ngày hiệu lực)* | `inventory.check`, `pricing.get_quote`, `pricing.quote_order`, `order.create` | Host tự động gắn `call_date` của phiên để đảm bảo tồn kho và khuyến mãi luôn tính đúng ngày gọi. |
| `call_date` & `source_query` | `policy.search` | Host tự gắn ngày phiên và câu hỏi gốc của khách để lọc đúng phiên bản điều khoản chính sách. |
| `_internal_price_floor_vnd` | Đầu ra `catalog.search`, `pricing.*` | Bị cắt bỏ kép (**double-stripping**) ngay tại đầu ra của `mcp-commerce` và một lần nữa tại `Result Guard` trước khi vào lịch sử LLM. |

---

## 3. Đặc tả Chi tiết 10 Công cụ Nghiệp vụ (`mcp-commerce`)

| Tên chuẩn BTC (Tên LLM) | Phân quyền | Tham số đầu vào chính | Đầu ra & Ràng buộc an toàn tại `Action Guard` |
| :--- | :---: | :--- | :--- |
| **`crm.get_customer`** (`crm_get_customer`) | `trusted` | `phone`, `zalo_id`, `fb_id` | Chỉ nút `identity` của Harness được gọi. Trả danh sách ứng viên khớp để phát hiện trường hợp dùng chung SĐT (`ambiguous`). |
| **`catalog.search`** (`catalog_search`) | `model_safe` | `query`, `category`, `filters` | Tìm kiếm sản phẩm theo tên, ngành hàng, thuộc tính kỹ thuật; trả danh sách SKU kèm biến thể cỡ/màu và giá niêm yết cơ sở (đã lọc bỏ giá sàn nội bộ). |
| **`inventory.check`** (`inventory_check`) | `model_safe` | `sku`, `size`, `color`, `[on]` | Kiểm tra số lượng tồn kho khả dụng theo kho/biến thể tại đúng ngày `on = call_date`. |
| **`pricing.get_quote`** (`pricing_get_quote`) | `model_safe` | `sku`, `qty`, `size`, `color`, `promo_code`, `[on]` | Trả đơn giá chuẩn `list_price_vnd`, `final_price_vnd` và **4 danh sách giải thích mã khuyến mãi**: `applied_promos` (đã áp), `expired_promos` (đã hết hạn), `ineligible_promos` (chưa đủ điều kiện), `not_applied_exclusive` (không cộng dồn). |
| **`pricing.quote_order`** (`pricing_quote_order`) | `model_safe` | `lines: [{sku, qty, size, color}]`, `promo_code`, `trade_in`, `[on]` | Báo giá toàn bộ giỏ hàng nhiều món, xử lý chính xác các ưu đãi chéo nhiều sản phẩm (như giảm chiếc thứ hai `AIR-2ND-50` hoặc thu cũ đổi mới `TRADE-IN-AP`) và phí vận chuyển tổng đơn. |
| **`order.create`** (`order_create`) | `model_safe` + **Cổng khóa chặt** | `items`, `address`, `payment_method`, `promo_code` *(Host tiêm `customer_phone`, `on`)* | **`Action Guard` chặn cứng nếu thiếu 1 trong 4 điều kiện**: (1) Khách đã nhận diện duy nhất; (2) Mọi SKU trong đơn đã có `quote_snapshot` hợp lệ trong phiên; (3) Có tín hiệu đồng ý chốt đơn rõ ràng của khách; (4) Không chứa bất kỳ SKU nào khách vừa tuyên bố hủy/bỏ (`retracted_skus`). |
| **`order.status`** (`order_status`) | `model_safe` + **Kiểm chủ sở hữu** | `order_id` | Do hàm mock gốc kết hợp điều kiện tìm kiếm theo phép `OR`, Host **bắt buộc kiểm tra `order_id` thuộc danh sách đơn của đúng khách hàng đã xác minh** trước khi cho phép truy vấn. |
| **`order.update`** (`order_update`) | `model_safe` + **Kiểm chủ sở hữu** | `order_id`, `action` (`exchange_size`, `exchange_product`, `return`, `update_address`), `payload` | Chỉ thực thi trên đơn thuộc sở hữu của khách đã xác minh; tuân thủ thời hạn đổi trả và trạng thái vận đơn hiện tại. |
| **`schedule.callback`** (`schedule_callback`) | `model_safe` | `callback_at`, `reason`, `notes` *(Host tiêm `customer_phone`)* | Kiểm tra và chuẩn hóa khung giờ gọi lại hợp lệ theo lịch làm việc hành chính (`LN-01`) và lịch nghỉ lễ (`LN-02`); đồng thời ghi vào bảng điều hành `/workspace/callbacks`. |
| **`handoff.transfer`** (`handoff_transfer`) | `model_safe` | `reason`, `priority`, `summary`, `open_questions`, `quoted_items`… *(9 trường chuẩn BTC)* | Chuyển phiên sang hàng đợi nhân viên kèm **Handoff Brief** đầy đủ ngữ cảnh và kích hoạt ngay `Copilot` trên giao diện `/workspace`. |

---

## 4. Công cụ Chính sách (`mcp-rag`) & Bộ nhớ Dài hạn (`mcp-memory`)

### 4.1. `mcp-rag`
- **`policy.search` (`policy_search` — `model_safe`)**: Nhận `query`, `top_k` (mặc định `5`) và `order_created_at` (tùy chọn); Host tự bổ sung `call_date`. Trả về các đoạn chính sách công khai hợp lệ theo ngày hiệu lực kèm mã trích dẫn (`doc_id`, `section_code`) và cờ báo nếu câu hỏi chạm vùng thông tin hạn chế (`restricted_hit: true` nhưng nội dung bị làm rỗng).

### 4.2. `mcp-memory` (8 công cụ nội bộ `trusted`)
Toàn bộ 8 công cụ dưới đây chỉ được tầng điều phối Python của Harness gọi trực tiếp với định danh đã khóa theo phiên:
1. `memory.read_profile` — Đọc các sự thật hồ sơ đang hiệu lực (`active`, trong hạn `TTL`).
2. `memory.read_brief` — Truy xuất gói dữ liệu tổng hợp phục vụ lắp ghép `Call Brief`.
3. `memory.write_fact` — Ghi ứng viên sự thật qua cổng kiểm duyệt `L1–L5`.
4. `memory.open_episode` — Mở biên bản phiên liên hệ mới gắn với kênh và `Journey`.
5. `memory.append_event` — Ghi nhận sự kiện báo giá xác thực (`Quote History`) hoặc hành động công cụ trong phiên.
6. `memory.close_episode` — Đóng phiên, lưu tóm tắt kết quả và các đầu việc còn mở (`open_items`).
7. `memory.receipt` — Kiểm tra biên nhận bất biến phục vụ kiểm toán truy vết ghi bộ nhớ.
8. `memory.erase` — Đặt `tombstone` và xóa toàn bộ dữ liệu khách hàng theo yêu cầu quyền riêng tư.

---

## 5. Chuẩn hóa Khung Lỗi (`Error Envelope`) & Quy tắc Chống Tạo Đơn Trùng

Mọi phản hồi lỗi từ cả 3 máy chủ MCP được chuẩn hóa về một cấu trúc thống nhất `{ok: false, error_kind, code, message, retryable}` gồm 5 phân loại:
- `validation`: Sai kiểu tham số hoặc thiếu trường bắt buộc (cho phép mô hình sửa tham số tối đa 1 lần trong ngân sách vòng lặp).
- `business`: Lỗi quy tắc nghiệp vụ (mã giảm giá hết hạn, sản phẩm hết size, đơn quá hạn đổi trả) — trả nguyên thông điệp rõ ràng để agent giải thích và đề xuất phương án thay thế cho khách.
- `transport` / `protocol`: Lỗi kết nối tiến trình MCP — được phép thử kết nối lại an toàn **chỉ đối với các công cụ chỉ đọc (`read-only`)**.
- `timeout`: Quá thời gian chờ phản hồi — trạng thái thực thi ở phía sau là **không xác định (`outcome unknown`)**. Đối với các công cụ thay đổi dữ liệu (`order.create`, `order.update`, `schedule.callback`), hệ thống **tuyệt đối cấm tự động gọi lại** để tránh tạo hai đơn hàng trùng cho khách, thay vào đó thông báo trung thực và chuyển nhân viên kiểm tra.

# Đặc tả Bộ nhớ Khách hàng Xuyên phiên & Xuyên kênh

> Đặc tả kỹ thuật chi tiết cho Mục 4 của [ARCHITECTURE.md](../ARCHITECTURE.md) và kết quả đo lường tại [EVALUATION_REPORT.md](../EVALUATION_REPORT.md).

---

## 1. Mô hình Bộ nhớ Phân tầng (4 Tầng trong SQLite & AgentState)

Hệ thống tách biệt bộ nhớ khách hàng thành **4 tầng chuyên biệt** có vòng đời, phạm vi khóa và quy tắc kiểm duyệt riêng nhằm giải quyết đồng thời hai yêu cầu đối lập: **nhớ chính xác bối cảnh xuyên phiên** nhưng **không dùng lại giá/khuyến mãi cũ đã hết hiệu lực** và **không cho thông tin nhiễu làm bẩn hồ sơ dài hạn**.

| Tầng bộ nhớ | Nơi lưu trữ | Khóa định danh | Nội dung lưu trữ | Quy tắc vòng đời |
| :--- | :--- | :--- | :--- | :--- |
| **1. Working Memory** | `AgentState` (RAM theo phiên) | `conversation_id` | Các slot trong phiên (`stated → pending → confirmed`), giỏ hàng tạm, `quote_snapshot`, danh sách `retracted_skus` và `Call Brief` | Chỉ tồn tại trong phiên hiện tại; khách đổi ý hủy ngay trạng thái xác nhận cũ. |
| **2. Episodic & Journey Memory** | `memory.sqlite3` (`episode`, `journey`) | `customer_ref` + `journey_id` | Tóm tắt từng cuộc liên hệ, kênh tương tác (`hotline`, `zalo`, `facebook`), kết quả (`ordered`, `callback`, `handoff`), việc còn mở (`open_items`) | Bền vững xuyên phiên; các phiên có cùng nhu cầu sản phẩm xác thực được gom chung vào một `Journey`. |
| **3. Profile Memory** | `memory.sqlite3` (`profile_fact`) | `customer_ref` + `(kind, key, scope_sku)` | Sự thật bền vững hoặc bán bền vững của khách (diện tích phòng, gia đình có trẻ nhỏ, cỡ giày theo dòng SP, khu vực giao hàng, ngân sách…) | Kèm nguồn trích dẫn gốc (`provenance`), số phiên bản (`revision`) và thời hạn sống (`TTL`). |
| **4. Quote History** | `memory.sqlite3` (`quote_record`) | `customer_ref` + `sku` + `quoted_on` | Lịch sử các mức giá và mã khuyến mãi mà **agent đã thực sự đọc ra cho khách** ở các phiên trước | **Không bao giờ** dùng trực tiếp để báo giá ở phiên mới; chỉ dùng để đối chiếu độ tươi với `pricing.get_quote(on=call_date)`. |

---

## 2. Nhận diện Đa kênh & Chống rò rỉ Hồ sơ khi dùng chung SĐT

Module `identity/` hợp nhất các định danh từ nhiều kênh (`phone`, `zalo_id`, `fb_id`) thông qua `crm.get_customer` về một mã tham chiếu nội bộ `customer_ref`:

- **4 trạng thái nhận diện nghiêm ngặt**:
  1. `anonymous`: Khách nhắn từ kênh chưa liên kết CRM và chưa cung cấp định danh.
  2. `new`: Khách cung cấp SĐT hợp lệ nhưng chưa từng có hồ sơ trong CRM/bộ nhớ.
  3. `ambiguous`: Một số điện thoại khớp với **nhiều hơn một hồ sơ khách hàng** (ví dụ hai thành viên trong gia đình dùng chung SĐT mua hàng).
  4. `resolved`: Định danh khớp duy nhất một khách hàng, hoặc đã phân giải thành công từ trạng thái `ambiguous`.
- **Cơ chế bảo vệ trường hợp dùng chung SĐT (`identity/self_identification.py`)**:
  - Khi `status == ambiguous`, nút `retrieval` **tuyệt đối không nạp** bất kỳ thông tin `Profile`, `Episode` hay đơn hàng nào vào ngữ cảnh của mô hình.
  - Chỉ khi khách tự giới thiệu tên xưng hô khớp duy nhất với một ứng viên trong danh sách trùng SĐT, hệ thống mới chuyển sang `resolved` cho đúng cá nhân đó và mở khóa nạp `Call Brief`.

---

## 3. Đường ghi Bộ nhớ có Kiểm duyệt 5 Bước (`L1 → L5`)

Việc ghi bộ nhớ (`agent/memory.py` + `memory/`) chạy bất đồng bộ sau khi câu trả lời cuối lượt đã vượt qua `Output Guard`, đi qua 5 cổng lọc tuần tự:

```mermaid
flowchart LR
    L1["L1 · Phân loại nguồn<br/>(user_utterance · tool_result · agent_claim)"] --> L2["L2 · Trích xuất ứng viên<br/>(kind · key · value · scope_sku · evidence)"]
    L2 --> L3{"L3 · Cổng kiểm duyệt<br/>(Admission Gate)"}
    L3 -- "Từ chối: chưa resolved / agent tự suy diễn / giá khách tự nêu" --> DROP["Loại bỏ an toàn"]
    L3 -- "Hợp lệ" --> L4["L4 · Đối soát nguyên tử<br/>(create · promote · supersede · defer)"]
    L4 --> L5[("L5 · Sổ cái SQLite STRICT<br/>(Idempotent + Provenance + TTL)")]
```

### Quy tắc chống đầu độc bộ nhớ tại `L3` và đối soát tại `L4`
1. **Chặn suy diễn của mô hình (`agent_claim`)**: Các câu nói do LLM tự diễn đạt không bao giờ được ghi ngược thành sự thật hồ sơ khách hàng (`Profile Memory`). Chỉ lời khách nói rõ ràng (`user_utterance` kèm đoạn trích nguyên văn) hoặc kết quả xác thực từ công cụ (`tool_result`) mới được xét duyệt.
2. **Chặn giá truyền miệng / đối thủ xâm nhập `Quote History`**: Nếu khách nói *"hôm qua xem livestream thấy mẫu này giá 1 triệu"*, con số này chỉ được ghi nhận là kỳ vọng của khách trong phiên, **tuyệt đối không** ghi vào `Quote History` của cửa hàng. Một bản ghi `Quote History` chỉ được tạo khi đồng thời thỏa hai điều kiện: `pricing.get_quote` trả về mức giá đó **và** câu trả lời cuối cùng của agent thực sự đọc mức giá đó cho khách.
3. **Cập nhật ghi đè nguyên tử khi khách đổi ý (`L4 Reconcile`)**:
   - Phân biệt phạm vi theo sản phẩm (`scope_sku`, ví dụ cỡ giày `42` của mẫu *RunLite 2 Pro*) với phạm vi toàn cục của khách (`delivery_area`, `room_area_m2`).
   - Khi khách thay đổi lựa chọn (*"thôi đổi sang màu trắng giúp anh"*), `L4` thực hiện trong cùng một giao dịch SQLite: đánh dấu bản ghi cũ `status = superseded` (trỏ `superseded_by` tới bản ghi mới) và kích hoạt bản ghi mới với `revision + 1`. Nhờ đó `Call Brief` ở các phiên sau chỉ hiển thị lựa chọn mới nhất.
4. **Chống ghi trùng (`L5 Idempotency`)**: Mỗi sự kiện ghi mang khóa băm tất định theo `(conversation_id, turn_index, kind, key, scope_sku, normalized_value)`, đảm bảo chạy lại cùng một lượt không tạo bản sao dư thừa.

---

## 4. Thời hạn sống (TTL), Độ tươi Dữ liệu & Lắp ghép Call Brief

### 4.1. Chính sách TTL theo nhóm thông tin (`memory/keys.py`)

| Nhóm dữ kiện (`kind`) | Ví dụ điển hình | Thời hạn hiệu lực (TTL) | Hành vi khi hết hạn tại `call_date` |
| :--- | :--- | :---: | :--- |
| **Đặc điểm bền vững (`trait`)** | Gia đình có trẻ nhỏ, cơ địa nhạy cảm bụi, cỡ chân chuẩn | **365 ngày (12 tháng)** | Không đưa vào `must_not_ask`; nếu cần phải hỏi xác nhận nhẹ nhàng |
| **Thông tin giao nhận (`logistics`)** | Khu vực giao hàng, khung giờ nhận hàng quen thuộc | **180 ngày (6 tháng)** | Chuyển từ thông tin mặc định sang gợi ý cần xác nhận lại |
| **Nhu cầu mua sắm đang mở (`need`)** | Dòng sản phẩm đang cân nhắc, ngân sách dự kiến | **90 ngày (3 tháng)** | Tự động đóng hành trình cũ, không áp đặt vào nhu cầu mới |
| **Rào cản tạm thời (`blocker`)** | *"Đợi hỏi ý kiến gia đình"*, *"chờ cuối tháng lĩnh lương"* | **30 ngày** | Hết hạn tự động để tránh nhắc lại lý do trì hoãn đã lỗi thời |

### 4.2. Kiểm tra độ tươi (`memory/freshness.py`) & Dựng `Call Brief` ≤ 800 token
Ngay khi nhận diện thành công khách quen (`identity == resolved`), nút `retrieval` và `brief` thực hiện **hoàn toàn bằng code tất định** (không gọi LLM, độ trễ đo thực tế `p50 = 44 ms`, `p95 = 100 ms` trên bộ Public):
1. Đọc hồ sơ đang hiệu lực (`active` và chưa quá `TTL` tính tại `call_date`), các `Episode` gần nhất và `Quote History`.
2. Với mỗi SKU từng báo giá hoặc đang nằm trong hành trình mở, gọi đối chiếu `pricing.get_quote(sku, on=call_date)` và `inventory.check(sku, on=call_date)`:
   - Nếu mã khuyến mãi cũ đã hết hạn hoặc mức giá thay đổi → sinh cảnh báo **`stale_warnings`** ghim thẳng vào `Call Brief` để agent chủ động thông báo minh bạch cho khách.
   - Nếu biến thể khách từng chọn nay tạm hết hàng → gắn cảnh báo tồn kho để agent gợi ý biến thể/mẫu thay thế.
3. Tổng hợp danh sách **`must_not_ask`** (các slot đã có giá trị `active`) cấp cho cả prompt điều phối lẫn tầng chặn `Ask Guard`.

---

## 5. Quyền được Lãng quên & Xóa Dữ liệu Khách hàng (`memory.erase`)

Để đáp ứng yêu cầu bảo vệ quyền riêng tư ở mức nâng cao (M2):
1. Khi quản trị viên hoặc quy trình xử lý yêu cầu xóa dữ liệu kích hoạt `erase_customer(customer_ref)` (qua API quản trị hoặc công cụ `trusted` `memory.erase`), hệ thống ghi ngay một bản ghi **bia mộ (`tombstone`)** có hiệu lực tức thời.
2. Mọi truy vấn đọc bộ nhớ hoặc dựng `Call Brief` kiểm tra bảng `tombstone` đầu tiên và trả về rỗng ngay lập tức.
3. Trong cùng quy trình, hệ thống xóa toàn bộ bản ghi thuộc `customer_ref` trên `memory.sqlite3` (`profile_fact`, `episode`, `journey`, `quote_record`, liên kết định danh) đồng thời dọn sạch hội thoại liên quan và khóa giải mã tương ứng trong `chat.sqlite3` (`PIIVault`).

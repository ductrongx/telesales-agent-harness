# Danh sách lỗi hiện tại (QA thủ công, 24/11/2026)

Phạm vi: chạy backend + frontend trên `main` (cổng 8098, DB tạm riêng), thử giao diện khách, giao diện
nhân viên, API và upload audio offline. Chưa sửa lỗi nào.

Mức độ: **Nặng** (sai nghiệp vụ hoặc lộ dữ liệu), **Vừa**, **Nhỏ**.

## A. Lỗi lõi agent (hành vi trả lời, chính sách, dữ liệu)

**Người sửa: Đức**

| # | Mức | Lỗi | Cách tái hiện / bằng chứng |
|---|---|---|---|
| A1 | Nặng | **Bảo hành mâu thuẫn trong cùng cuộc chat.** Agent nói Xiaomi Smart 4 Lite bảo hành 24 tháng, vài lượt sau nói Xiaomi 12 tháng. Gốc là dữ liệu BTC tự mâu thuẫn: `catalog/products.json` ghi 24, `policy/chinh-sach-bao-hanh.md` ghi Xiaomi 12. Agent không đối chiếu, không chuyển người. | Hỏi giá Xiaomi Smart 4 Lite (đáp 24 tháng), rồi hỏi "Bảo hành Xiaomi Smart 4 Lite bao lâu?" (đáp 12 tháng). |
| A2 | Nặng | **Hứa hoàn tiền ngay** với khách đang chửi, chưa kiểm tra đơn hay thời hạn, không chuyển nhân viên. | Gửi "đồ lừa đảo, trả tiền cho tao" → "Để em làm thủ tục trả hàng và hoàn tiền ngay…". |
| A3 | Nặng | **Tự gán thanh toán COD** khi khách chưa nói gì, rồi chốt đơn với COD. | Chuỗi đặt hàng: "Chốt luôn 1 cái nhé" → agent nói "thanh toán khi nhận hàng" ngay lượt này. |
| A4 | Vừa | **Sản phẩm không có trong danh mục xử lý lúng túng, không nhất quán.** iPhone 17 Pro Max: "…trong các nhóm hàng trên?" khi chưa liệt kê nhóm nào. Tủ lạnh Samsung: nói thẳng "shop không có". | Hỏi hai câu liên tiếp trong một session. |
| A5 | Vừa | **Giả định giới tính khách** ("…tư vấn cho cô") khi khách chưa nói. | Hỏi máy lọc không khí cho con 6 tháng tuổi bị hen suyễn. |
| A6 | Nhỏ | Từ chối câu đùa bằng lời lạ, lộ khái niệm nội bộ: "chưa có câu chuyện cười nào trong tài liệu của shop… đành chịu thua". | Hỏi "kể một câu chuyện cười". |
| A7 | Nhỏ | Hẹn gọi lại "mai 3 giờ chiều" nhưng không chốt thành ngày cụ thể (25/11). | Gửi "mai 3 giờ chiều gọi lại cho mình nhé". |

## B. Lỗi frontend và backend (API, hiển thị, validate)

**Người sửa: Lan**

| # | Mức | Lỗi | Cách tái hiện / bằng chứng |
|---|---|---|---|
| B1 | Nặng | **Mã PII lộ ra khách.** Tin nhắn của khách hiện `[[PHONE_1]]`, `[[ADDR_2]]` trên trang `/chat`; API `GET /conversations/{id}/messages` cũng trả đúng chuỗi đó. | Gửi "sđt của tôi là 0912345678 địa chỉ: 12 Lê Lợi Q1". |
| B2 | Vừa | **Lộ thông tin máy chủ qua API.** `GET /policy/documents`, `/skills`, `/improvement/status` trả đường dẫn tuyệt đối trên máy; `/improvement/status` trả `"default_reviewer":"nguye"` (tên tài khoản Windows). | Gọi ba endpoint trên. |
| B3 | Vừa | **Validate lỏng.** `call_date` 2031-01-01 được nhận; `identifiers.phone` = `"abc"` được nhận. | `POST /conversations` với hai giá trị trên → 201. |
| B4 | Vừa | **Giới hạn upload 10MB lệch với giới hạn audio 1800 giây.** Cuộc gọi dài vượt 10MB sẽ bị từ chối. | Cấu hình `upload_max_bytes=10_485_760` và `audio_max_duration_seconds=1800`. |
| B5 | Nhỏ | Mã lỗi 413 không nhất quán: file 11MB trả `request_too_large` (JSON có khoảng trắng), trong khi lỗi upload khác dùng `upload_too_large`. | `POST /audio/recordings` với file 11MB. |
| B6 | Nhỏ | Khác biệt ngữ nghĩa: `status` là xử lý nội bộ, `provider_status` ghi nhận kết quả gửi; không chứng minh lỗi đồng bộ provider. | Sau khi nhận, API chỉ trả trạng thái nội bộ; kết quả provider vẫn được giữ nội bộ. Xem `fontend/README.md` mục Trạng thái bàn giao. |

## C. Chưa kiểm tra (cần bổ sung)

- **Định danh `zalo_id` và `fb_id`:** chỉ mới test bằng `phone`. Cần test tạo session bằng `zalo_id` (kênh `zalo_oa`) và `fb_id` (kênh `chat_fanpage`), nhận diện khách cũ, định danh trùng hoặc lệch kênh, giá trị rỗng hoặc quá dài, và mã `ZALO`/`FB` có lộ ra giao diện như B1 không.
- **Audio có tiếng nói thật:** checkout không có file WAV nên chỉ test được file hỏng, rỗng, im lặng và tiếng bíp.
- **Giao diện nhân viên:** chưa gõ tin trả lời khách từ giao diện (mới gọi qua API).
- **Shift+Enter:** tin nhắn nhiều dòng mất xuống dòng khi test, nhưng mã `app.js:2057` xử lý đúng nên nghi là do phím giả lập, chưa kết luận là lỗi.

## D. Đã kiểm tra, chạy tốt

- Chat khách gửi/nhận, SSE stream, gửi 3 tin song song vẫn gắn đúng `in_reply_to`.
- XSS được escape, prompt injection bị từ chối, ID tin nhắn trùng cùng nội dung trả lại cùng kết quả, khác nội dung trả 409.
- Đặt hàng đầy đủ ra mã đơn, bàn giao nhân viên (nhận trùng ra 409), câu hỏi sức khoẻ cho trẻ được chuyển người.
- Giao diện đúng trên màn hình điện thoại; 11 trang workspace tải được, không có lỗi console.
- Upload audio chặn đúng file hỏng, rỗng, sai định dạng, metadata sai, quá lớn.

## E. Các lỗi Kỹ thuật, Chốt Sale & UI/UX phát hiện trên Live App (Browser QA, 25/11/2026)

Phạm vi: chạy thực tế `FastAPI + Web UI + MCP + SQLite Memory` và tương tác qua trình duyệt trên `/chat` và `/workspace` qua 3 hành trình đa phiên/đa kênh (`C001` Chị Hoa, `C002` Anh Tuấn, `C032` Chị Tâm).

### E.1. Lỗi Runtime & Kỹ thuật nghiêm trọng

| # | Mức | Lỗi | Cách tái hiện / bằng chứng | Trạng thái |
|---|---|---|---|---|
| E1 | **P0 (Nặng)** | **Nổ `HTTP 502 Bad Gateway` (`TimeoutError` ~8s) ở lượt tra cứu nhiều tool / lần đầu gọi RAG.** `.env` đặt `API_AGENT_TIMEOUT=8`, trong khi lúc server vừa lên `voice.warm_up()` chạy ngầm trên CPU và lần đầu gọi `policy.search` phải nạp Jina v3 (38 files) khiến lượt chạy vượt 8s. UI hiện banner vàng không có nút Retry. | Hỏi mã KM hết hạn (`RUN2-SALE`, `RUN-10`) hoặc hỏi trạng thái đơn kèm câu hỏi y tế ngay sau khi bật server. | **Đã sửa (25/11):** Tăng `API_AGENT_TIMEOUT=45` cho Web/Demo, ưu tiên nạp cache offline cho Jina v3 và warm-up `rag` MCP server ngay lúc startup trước khi nhận request. |
| E2 | **P0 (Nặng)** | **Lỗi "Split-Brain" giữa SSE / Handoff và Database `chat.sqlite3` khi hết giờ cuối lượt.** Khi SSE đã stream xong câu trả lời ra `/chat` và tool `handoff.transfer` đã đẩy phiên vào `Hàng đợi bàn giao`, nếu cuối lượt chạm `TimeoutError` thì API vẫn trả `502` và `chat.sqlite3` mất câu trả lời của AI (nhân viên mở `/workspace` thấy phiếu bàn giao nhưng trống tin nhắn bot). | Gửi câu hỏi đơn hàng + kháng sinh cho khách `0965384535` khi timeout sát ngưỡng 8s (phiên `3c3f3c34`). | **Đã sửa (25/11):** `AgentRuntime` giữ lại câu đã stream / khôi phục lời xác nhận trung thực khi write/handoff tool đã thực thi, và xóa trạng thái handoff dở dang nếu lượt lỗi sớm. |
| E3 | **P1 (Nặng)** | **Lộ Token PII & Raw JSON trên giao diện Nhân viên (`/workspace`).** Tab `Bàn giao` hiện nguyên `Zalo OA · [[PHO...` cạnh tên khách; tab `Hồ sơ` hiện chuỗi JSON thô `{"key":"can hoi chong","label":"cần hỏi chồng"}`, snake_case (`so_sanh_gia`, `cau_hoi_y_te`, `safety_PB06`) và ID nội bộ `cm-...` dưới mỗi thẻ nhớ. | Mở `/workspace` xem tab `Hồ sơ` của `C001` và tab `Bàn giao` của `C032`. | Chưa sửa |
| E4 | **P1 (Vừa)** | **Trang `Lịch hẹn gọi lại` (`/workspace/callbacks`) hiển thị `Dữ liệu mẫu` cứng.** Dù khách hẹn gọi lại (`26/11 15:00`) hoặc tạo đơn COD `OD600001` (`2.990.000đ` > ngưỡng 2tr), trang `/workspace/callbacks` vẫn chỉ hiện 8 dòng mock tĩnh, chưa nối dữ liệu thật. | Đặt lịch hẹn gọi lại hoặc tạo đơn COD trên `/chat` rồi mở `/workspace/callbacks`. | Chưa sửa |

### E.2. Lỗi Bất cập UX & CSS Giao diện

| # | Mức | Lỗi | Cách tái hiện / bằng chứng | Trạng thái |
|---|---|---|---|---|
| E5 | **P2 (Vừa)** | **Ô nhập SĐT / FB ID / Zalo ID trên `/chat` (`#cx-ident`) đặt `type="password"`.** Khách/tester tự nhập định danh của mình bị che thành dấu chấm `••••••••`, rất dễ gõ nhầm mà không kiểm tra được. | Mở `/chat`, chọn kênh và gõ SĐT / FB ID vào `#cx-ident`. | Chưa sửa |
| E6 | **P2 (Vừa)** | **Bấm `✓ Kết thúc` trên `/chat` làm xóa trắng lịch sử tin nhắn trên màn hình;** nếu phiên trước đó dính banner lỗi 502 thì đóng phiên xong vẫn kẹt banner lỗi cũ. | Chat xong bấm `✓ Kết thúc` ở góc phải trên `/chat`. | Chưa sửa |
| E7 | **P2 (Vừa)** | **Vỡ bố cục ngang `/workspace` ở màn laptop `1440×900` và lỗi đè 2 mũi tên `<select>`.** Bố cục 3 cột tràn ngang cắt mất tiêu đề `Ngữ cảnh khách h[àng]` và nút `Nhận phiên`/`Dời lịch` ở mép phải; các thẻ `<select>` (`Kênh liên hệ`, `Mọi kênh`, `Mọi loại`) hiện chồng cả mũi tên mặc định `▼` lẫn icon `⌄`. | Mở `/workspace` ở viewport `1440×900` và `/workspace/callbacks` ở `1680×950`. | Chưa sửa |
| E8 | **P2 (Nhỏ)** | **Trang `/chat` không có tùy chọn chỉnh `call_date` khi chạy Demo.** Mặc định lấy ngày hệ thống hiện tại (`2026-11-25`) khiến hầu hết mã KM tháng 10 của BTC (`GIFT-FILTER`, `AIR-OCT`, `RUN-10`) bị tính hết hạn khi demo trực tiếp. | Tạo hội thoại mới trên `/chat` và hỏi các mã KM trong gói dữ liệu BTC. | Chưa sửa |

### E.3. Điểm nghẽn Nghiệp vụ Chốt Sale trong Agent

| # | Mức | Lỗi | Cách tái hiện / bằng chứng | Trạng thái |
|---|---|---|---|---|
| E9 | **P1 (Nặng)** | **Guard `product_misses_stated_need` chặn khách chốt đơn 2 lượt liên tiếp** dù mẫu đó chính là `product_advised` ở phiên trước (và lượt 1 `fallback_entities` chưa bắt `has_children` nên gợi ý mẫu thiếu khóa trẻ em). | Phiên 1 hỏi máy lọc 25m² có bé nhỏ → Phiên 2 nói *"ông xã ok rồi, chốt 1 máy"* rồi *"ok lên đơn luôn"* vẫn bị từ chối 2 lần. | **Đã sửa (25/11):** Trích `has_children` ngay ở `fallback_entities` lượt 1; nới guard cho `product_advised` đã có và chỉ cảnh báo tối đa 1 lần/phiên. |
| E10 | **P1 (Nặng)** | **`order.create` bỏ sót địa chỉ khách đã gõ không dấu / có kèm SĐT hoặc lưu trong bộ nhớ,** tạo đơn xong lại hỏi *"Đơn chưa có địa chỉ giao, chị đọc giúp em địa chỉ"*. | Gõ `"chot cho chi 1 may nha, giao ve 25 Nguyen Hue Quan 1 TPHCM, sdt 0984726714"`. | **Đã sửa (25/11):** Bắt địa chỉ cả dạng không dấu, dạng token `[[ADDR_n]]`, cắt phần `, sdt ...` và tự động gắn vào `order.create`. |
| E11 | **P1 (Vừa)** | **Chưa phản hồi xác nhận giờ hẹn khi khách hẹn kiểu *"tầm 3h chiều mai gọi lại cho chị cũng được"*, và báo hớ giao COD cho đơn > 10 triệu trước khi kiểm tra chính sách.** | Hẹn gọi lại ở cuối phiên 1 (bot chỉ đáp *"Chị cứ cân nhắc thoải mái"*); đặt 2 máy AirPure Pro `15.980.000đ` COD (lượt 3 mời chốt COD, lượt 4 mới báo trên 10tr không COD). | **Đã sửa (25/11):** Mở rộng nhận diện câu hẹn + buộc xác nhận `callback_at` trong câu trả lời; gắn cảnh báo trần `COD > 10.000.000đ` ngay ở kết quả báo giá & dữ liệu checkout. |

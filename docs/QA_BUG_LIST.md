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
| B6 | Nhỏ | Handoff đã `accepted` nhưng `provider_status` vẫn là `queued`. | `POST /staff/handoffs/{id}/accept` rồi `GET` lại. |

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

# Bước 08 — Nhân viên nhận cuộc gọi và copilot (A10, A11)

## Mục tiêu
Case 3 của đề bằng giọng: bot chuyển máy kèm handoff brief, nhân viên nhận và nói chuyện (gõ hoặc micro), copilot
cảnh báo khi nhân viên báo giá/khuyến mãi sai.

## Điều kiện trước
Bước 07.

## Việc cần làm
1. `voice/staff.py`:
   - `POST /voice/calls/{id}/takeover` (`staff_id`): dùng `accept_handoff`/owner sẵn có; bot im (owner = staff).
   - `POST /voice/calls/{id}/staff/say`: chữ của nhân viên → copilot kiểm → TTS giọng `staff` → khách nghe.
   - `POST /voice/calls/{id}/staff/offer`: track micro thứ hai của nhân viên, trộn vào đầu ra cho khách; lời khách phát
     sang nhân viên; STT trên track nhân viên gắn vai `staff`.
   - `POST /voice/calls/{id}/release`: trả cuộc gọi cho bot.
2. `voice/copilot.py`: `verifier.extract_claims` + `unsupported_claims(...)` với giá/KM lấy qua **client MCP riêng**
   (`CommerceMCPClient.from_config`) → `guard.alert{speaker:"staff", expected}`; với chữ gõ, kiểm **trước** khi đọc,
   nhân viên chọn "Vẫn gửi" / "Sửa". Gợi ý: hiện dữ kiện đúng từ tool.
3. Frontend màn `/workspace/calls/:id`: nút Nhận cuộc gọi · Gõ / Nói · Trả lại bot; khung cảnh báo copilot.

## Test
- Takeover khi đang có cuộc gọi: bot không phát thêm câu nào; nhân viên thứ hai nhận → 409.
- `staff/say` có giá sai → cảnh báo kèm giá đúng; giá đúng → không cảnh báo.
- `release` → bot nói tiếp ở lượt kế.

## Xong khi
Demo Cuộc 3: khách đòi gặp người → nhân viên nhận, báo sai giá → cảnh báo hiện ngay; test qua.

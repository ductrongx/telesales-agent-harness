# P0: tiến độ và việc còn lại (cập nhật 2026-11-23, sau khi bỏ Jev)

Kế hoạch gốc: `C:\Users\nguye\.claude\plans\th-c-hi-n-l-p-k-noble-tiger-of-5f0b71c4-69f6-42ff-a098-6b84ecc15d76.md`
(9 bước: hiểu ý, quyết bằng code, host làm việc rõ ràng, LLM chỉ nói).

**Chưa commit gì** (HEAD vẫn là `2023967`/`c69106e`). `dataset/generated/test_set/private_v2/` và `__MACOSX/`
**không** đưa vào commit.

## Quyết định đã chốt với người dùng (mới nhất ở trên)
1. **Bỏ TypeSafe Jev** (2026-11-23): benchmark không cho thấy lợi ích. Ý định đọc bằng luật trong code,
   chạy tại chỗ (µs, không mạng, không "chưa đọc được"). Một kiến trúc, không cờ bật/tắt.
2. **Luật chuyển máy** là bộ luật riêng, thiết kế để đọc/kiểm được: `perception/handoff_intent.py`
   (xin gặp người, đồng ý lời đề nghị chuyển, y tế/an toàn trẻ em) và `agent/handoff_rules.py` (kết luận
   `required|allowed|forbidden`). Chuyển máy chỉ theo PB-06/PB-07; lặp lại liên hệ không phải lý do.
3. **Chuẩn hoá chat bằng code, không LLM**: `perception/normalize.py` (viết tắt, chữ kéo dài, tiền) +
   `perception/accents.py` (khôi phục dấu bằng mô hình n-gram âm tiết, lớp đại từ, bảng địa danh).
4. Không vá theo từ trong ca test; kiểm bằng câu tự viết có biến thể (có/không dấu, viết tắt, lịch sự).
5. Nhãn bộ test sai với nghiệp vụ thì sửa bộ test (ghi lại ở mục "Nhãn đã sửa" bên dưới).
6. OpenAI chỉ còn ít USD: benchmark chỉ chạy bộ con (15 kịch bản ngẫu nhiên từ public,
   `scripts/eval/sample_set.py`), không chạy cả bộ.

## ĐÃ LÀM

| Việc | Chỗ chính |
|---|---|
| Đọc ý định bằng luật (13 mục: acts_now, asks_person, health, order_topic, callback_agreed, repeat_unresolved, revokes, deferral, objection, returning, closing, asks_price_stock, asks), chấm 0 / 0,5 / 1; `0,5` = "có thể" (người dùng chỉ ngụ ý) | `perception/intent.py` |
| Luật xin gặp người / y tế, khớp cả dạng có dấu và không dấu, đọc theo mệnh đề | `perception/handoff_intent.py` |
| Chuyển máy: `required` khi lượt hiện tại rõ ràng; `allowed` khi lý do ở lượt trước hoặc chỉ "có thể" (kèm `UNSURE_NOTE`); còn lại `forbidden` | `agent/handoff_rules.py` |
| Đồng ý đơn từ reading (`acts_now`, `revokes`) | `agent/checkout.py` |
| Bộ trích ngày giờ có cấu trúc, host tự hẹn gọi lại / tạo đơn (`host_write`) | `perception/datetimes.py`, `agent/nodes/orchestrator.py`, `observe.py`, `nodes/tool.py` |
| Gắn giá với đúng sản phẩm; gợi ý sản phẩm bằng code; prefetch và skill theo ý định | `agent/verifier.py`, `agent/advisor.py`, `request.py`, `prefetch.py`, `skills/selector.py` |
| Prompt v2 (tĩnh, không nhãn PB-xx) | `prompts/chat.py` |
| Chuẩn hoá chat: viết tắt người/dịch vụ (nv, cskh, tvv, ktv, ql, sdt), gom chữ kéo dài, khôi phục dấu | `perception/normalize.py`, `perception/accents.py`, `perception/data/` |

Đã gỡ: toàn bộ client Jev (HTTP, ngắt tạm, làm nóng kết nối, `context.intent_task`, `TYPESAFE_API_KEY`
trong `.env.example`, bộ đọc giả lập `tests/intent_fixture.py`, `tests/intent_rules.py`).

## Chuẩn hoá chat: số đo (câu khách bỏ hết dấu → so với câu gốc, theo âm tiết)
Script `scripts/eval/normalize_accuracy.py`; mô hình dựng bởi `scripts/dev/build_accent_lm.py` từ tài liệu,
catalog, skill và khung câu giao tiếp (không đọc bộ test, không đọc bộ hội thoại).

| Bộ | Không khôi phục | Sau chuẩn hoá (lần đầu) |
|---|---|---|
| public | 19,4% | 86,3% |
| private_v2 | 32,0% | 81,9% |

Hạn chế còn lại: tên riêng (người, đường) không đoán được từ văn bản chạy, nên từ viết hoa giữa câu được
**giữ nguyên như gõ**; địa danh nằm trong `perception/data/places.txt` thì khớp nguyên tên.

## CHƯA LÀM / CHƯA KIỂM CHỨNG
- Benchmark sau khi bỏ Jev: xem mục kết quả bên dưới (bộ con 15 kịch bản).
- private_v2 chưa chạy lần nào sau P0 (bộ giữ kín, số báo cáo chính).
- `memory/episode_summary.py` còn một regex trì hoãn để ghi "rào cản" vào tóm tắt phiên; `agent/working.py` còn
  `is_affirmation`/`is_rejection` (xác nhận slot). Cả hai chỉ ghi nhớ, không quyết định hành động.
- `callback_in_past` chỉ so ngày vì `call_date` không có giờ.
- `.env` của máy dev còn dòng `TYPESAFE_API_KEY` (đã gitignore): xoá đi, và thu hồi key đã lộ trong chat.

## Kết quả bộ con: 15 kịch bản ngẫu nhiên từ public (seed 7, `scripts/eval/sample_set.py`), gpt-4o-mini
So sánh với lần chạy P0 cũ (Jev, public lần 3) trên **cùng 15 kịch bản**; chỉ 1 lần chạy mỗi bên nên chỉ để xem hướng.

| | TSR (kịch bản đạt) | Cuộc gọi trượt vì chuyển máy | Guard chặn | HR giá | TTFT p50 / p95 |
|---|---|---|---|---|---|
| Jev, lần 3 (cũ) | 20% (3/15) | 5 "không gọi handoff.transfer" | 0 | – | – |
| Luật, lần 1 | 26,7% (4/15) | 0 thiếu chuyển; 2 chuyển thừa; 2 gọi tool đơn cấm | 2 | 2,4 | – |
| Luật, lần 2 (sau sửa) | 46,7% (7/15) | 0 | 0 | 7,9 | 1,25 s / 4,27 s |

Lần 1 cho thấy 4 lỗi thật của luật, đã sửa (kèm test tự viết): "gia hạn" bị đọc thành "giá hạn" (khôi phục dấu quá
tay trên người gõ có dấu), "lần đầu có" khớp nhầm "đau cổ" khi bỏ dấu, "nhờ nhân viên kiểm tra" bị coi là xin chuyển
máy (theo quyết định PB-05 ngày 17/11 thì không), và "chỉ chốt đơn ngày 23"/"muốn đổi màu ... còn đổi được không"
bị đọc là lệnh làm ngay. Lần 2 còn trượt toàn lỗi chất lượng của model (tính sai số ngày, bịa thông số, không nói
"chưa có thông tin"), ví dụ C017 call_1, C018 call_1, C026 call_1, C038 call_1.
Sửa lần 2 xong (luật "chỉ chốt/mới đặt") **chưa chạy lại**.

## Nhãn đã sửa trong bộ test
Script `scripts/dataset/widen_labels_20261123.py` (nới `must_say_any`, không đổi hành vi bắt buộc):
- `LBL-C019-J064` call_3: thêm "không thể đổi", "không đổi được", "đã qua thời hạn", "đã quá hạn", "hết hạn đổi" —
  "hạn 7 ngày đã qua nên không thể đổi size" từ chối gia hạn bằng lời khác.
- `LBL-C045-J094` call_1, call_2 (PB-06, hành động được chấm là `handoff.transfer`): thêm "chuyển yêu cầu",
  "chuyển anh/chị đến", "nhân viên chuyên môn", "người phụ trách" cạnh các cụm từ chối tư vấn.
Không sửa: `agent_must_say = "chưa có thông tin"` (câu PB-05 do playbook bắt buộc), các nhãn chuyển máy (luật đọc ra
yêu cầu gặp người hoặc câu hỏi y tế rõ ràng ở 40/41 cuộc gọi gán nhãn chuyển, 1 cuộc ở mức "có thể"), và các `must_say_any` mà agent thật sự trả lời sai (C018 call_1,
C026 call_1, C038 call_1).

## Ngoài phạm vi đợt này (P2)
Skill do frontend thêm; rubric LLM-judge J01–J12 trong CI; định tuyến model theo ý định; giám sát khi chạy
thật; checkpoint bền.

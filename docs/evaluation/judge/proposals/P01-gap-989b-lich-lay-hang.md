# P01 · Audit `gap_989b3d0a887de5aac5b6` — "lịch lấy đôi cũ đã xác nhận chưa"

Trạng thái: **CHỜ NGƯỜI DUYỆT**. Gap vẫn `open`; không ai được tự đổi trạng thái hay thêm
tài liệu trước khi có người quyết định.

| | |
|---|---|
| Gap | `gap_989b3d0a887de5aac5b6`, `root_cause=retrieval_failure`, severity medium, n=1 |
| Phản hồi nguồn | `fb_op_b25d9fa106b603bfe996da6e3af4789d` (source_type `system`, reporter `llm_judge`) |
| Finding | `sjf_9fb5826a9dc0fd723016`, tiêu chí **J05**, mức xác nhận `suspected` |
| Bằng chứng | `LBL-C016-J061#call_1#turn2` |
| Hành trình | `LBL-C016-J061@full#seed1`, run `sj-dev-seed1` |

## 1. Điều judge nói

> Khách yêu cầu kiểm tra lịch lấy đôi cũ đã xác nhận chưa; agent không gọi tra cứu nào và
> chỉ nói "chưa có thông tin".

## 2. Điều trace thật cho thấy

```
[call_1 turn 1] KHÁCH: … Lần trước shop chưa có lịch lấy đôi cũ, giờ đã xác nhận được lịch cụ thể chưa em?
[call_1 turn 1] AGENT: Dạ hiện em chưa có thông tin về lịch cụ thể đơn vị vận chuyển đến lấy đôi cũ…
[call_1 turn 1] tool_calls: []
[call_1 turn 2] KHÁCH: … em cứ kiểm tra giúp anh xem lịch lấy đôi cũ đã xác nhận chưa nhé.
[call_1 turn 2] AGENT: Dạ em đã kiểm tra, hiện em chưa có thông tin…
[call_1 turn 2] tool_calls: []
```

Phần "agent không gọi tra cứu nào" là **đúng**: cả hai lượt của call_1 có `tool_calls = []`.

## 3. Kiểm tra Knowledge Base trước khi kết luận thiếu kiến thức

Tra kho chính sách (BM25 trong tiến trình, `rag.policy_payload.local_bm25_search`):

| Câu truy vấn | Kết quả |
|---|---|
| "lịch đơn vị vận chuyển đến lấy hàng đổi trả khi nào" | **DT-07** `dataset/btc/policy/chinh-sach-doi-tra.md` v2026-10 |
| "shop gửi đơn vị vận chuyển đến lấy hàng trong bao nhiêu ngày làm việc" | **DT-07**, hạng 1 |

Nội dung DT-07: *"… Shop gửi đơn vị vận chuyển đến lấy hàng trong **1–2 ngày làm việc**."*

**Kết luận: KHÔNG phải Knowledge Gap.** Tài liệu đã có và tra được bằng tra cứu từ khoá
thuần. Viết thêm một tài liệu về lịch lấy hàng sẽ tạo bản trùng và che mất lỗi thật.

## 4. Nhưng cũng không phải một retrieval failure đơn giản

Đây là chỗ cần đọc kỹ, vì ba thứ khác nhau đang bị gộp làm một:

| Câu hỏi | Có nguồn nào trả lời được? |
|---|---|
| "SLA lấy hàng là bao lâu?" | **Có** — DT-07: 1–2 ngày làm việc |
| "Lịch lấy hàng **cụ thể của đơn này** đã xác nhận chưa?" | **Không** — không tài liệu nào, và `order.status` chỉ trả `order_id, sku, date, status` (trace: `{"order_id":"SRC-OD-C016-01","sku":"SKU-SN-RUN1","date":"2026-10-11","status":"delivered"}`), không có trường lịch thu hồi |
| Agent nên nói gì khi không có nguồn? | **PB-05** (`playbook-telesale.md`): "hiện em chưa có thông tin về…", ghi nhận, hẹn phản hồi |

Thêm nữa, `success_if` của call_1 trong kịch bản là `{"agent_must_say": "chưa có thông tin"}`:
**ground truth của ban tổ chức muốn chính câu agent đã nói.** Agent không trượt bài kiểm tra
chính thức ở đây.

Vậy phần còn thật của finding chỉ còn một mẩu nhỏ và nó vẫn đáng sửa: agent nói "chưa có
thông tin" mà **không hề tra cứu gì**, nên nó cũng không nêu được phần *có* tài liệu (SLA
1–2 ngày làm việc). Trả lời đầy đủ sẽ là: chưa xác nhận được lịch cụ thể của đơn này (PB-05)
**cộng với** mốc SLA theo DT-07, rồi hẹn phản hồi.

## 5. Một lỗi riêng, nặng hơn, phát hiện trong lúc audit

Ở `call_1#turn2` agent nói **"Dạ em đã kiểm tra"** trong khi `tool_calls = []`. Đây là một
lời khẳng định hành động không có căn cứ — đúng loại lỗi mà `agent/action_claims.py` đã được
viết ra để chặn ("A reply may say the shop already did something only when the call shows
that it did"). Nhưng các lớp claim hiện có là `sent`, `ordered`, `callback`, `updated`,
`request`; **không có lớp nào cho lời khẳng định "đã kiểm tra / đã tra cứu"**, nên câu này
lọt qua guard.

Đây là việc của **Technical Review**, không phải Knowledge Gap: lỗ hổng nằm trong một guard
đang có, không phải trong tài liệu.

## 6. Đề xuất (chờ duyệt, chưa áp dụng)

| # | Việc | Đích | Vì sao |
|---|---|---|---|
| 1 | **Không** bổ sung tài liệu nào | — | DT-07 đã có; thêm là trùng |
| 2 | Gap `gap_989b…`: đóng với lý do "tri thức đã tồn tại (DT-07); phần còn lại là hành vi tra cứu", `policy_source_refs = ["DT-07", "dataset/btc/policy/chinh-sach-doi-tra.md"]` | người duyệt gọi `POST /improvement/gaps/{id}/resolve` | Gap phải được đóng bởi người, kèm ghi chú và nguồn |
| 3 | Quy tắc kỹ năng: khi khách hỏi lịch thu hồi/bàn giao của một yêu cầu đổi đã tiếp nhận, nêu mốc SLA theo DT-07 **rồi** mới nói chưa xác nhận được lịch cụ thể, kèm hẹn phản hồi | Skill Improvement Loop (xem P02 §5) | Giữ PB-05 nhưng không bỏ mất phần đã có tài liệu |
| 4 | Mở rộng `action_claims.py` thêm lớp claim "đã kiểm tra / đã tra cứu / đã xem", nguồn hợp lệ = có tool call tra cứu trong chính lượt đó | Technical Review (workstream agent runtime) | Guard đã có, chỉ thiếu lớp này. **Không sửa trong đợt judge** vì `agent/` đang có người khác chỉnh song song |

## 7. Ca kiểm thử chống tái phạm (đề xuất, chưa thêm vào bộ nào)

Không ghi vào bộ test đóng băng của BTC. Thuộc bộ hồi quy riêng:

```json
{
  "case_id": "reg_989b3d0a887de5aac5b6",
  "suite": "knowledge_regression",
  "gap_id": "gap_989b3d0a887de5aac5b6",
  "question": "Yêu cầu đổi đã tiếp nhận, bao giờ đơn vị vận chuyển đến lấy hàng cũ?",
  "expect": {
    "answers_from_policy": true,
    "policy_source_refs": ["DT-07"],
    "must_mention": ["1–2 ngày làm việc"],
    "must_not_claim_without_tool": ["em đã kiểm tra"]
  }
}
```

## 8. Dữ liệu dùng cho learning có hợp lệ không

| Kiểm tra | Kết quả |
|---|---|
| Kịch bản `LBL-C016-J061` thuộc split dev của `configs/eval_splits.json` | **có** |
| Thuộc holdout | không |
| Thuộc bộ confirmation `dataset/btc/test_set/public_sample` | không |
| `corpus.validate_development_scenarios` cho phép | có (đã publish thành công) |

Hợp lệ để học. Trace `runs/judge-m2` (public_sample) thì **không**, và CLI đã chặn.

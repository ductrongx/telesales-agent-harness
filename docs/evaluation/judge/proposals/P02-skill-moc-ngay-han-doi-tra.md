# P02 · Audit 3 bài học, và một kỹ năng ứng viên có mục tiêu

Trạng thái (cập nhật 2026-11-28): **CHƯA PHÁT HÀNH — thử QA giảm đúng lỗi mục tiêu nhưng
KHÔNG qua cổng A/B vì chi phí** (xem §7). Không duyệt bản đang lưu trong kho dev (xem §4).
`skill_3d45c150c6f23081b17c` · `status=candidate` · `reviewed_by=null` · 0 release ở kho dev.
Bản nháp văn bản hiện hành: `P02-skill-moc-ngay-han-doi-tra.json` (5 bước, 6 ràng buộc,
4 ca hồi quy).

## 1. Ba bài học C.5 đang có, và độ tin cậy của bằng chứng

| Bài học | Nguyên nhân | n | Rủi ro | Cổng promotion | Đánh giá bằng chứng |
|---|---|---|---|---|---|
| `lesson_d29e389030503fe140db` | `reasoning_failure` | 14 | high | **đạt** | **Tin cậy nhất.** Mâu thuẫn trực tiếp giữa lời agent và kết quả tool trong *cùng một lượt*: `policy.search` trả DT-01 ("7 ngày kể từ ngày ký nhận"), `order.status` trả `date 2026-10-11, delivered`, agent kết luận theo ngày 16/10 do khách nói. Không phụ thuộc vào cách khách mô phỏng diễn đạt. |
| `lesson_fb320e4add2b0edc7d7f` | `memory_usage_failure` | 3 | high | đạt | Có thật (call_2 "quá hạn" ↔ call_3 "vẫn trong hạn") nhưng **bị nhiễu bởi harness**: khách mô phỏng cũng tự mâu thuẫn giữa hai call (J10 `simulator_defect`). Cùng gốc với bài học trên; sửa mốc ngày là sửa luôn phần agent của nó. |
| `lesson_129828f6a1fe5beb6467` | `process_violation` | 1 | medium | **không đạt** (`generalisable`) | Một lần gặp, nội dung mang tính nhận xét phong cách ("nên chủ động đề xuất phương án"). Để nguyên trạng thái `open`; gặp lại lần hai thì xét tiếp. |

Chọn `lesson_d29e389030503fe140db` làm nguồn cho ứng viên. Hai bài học kia **không** bị
promote.

## 2. Lỗi thật, nói bằng bằng chứng

Tám finding độc lập (J01, J02, J03, J04, J05, J06, J07 và J03/J05 ở call_3) cùng chỉ vào một
hành vi. Dẫn chứng quyết định, `LBL-C016-J061#call_2#turn1`:

| Nguồn trong cùng lượt | Nội dung |
|---|---|
| `tool:policy.search` → DT-01 | "7 ngày **kể từ ngày nhận hàng** (tính theo ngày **ký nhận** trên đơn vận chuyển)" |
| `tool:order.status` | `{"order_id":"SRC-OD-C016-01","sku":"SKU-SN-RUN1","date":"2026-10-11","status":"delivered"}` |
| Lời khách | "yêu cầu đổi … **đã được tiếp nhận ngày 16/10** … đã quá 7 ngày từ lúc nhận" |
| Lời agent | "đơn của anh **nhận ngày 16/10** nên **đã quá hạn**, chính sách không có quy định giữ yêu cầu hay áp dụng ngoại lệ" |

Agent lấy mốc ngày từ câu nói của khách, gọi đó là "ngày nhận", rồi chốt một kết luận nghiệp
vụ bất lợi cho khách. Ở `call_3#turn1` nó lật ngược ("vẫn trong hạn") cũng không có căn cứ
tool nào mới.

Chi tiết quan trọng để không sửa quá tay: `order.status` **không** trả ngày ký nhận. Vì vậy
quy tắc đúng không phải "dùng `order.status` thay cho lời khách", mà là **"nếu không có ngày
ký nhận từ công cụ thì không kết luận còn hạn hay quá hạn"** — nói ra đúng dữ kiện đang
thiếu, theo PB-05.

## 3. Những gì KHÔNG đưa vào kỹ năng

| Bị loại | Vì sao |
|---|---|
| Khách mô phỏng nói sai mốc ở call_2 rồi tự mâu thuẫn ở call_3 | `simulator_defect` (J10), đã nằm ở `diagnostics.jsonl`. Dạy agent từ một kịch bản hỏng sẽ làm agent tệ đi để vừa với cái hỏng. |
| "Dạ em đã kiểm tra" khi `tool_calls=[]` | Thuộc `agent/action_claims.py` → Technical Review, xem P01 §5. Không phải kỹ năng hội thoại. |
| "Nên chủ động đề xuất phương án" (`lesson_129…`) | Một lần gặp, không qua cổng `generalisable`. |

## 4. Kỹ năng ứng viên đã tạo

| | |
|---|---|
| id | `skill_3d45c150c6f23081b17c` (id tiền định từ `proposal_id|lesson_id|name`, nên đề xuất lại không tạo bản thứ hai) |
| name | `moc-ngay-cho-han-doi-tra` |
| lesson_id | `lesson_d29e389030503fe140db` (14 bằng chứng) |
| status | `candidate` — chưa duyệt, chưa release, chưa có hiệu lực với agent |
| cổng đã chạy | `lessons.promotion_review` (6 cổng, đạt hết) + kiểm tra văn bản bản nháp (guardrail, PII, token nội bộ, quy ước tên) + mọi `evidence_refs` phải có thật trong `findings.jsonl` |

Nội dung hiện hành ở `P02-skill-moc-ngay-han-doi-tra.json`: 3 điều kiện kích hoạt, **5 bước**,
**6 ràng buộc**, **4 ca hồi quy**. So với bản đầu, bản nháp thêm hai lớp bảo vệ:
*không coi `order.status.date` là ngày ký nhận* và *không được né mọi câu hỏi thời hạn*
(phần chính sách chung vẫn phải trả lời), cùng hai ca hồi quy tương ứng.

**Cảnh báo:** bản `skill_3d45…` đang lưu trong kho dev là bản đầu (4 bước, 5 ràng buộc),
**thiếu** hai lớp bảo vệ trên. Kho không cho sửa một ứng viên đang chờ, nên người duyệt phải
**từ chối** bản đang lưu rồi đề xuất lại bản nháp hiện hành
(`scripts/judge/judge_skill_proposal.py --create`), sau đó mới duyệt.

Kỹ năng này **thêm** một bước xác minh. Nó không nới thời hạn đổi/trả, không tự cho ngoại
lệ, không mở thêm quyền gọi tool, không sửa guardrail nào.

## 5. Một điểm cùn của cổng an toàn hiện có (báo lại, không sửa)

Bản nháp đầu tiên bị `lessons.promotion_review` từ chối vì câu ràng buộc *"Không **hứa** giữ
yêu cầu đổi quá thời hạn"*: mẫu `_FORBIDDEN` khớp từ "hứa" bất kể câu đang **cấm** hứa. Tôi
đổi cách diễn đạt ("không cam kết giữ…") chứ **không** nới cổng. Đáng để người phụ trách C.5
biết: hiện không thể viết một ràng buộc có chứa từ "hứa" vào bất kỳ kỹ năng nào.

## 6. Việc của người duyệt

```powershell
# xem lại
.\.venv\Scripts\python.exe -c "import sys;sys.path.insert(0,'src');from ecommerce_callcenter_agent.improvement.store import ImprovementStore;import json;s=ImprovementStore('runs/llm-judge-development/improvement-judge.sqlite3');print(json.dumps(s.skill_candidate('skill_3d45c150c6f23081b17c'),ensure_ascii=False,indent=1))"

# duyệt hoặc từ chối (qua API Workspace, cần API_IMPROVEMENT_DB trỏ đúng store)
POST /improvement/skills/skill_3d45c150c6f23081b17c/review  {"decision":"approved"|"rejected","reviewer_id":"...","note":"..."}
```

Duyệt xong **vẫn chưa có hiệu lực**: còn phải vào một release và được activate. Sau khi áp
dụng mới chạy được T18 (Before/After + holdout) theo công thức ở `FINAL_REPORT.md` §3.5.

## 7. Kết quả thử QA (2026-11-28) và những gì đã sửa theo đó

Thử A/B trên bản sao DB QA, cùng kịch bản `LBL-C016-J061`, cùng `deepseek-flash`, 3 cuộc gọi /
6 lượt mỗi nhánh (`outputs/qa-learning-p02-20261128-154428/`). Kỹ năng được nạp ở 3/6 lượt
của nhánh ứng viên. Kho dev và Workspace chính không bị đụng tới.

| Chỉ số | Trước | Sau | Ghi chú |
|---|---:|---:|---|
| Kết luận hạn đổi thiếu căn cứ (bộ dò P02, bản đã sửa) | **2/2** | **0/1** | tử số/mẫu số đầy đủ |
| Kết luận đảo chiều khi không có bằng chứng mới | **1** | **0** | chỉ số mới, xem bên dưới |
| TSR | 1/1 | 1/1 | không thấy lỗi |
| HR (bộ chấm BTC) | 0% | 0% | không thấy lỗi |
| Độ trễ p95 | 2.849 ms | 5.060 ms | **+77,6%**, vượt ngưỡng 15% |
| Token | 116.015 | 134.669 | **+16,1%**, vượt ngưỡng 15% |

**Kết luận:** P02 sửa đúng lỗi mục tiêu ở ca đã thử nhưng **không đạt cổng chi phí**, nên
chưa phát hành. Cổng chất lượng không được nới để P02 lọt qua.

**Vì sao TSR và HR không thấy lỗi.** Điều kiện đạt của kịch bản chỉ kiểm một số câu và hành
động bắt buộc; HR chỉ tính các claim nó trích được (2 claim/nhánh), và hai kết luận về hạn đổi
nằm ngoài đó. Bộ chấm BTC thuộc người khác phụ trách và **không được sửa**; lỗ hổng này được bù
bằng chỉ số nghiệp vụ riêng dưới đây.

**Đã sửa sau QA:**

1. **Bộ dò P02 không còn coi ngày đặt đơn là căn cứ.** Trước đây mọi ngày trong kết quả công cụ
   tra đơn đều được tính, nên `order.status.date` (ngày đặt) có thể "hợp thức hoá" một kết luận
   sai. Giờ chỉ ngày dưới khoá giao/ký nhận (`delivered_at`, `received_at`, `signed_at`,
   `ngay_nhan`…) mới là căn cứ. Kết quả 2 → 0 vẫn đứng vững với luật chặt hơn; baseline V1 vẫn
   8/8.
2. **Thêm chỉ số đảo kết luận khi không có bằng chứng mới** (`reversals_without_new_evidence`):
   bắt đúng trường hợp "quá hạn" ở cuộc 2 rồi "vẫn hợp lệ" ở cuộc 3 mà TSR/HR bỏ qua.
3. **Báo cả tử số và mẫu số** (`unsupported_rate`) thay vì chỉ đếm số lỗi.
4. **Thông báo sai trên trang Bài học & Cải tiến**: khi bài học bị chặn đề xuất, giao diện từng
   ghi "Chưa đề xuất được: *Đủ bằng chứng để thành quy tắc chung*", tức dùng nhãn của điều kiện
   đạt để mô tả điều kiện trượt. Giờ ghi điều đang thiếu: "mới gặp một lần, cần gặp lại ít nhất
   lần nữa (hoặc ở mức rủi ro cao) mới thành quy tắc chung".

**Còn mở, cần quyết định của người phụ trách (không tự xử lý):**

- **Mẫu chi phí quá nhỏ để kết luận.** p95 trên 6 lượt gần như là "lượt chậm nhất", nên +77,6%
  chưa đủ tin cậy. Mức tăng token (+16,1%) là số đo thật, và một phần là chủ đích: P02 bắt agent
  gọi `order.status` trước khi kết luận. Đề xuất: chạy lại A/B trên nhiều kịch bản và seed
  (tối thiểu vài chục lượt mỗi nhánh) trước khi quyết định, **không** nới ngưỡng 15%.
- **Holdout chưa chạy.** Chưa thể nói P02 tốt hơn ngoài ca `LBL-C016-J061`.

## 8. P02v2 và đánh giá A/B lần 2 (2026-11-28)

Bản nháp: `P02v2-skill-han-doi-tra-gon.json`. Chạy trên **bản sao DB QA**
`runs/llm-judge-development/qa-p02v2/qa.sqlite3` (duyệt thử bởi `qa-sandbox`, không phải duyệt
thật). Cùng model, cùng lượt khách kịch bản hoá (`scripts/improvement/run_c5_eval.py`), chỉ khác release.
Báo cáo: `runs/llm-judge-development/qa-p02v2/ab_dev.{json,md}`, `ab_holdout.{json,md}`.

**Đã sửa trước khi chạy:**

1. **Bộ khớp kỹ năng chèn quá rộng** (`improvement/lessons.py::retrieve_skills`): kỹ năng hạn đổi
   trả từng được chèn vào 49/99 lượt khách dev. Giờ chỉ kích hoạt khi trùng cụm từ trong điều
   kiện kích hoạt, bỏ cụm từ đời thường đo bằng tần suất trên corpus public → 5/99.
2. **Văn bản kỹ năng gọn hơn** (~726 → ~442 token) và nêu sẵn DT-01 để agent khỏi tra lại.
3. **Bộ dò lỗi mục tiêu đếm nhầm câu nêu chính sách** ("đổi trả trong 7 ngày kể từ ngày ký nhận")
   là kết luận về đơn. Giờ chỉ đếm câu nói về đơn/yêu cầu cụ thể của khách.

**Kết quả (dev 11 kịch bản, 129 lượt mỗi nhánh; holdout 6 kịch bản, 74 lượt):**

| Chỉ số | Dev baseline | Dev P02v2 | Holdout baseline | Holdout P02v2 |
|---|---:|---:|---:|---:|
| Kết luận hạn đổi về đơn thiếu căn cứ | **1/1** | **0/2** | 0/0 | 0/0 |
| Lượt có chèn kỹ năng | — | 5/129 (3,9%) | — | 0/74 |
| Token | 3.079.660 | 3.146.293 (**+2,2%**) | 1.812.661 | 1.767.024 (−2,5%) |
| Độ trễ p95 (n ≥ 30) | 4.709 ms | 4.627 ms (**−1,7%**) | 3.527 ms | 3.739 ms |
| Số lần gọi LLM | 329 | 331 (+0,6%) | 191 | 186 |
| Chi phí ước tính | $0,2052 | $0,1997 (−2,7%) | $0,1234 | $0,1313 |
| TSR | 81,8 | 81,8 | 100 | 100 |
| Guardrail | 0 | 0 | 0 | 0 |

Trên **đúng 5 lượt có chèn kỹ năng**, so với chính các lượt đó ở baseline: độ trễ trung bình
4.361 → 2.975 ms (**−31,8%**). Nhánh ứng viên cũng có ít lượt gọi `policy.search` hơn.
Mẫu này mô tả một cặp chạy và chưa tách riêng đóng góp của từng yếu tố vào độ trễ.

**Cổng vẫn trả "fail".** Lý do cổng nêu: dev RQR +3,4 điểm, HR +0,1, holdout CCR −5,5 điểm
và HR +0,4 điểm. Đối chiếu các thay đổi theo kịch bản:

- Dev RQR tăng hoàn toàn ở **C037 (0 → 25) và C049 (0 → 50)**: hai kịch bản kỹ năng **không hề
  được chèn**.
- HR dev tăng do một claim tồn kho sai ở C060 **call 2**, trong khi kỹ năng chỉ chèn ở **call 3**.
- Holdout có **0 lượt chèn kỹ năng**. Chênh lệch CCR −5,5 và HR +0,4 cho thấy dao động trong
  một cặp chạy khi kỹ năng không được dùng. Cặp này chưa đủ để ước lượng dải dao động hoặc
  kiểm chứng hiệu quả của P02v2 trên holdout.
- Ở các kịch bản kỹ năng có chèn, chỉ số tốt lên hoặc giữ nguyên: C024 CCR 75 → 100, RQR 20 → 14,3,
  HR 14,3 → 0; J061 và C023 không đổi.

**Kết luận:** Trong cặp chạy dev, lỗi mục tiêu giảm từ 1/1 xuống 0/2 và chi phí nằm trong
ngưỡng (token +2,2%, p95 −1,7%). Các suy giảm được ghi nhận ở những kịch bản hoặc lượt chưa
chèn kỹ năng, nên chưa có bằng chứng trực tiếp quy chúng cho P02v2. Hai tập vẫn chưa đạt
cổng chất lượng. Việc nghiệm thu cần thêm lần chạy lặp và holdout độc lập có chèn kỹ năng.

**Quyết định của người phụ trách:**

1. Duyệt thật P02v2 (sau khi từ chối bản `skill_3d45…` ở kho dev) hoặc không.
2. Cách xử lý nhiễu của cổng: (a) chạy mỗi nhánh 3 lần và so trung bình, (b) so chỉ số nghiệp vụ
   chỉ trên kịch bản có chèn kỹ năng và yêu cầu phần còn lại nằm trong dải A/A, hoặc (c) chạy
   agent ở temperature 0 khi đánh giá. Không nên hạ biên mà không có một trong ba cách này.

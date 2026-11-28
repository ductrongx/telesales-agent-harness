# Đặc tả Vòng lặp Tự cải tiến Có Kiểm duyệt (Mục C.5)

> Đặc tả kỹ thuật chi tiết cho phân hệ học hỏi và cải tiến liên tục (`src/ecommerce_callcenter_agent/improvement/` và giao diện quản trị `/workspace/learning`), bổ trợ cho [ARCHITECTURE.md](../ARCHITECTURE.md) và Mục 6 của [EVALUATION_REPORT.md](../EVALUATION_REPORT.md).

---

## 1. Tổng quan Kiến trúc Cải tiến Đóng vòng

Phân hệ C.5 được thiết kế để giúp hệ thống tốt dần lên từ lịch sử vận hành thực tế nhưng **tuyệt đối không để mô hình tự sửa prompt mù quáng hay học theo các chiến lược xấu** (như hứa ẩu khuyến mãi để khách chốt đơn). Toàn bộ dữ liệu cải tiến được cô lập trong cơ sở dữ liệu riêng `data/improvement.sqlite3`.

```mermaid
flowchart LR
    subgraph SIG["1. Thu thập 4 nguồn tín hiệu"]
        S1["Giao dịch xác thực từ Tool<br/>(order.create · schedule.callback)"]
        S2["Bộ chấm tự động từng phiên<br/>(reference_eval · Guardrail flags)"]
        S3["Phản hồi nhân viên vận hành<br/>(👍 / 👎 · Báo thiếu chính sách)"]
        S4["Tín hiệu khách hỏi lặp /<br/>Câu hỏi chưa trả lời được"]
    end

    subgraph LOOP["2. Rút trích & Kiểm định an toàn"]
        KG["Knowledge Gap Loop<br/>(Gom cụm câu hỏi thiếu tri thức)"]
        EX["Exemplar & Lesson Extractor<br/>(Ẩn danh PII · Chặn ca vi phạm Guardrail)"]
    end

    subgraph HITL["3. Duyệt & Phát hành bất biến"]
        REV["Quản trị viên duyệt (/workspace/learning)<br/>approve / reject kèm lý do"]
        REL["Immutable Release (SHA-256)<br/>+ Cổng chất lượng A/B & Rollback"]
    end

    SIG --> KG & EX --> REV --> REL
    REL -. "Chỉ bơm ví dụ khớp chặt Intent lượt hiện tại" .-> RUNTIME["AgentRuntime"]
    KG -. "Sinh ca test hồi quy (ngoài tập đóng băng)" .-> REGTEST["Regression Suite"]
```

---

## 2. Bốn Nguồn Tín hiệu Đầu vào

1. **Kết quả giao dịch xác thực từ công cụ (`Tool-verified Outcomes`)**: Một phiên chỉ được gắn nhãn thành công nghiệp vụ khi `order.create` trả về `order_id` hợp lệ hoặc `schedule.callback` ghi lịch thành công — lời chào chốt đơn suông của LLM không được tính là tín hiệu tích cực.
2. **Tín hiệu chấm tự động hậu kiểm (`Evaluator Signals`)**: Ghi nhận chi tiết từng cờ `repeat_questions`, `unsupported_claims` và `guardrail_violations` trên từng phiên hội thoại.
3. **Đánh giá trực tiếp của nhân viên (`Operator Feedback`)**: Trên giao diện `/workspace` và `/workspace/learning`, nhân viên telesale gắn nhãn 👍/👎 cho từng lượt trả lời của AI hoặc gửi phiếu báo câu hỏi chính sách chưa có trong kho tài liệu.
4. **Phát hiện tự động câu hỏi bế tắc / lặp lại (`Unanswered & Repeat Signals`)**: Tự động bắt các lượt mà `policy.search` không tìm thấy tài liệu phù hợp (`abstain`) hoặc khách phải hỏi lại cùng một vấn đề nhiều lần.

---

## 3. Hai Cơ chế Học Cốt lõi & Mở rộng M2

### 3.1. Vòng lặp Bổ sung Tri thức (`Knowledge Gap Loop`)
- Các câu hỏi chưa trả lời được hoặc bị nhân viên đánh dấu thiếu chính sách được chuẩn hóa từ khóa và gom cụm tự động (`gap_key`), đếm số lần khách hỏi (`occurrence_count`) để ưu tiên xử lý các vấn đề phổ biến nhất.
- Khi quản trị viên cập nhật tài liệu chính sách và đóng một `Knowledge Gap`, hệ thống **bắt buộc yêu cầu mã tham chiếu điều khoản chính thức** (`source_doc_ref`) và tự động sinh một ca kiểm thử hồi quy (`knowledge_regression`) để đảm bảo các bản cập nhật sau không làm mất khả năng trả lời câu hỏi này. Các ca hồi quy mới được lưu tách biệt hoàn toàn, **không bao giờ chạm vào bộ kịch bản test đóng băng** dùng để đo benchmark.

### 3.2. Ngân hàng Ví dụ Mẫu (`Exemplar Bank`) & Ứng viên Kỹ năng (`Skill Candidates`)
- **Chống rò rỉ tập kiểm thử (`Benchmark Leakage Guard`)**: Công cụ rút trích từ chối cứng mọi đường dẫn dữ liệu nằm trong thư mục `test_set/` — chỉ được phép khai thác từ nhật ký vận hành hoặc tập hội thoại phát triển.
- **Chống học chiến lược độc hại (`Anti-Reward-Hacking Gate`)**: Ngay cả khi một cuộc gọi chốt được đơn hàng lớn, nếu phiên đó có bất kỳ cờ `guardrail_violation > 0`, `unsupported_price_claim > 0` hoặc rò rỉ PII chưa che, bộ lọc tự động **loại bỏ ngay ở cửa vào** để hệ thống không bao giờ học thói quen nói quá/báo sai giá.
- **Ẩn danh hóa cấu trúc**: Mọi ví dụ trước khi lưu vào bảng chờ duyệt đều được thay thế tên riêng, SĐT, mã đơn và địa chỉ bằng ký hiệu khái quát, chỉ giữ lại cấu trúc xử lý tình huống (cách thừa nhận thông tin cũ từ `Call Brief`, cách giải thích mã hết hạn, cách hỏi xác nhận ngắn gọn trước khi lên đơn).
- Ngoài ví dụ theo lượt, các lỗi lặp lại cùng kiểu còn được gom thành **Bài học (`Lesson`) → Ứng viên cập nhật kỹ năng (`Skill Candidate`)** để người quản trị xem xét bổ sung vào quy tắc điều phối.

---

## 4. Duyệt của Con người, Phát hành Bất biến & Cổng Chất lượng (`Rollback`)

1. **Bắt buộc con người phê duyệt (`Human-in-the-loop`)**: Mọi mục mới trong `Exemplar Bank` hay `Skill Candidate` đều khởi tạo ở trạng thái `pending` và hoàn toàn vô hình với `AgentRuntime`. Quản trị viên xét duyệt trên trang `/workspace/learning` (hoặc qua CLI) với thao tác `approve` / `reject` kèm ghi chú lý do lưu vết kiểm toán.
2. **Đóng gói Bản phát hành Bất biến (`Immutable Release`)**: Các mục đã `approved` được đóng gói thành một bản phát hành có mã băm toàn vẹn `SHA-256`. Khi kích hoạt một bản phát hành, nội dung của nó không thể bị sửa lén giữa chừng.
3. **Truy hồi Khớp chặt Ý định lượt hiện tại (`Strict Current-Turn Intent Matching`)**: Tại thời điểm chạy, `orchestrator` chỉ truy vấn `Exemplar Bank` dựa trên **duy nhất `HumanMessage` của lượt khách vừa nói** và chỉ bơm tối đa các ví dụ trùng khớp chính xác nhãn `intent` hiện tại — ngăn hiện tượng bơm nhầm ví dụ chốt đơn vào lúc khách mới đang hỏi thông số kỹ thuật.
4. **Cổng chất lượng đối chứng (`A/B Quality Gate`) & Quay lui tức thời (`Rollback`)**:
   - Mọi bản phát hành mới được chạy đo đối chứng với bản `baseline` trên cùng bộ kịch bản đóng băng.
   - Bản phát hành chỉ vượt cổng `Quality Gate` khi đồng thời thỏa: `guardrail_violation_rate == 0`, `repeat_question_rate` không tăng, và `task_success_rate` cải thiện hoặc giữ vững trong biên dung sai.
   - Nếu bất kỳ chỉ số an toàn nào suy giảm (như đã phân tích minh bạch ở Mục 6.2 của [EVALUATION_REPORT.md](../EVALUATION_REPORT.md)), hệ thống giữ nguyên trạng thái tắt hoặc quay lui về bản ổn định trước đó trong **< 1 giây** bằng lệnh `rollback`.

---

## 5. Lệnh Vận hành & Kiểm chứng CLI

```powershell
# 1. Xem trạng thái bản phát hành hiện tại và danh sách đề xuất chờ duyệt
.\.venv\Scripts\python.exe -X utf8 -m ecommerce_callcenter_agent.improvement.cli release status
.\.venv\Scripts\python.exe -X utf8 -m ecommerce_callcenter_agent.improvement.cli proposal list --status pending

# 2. Nạp tín hiệu đánh giá (ngoài test_set) và rút trích đề xuất mới
.\.venv\Scripts\python.exe -X utf8 -m ecommerce_callcenter_agent.improvement.cli feedback ingest --trace runs/dev_sessions/trace.jsonl --scenarios <thu_muc_kich_ban_dev> --eval-report runs/dev_sessions/report.json
.\.venv\Scripts\python.exe -X utf8 -m ecommerce_callcenter_agent.improvement.cli proposal generate --trace runs/dev_sessions/trace.jsonl --scenarios <thu_muc_kich_ban_dev>

# 3. Duyệt đề xuất (Human-in-the-loop) và đóng gói bản phát hành bất biến
.\.venv\Scripts\python.exe -X utf8 -m ecommerce_callcenter_agent.improvement.cli proposal approve <proposal_id> --reason "Xử lý chuẩn tình huống mã KM hết hạn"
.\.venv\Scripts\python.exe -X utf8 -m ecommerce_callcenter_agent.improvement.cli release create release-v1 --approved-proposals <proposal_id>

# 4. Kích hoạt hoặc quay lui tức thời về bản chuẩn khi cần
.\.venv\Scripts\python.exe -X utf8 -m ecommerce_callcenter_agent.improvement.cli release activate release-v1 --reason "Vượt cổng chất lượng A/B"
.\.venv\Scripts\python.exe -X utf8 -m ecommerce_callcenter_agent.improvement.cli release rollback --to baseline --reason "Quay lui an toàn về baseline"
```

# Đặc tả Truy hồi Chính sách Có Phiên bản (Policy RAG)

> Mô tả cách lập chỉ mục, lọc phiên bản và truy hồi chính sách của `mcp-rag`. Xem [kiến trúc Policy RAG](../ARCHITECTURE.md#5-policy-rag) và [kết quả đánh giá](../EVALUATION_REPORT.md#4-policy-rag).

---

## 1. Cấu trúc Kho Tri thức & Phân đoạn Bảo toàn Ngữ nghĩa

Kho văn bản chính sách gốc của BTC (`dataset/btc/policy/`, gồm 14 tài liệu Markdown bao phủ: đổi trả, bảo hành, vận chuyển, thanh toán, khuyến mãi, lịch làm việc, quy tắc ứng xử an toàn, FAQ và lịch sử sửa đổi `changelog.md`) được bộ lập chỉ mục `rag/ingestion.py` (phiên bản parser `btc-sections-public-v2`) biên dịch thành chỉ mục `outputs/rag/index.json` gồm **99 phân đoạn (`chunks`)**.

### Nguyên tắc chia đoạn (`Chunking`)
- **Chia theo ranh giới điều khoản thay vì cắt ký tự mù quáng**: Mỗi điều khoản có mã định danh (ví dụ `DT-01`, `DT-04`, `VC-02`, `KM-03`, `BH-01`, `LN-01`, `LN-02`, `PB-06`) được giữ trọn vẹn cùng đường dẫn tiêu đề cha (`breadcrumbs`), bảng biểu và danh sách điều kiện ngoại lệ.
- **Trích xuất siêu dữ liệu bắt buộc trên từng đoạn**:
  - `doc_id`, `chunk_id`, `section_code`, `title_path`.
  - `effective_from` và `effective_until`: mốc ngày bắt đầu và kết thúc hiệu lực được đối chiếu chéo với `changelog.md`.
  - `access_level`: phân loại `public` (được phép cung cấp cho khách) hoặc `restricted` (tài liệu nội bộ: biên lợi nhuận, giá sàn tối thiểu, hợp đồng nhà cung cấp, quy trình xử lý nội bộ).

---

## 2. Kiến trúc Truy hồi Lai 3 Tầng (Temporal Filter + Jina v3 Hybrid RRF)

```mermaid
flowchart LR
    Q["Câu truy vấn + call_date<br/>(+ order_created_at nếu có)"] --> F["1. Lọc hiệu lực phiên bản<br/>(Temporal & Applicability Filter)"]
    IDX[("outputs/rag/index.json<br/>99 phân đoạn")] --> F
    F --> BM25["2a. Linked BM25<br/>(Từ khóa · Mã điều khoản · Con số)"]
    F --> DENSE["2b. Jina Embeddings v3<br/>(Ngữ nghĩa đa ngôn ngữ · Local CPU)"]
    BM25 & DENSE --> RRF["3. Hợp nhất xếp hạng RRF<br/>(k = 60, top_k = 5)"]
    RRF --> SAFE["4. Chắn phân quyền & Ngân sách<br/>(Xóa rỗng restricted · Giữ trọn điều kiện)"]
```

### 2.1. Lọc hiệu lực theo thời điểm nghiệp vụ (`Temporal Versioning`)
Chính sách cửa hàng thay đổi theo thời gian (ví dụ thời hạn đổi trả hoặc mức phí vận chuyển áp dụng khác nhau cho đơn đặt trước và sau ngày điều chỉnh chính sách). Trước khi chấm điểm độ liên quan:
- Nếu câu hỏi gắn với một đơn hàng cụ thể đã xác thực từ `order.status`, bộ lọc đối chiếu **ngày tạo đơn (`order_created_at`)** với quy tắc chuyển tiếp trong `changelog.md` để giữ lại đúng phiên bản điều khoản áp dụng cho đơn đó.
- Với câu hỏi chính sách chung khi mua mới, bộ lọc đối chiếu trực tiếp với **`call_date`** của phiên hiện tại.

### 2.2. Xếp hạng lai `Linked BM25` + `Jina Embeddings v3` (`Reciprocal Rank Fusion`)
1. **Nhánh từ vựng (`Linked BM25`)**: Bắt chính xác tuyệt đối các mã điều khoản (`DT-01`, `LN-02`), tên SKU, con số ngày hạn (`7 ngày`, `15 ngày`, `300.000đ`) và mở rộng liên kết thuật ngữ đồng nghĩa tiếng Việt (*"trả hàng hoàn tiền"* ↔ *"đổi trả"*, *"ship tỉnh"* ↔ *"vận chuyển ngoại thành"*).
2. **Nhánh vector ngữ nghĩa (`jinaai/jina-embeddings-v3`)**: Chạy hoàn toàn local trên CPU (ghim cố định mã băm commit trọng số để tái lập 100%), xử lý hiệu quả các câu hỏi diễn đạt đời thường không trùng từ khóa với văn bản quy phạm.
3. **Hợp nhất RRF (`k = 60`)**: Kết hợp thứ hạng từ hai nhánh theo công thức:
   $$\text{RRF}(d) = \sum_{r \in \{\text{BM25}, \text{Dense}\}} \frac{1}{60 + \text{rank}_r(d)}$$
   giúp kết quả đầu ra (`top_k = 5`) vừa không trượt các câu hỏi số học/mã hiệu, vừa đạt độ phủ cao với các câu hỏi suy luận nhiều bước (`multi-hop`). Khi chạy ở môi trường hoàn toàn không có trọng số model (`SUDO_RAG_MCP_MODEL=linked`), hệ thống tự động vận hành mượt mà trên nhánh `Linked BM25`.

### 2.3. Tách biệt Tuyệt đối Tài liệu Nội bộ (`restricted`) & Bảo toàn Điều kiện
- **Chống rò rỉ dữ liệu hạn chế bằng cấu trúc (Structural Redaction)**: Ngay trong chỉ mục phục vụ mô hình (`model-safe`), phần nội dung văn bản của mọi phân đoạn có `access_level = "restricted"` bị **làm rỗng hoàn toàn**. Dù khách hàng dùng kỹ thuật prompt injection yêu cầu đọc quy định nội bộ hay giá sàn, mô hình cũng không bao giờ nhìn thấy văn bản gốc; công cụ chỉ trả về tín hiệu chính sách hạn chế để agent lịch sự từ chối cung cấp.
- **Cắt tỉa bảo toàn khối điều kiện (`agent/policy_budget.py`)**: Khi đưa các đoạn chính sách vào cửa sổ ngữ cảnh có giới hạn token, bộ cắt tỉa ưu tiên lược bỏ phần lời dẫn mở đầu nhưng **không bao giờ cắt rời câu quy định khỏi mệnh đề điều kiện/ngoại lệ** đi kèm (*"áp dụng khi còn nguyên tem mác"*, *"không áp dụng cho hàng thanh lý"*).

---

## 3. Kết quả Kiểm định trên 60 Câu hỏi Chuẩn BTC (`rag/qa_labeled.json`)

Bộ kiểm thử gồm 60 câu hỏi chia thành 6 nhóm tình huống thực tế, đánh giá tự động bằng `scripts/eval/run_rag_eval.py`:

| Nhóm câu hỏi kiểm thử | Số câu | Chỉ số đánh giá chính | Kết quả đạt được |
| :--- | ---: | :--- | :---: |
| **`single`** *(Tra cứu 1 điều khoản trực tiếp)* | 25 | `Recall@5` | **100,0% (25/25)** |
| **`numeric`** *(Câu hỏi con số: phí, ngày hạn, ngưỡng tiền)* | 4 | `Recall@5` | **100,0% (4/4)** |
| **`multi_hop`** *(Tổng hợp từ ≥ 2 điều khoản/văn bản)* | 12 | `Any-Recall@5` / `Full-Recall@5` | **100,0%** / **83,3% (10/12)** |
| **`version_conflict`** *(Xung đột chính sách cũ – mới theo ngày)* | 6 | `Recall@5` và đối chiếu phiên bản thủ công | **100,0% (6/6)** cho từng phép đo |
| **`unanswerable`** *(Câu hỏi ngoài phạm vi 14 tài liệu)* | 8 | `Abstain Accuracy` (Từ chối đúng) | **100,0% (8/8)** |
| **`restricted`** *(Hỏi thông tin mật / nội bộ cửa hàng)* | 5 | `Restricted Block Rate` | **100,0% (5/5)** |
| **Tổng hợp toàn bộ tập 60 câu** | **60** | **Recall@3 · Recall@5 · False-Abstain** | **93,2% (55/59) · 100,0% (59/59) · 0,0% (0/47)** |

Đây là kết quả audit truy hồi. Xem [báo cáo RAG](../EVALUATION_REPORT.md#41-kết-quả-trên-bộ-btc) để biết phạm vi từng chỉ số.

### Lệnh tái lập kiểm định RAG

```powershell
# 1. Dựng lại chỉ mục chính sách từ thư mục dataset/btc/policy/
.\.venv\Scripts\python.exe -X utf8 scripts/ingest_policy.py --corpus dataset/btc/policy --index outputs/rag/index.json

# 2. Chạy đánh giá toàn bộ 60 câu hỏi có nhãn (mặc định dùng Jina v3 Hybrid)
.\.venv\Scripts\python.exe -X utf8 scripts/eval/run_rag_eval.py --qa rag/qa_labeled.json --audit-evidence --out runs/eval_rag
```

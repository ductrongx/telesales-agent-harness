# ADR — Lưu trữ bộ nhớ dài hạn: SQLite hay Mem0

> **Trạng thái: `DESIGNED / PROPOSED` — chờ mentor duyệt. Research & Design ONLY.**
> Khuyến nghị ở §4 đã được chốt; các điều kiện xem lại ở §5 vẫn còn hiệu lực.
> Không cài dependency, không tạo bảng, không viết code thử, **không benchmark**.
> Owner: Lan (@nttuyetlan) · 2026-11-01 · Đối chiếu tại HEAD `7ee9b53`
> Phần phụ của [DESIGN_MEMORY.md](DESIGN_MEMORY.md) · Schema: [DESIGN_MEMORY_SCHEMA.md](DESIGN_MEMORY_SCHEMA.md)

---

## 1. Hai thứ này không cùng một tầng

Câu hỏi "SQLite hay Mem0" đặt ra như hai sản phẩm thay thế nhau. Chúng ở hai tầng khác nhau:

| | SQLite | Mem0 |
|---|---|---|
| Là gì | **Database engine** nhúng, quan hệ, một file | **Lớp quản lý memory**: trích fact bằng LLM, hợp nhất, truy hồi |
| Tự lưu được không | Có — nó *là* chỗ lưu | **Không.** Cần một vector store bên dưới |
| Tự trích fact không | Không — code của ta làm | Có, bằng LLM |

Nên bốn phương án được so, không phải hai:

| | Phương án | Cấu thành |
|---|---|---|
| **A** | **SQLite + domain policy của dự án + `mcp-memory`** (baseline) | Schema logic + validation ở code, transaction cục bộ, FTS khi cần |
| **B** | Mem0 OSS SDK | Phiên bản pin + vector store + LLM + embedder + history store, cộng adapter schema/trace tự viết |
| **C** | Mem0 managed Platform | Dịch vụ ngoài: dữ liệu khách ra khỏi máy, cần DPA/region review |
| **D** | PostgreSQL / graph / hybrid | Chỉ mở khi có trigger ở §5; **không** triển khai ở M1 |

**Loại C ngay ở bước này.** `architecture.md §3` và `technology_decisions.md §1` đặt ranh giới "không gửi raw PII ra model ngoài" và không có quyết định nào cho phép gửi dữ liệu khách sang nhà cung cấp thứ ba. Đó là quyết định cần người có thẩm quyền, không phải lựa chọn kỹ thuật của task này.

Và nói rõ một lần: nếu một ngày SQLite không đủ, thứ thay nó là **PostgreSQL (D)**, không phải Mem0. Đó là trục khác — trục "ai quyết định ghi gì" so với trục "ghi vào đâu".

---

## 2. Phương án Mem0 được đánh giá, cụ thể

Đánh giá **Mem0 OSS self-hosted (B)**. Theo tài liệu chính thức:

| Thành phần | Yêu cầu |
|---|---|
| Runtime | Python 3.10+ hoặc Node 18+ |
| **Vector store** | **Bắt buộc.** Qdrant (mặc định Python, local `/tmp/qdrant`) hoặc Postgres + pgvector; stack Docker Compose dùng pgvector |
| **LLM provider** | **Bắt buộc** — cho bước trích fact và bước quyết định cập nhật |
| **Embedder** | **Bắt buộc** — mặc định OpenAI `text-embedding-3-small` trong stack Docker |
| History store | SQLite (Mem0 tự dùng) |
| Giấy phép | **Apache-2.0** |
| Vận hành | Trang Platform-vs-OSS ghi: ta "provision, configure, and pay for each"; scaling/availability là **trách nhiệm của ta** |

**Không có trong OSS** (chỉ Platform): Graph Memory (tích hợp graph ngoài đã **bị bỏ khỏi OSS**), Memory Decay, Temporal Reasoning, custom categories, webhooks, memory export, batch operations, feedback, summaries, `app_id` scoping.

**Cách `add()` hoạt động.** Trang *custom update memory prompt* cho biết bước cập nhật để **LLM chọn một trong bốn event** cho mỗi fact — `ADD / UPDATE / DELETE / NONE` — và UPDATE giữ nguyên memory ID. Trang *how it works* mô tả đường tự động theo hướng **cộng thêm** (lưu địa chỉ mới mà không ghi đè địa chỉ cũ) và nói sửa/xóa cần gọi update/delete tường minh. Hai trang nhấn khác nhau; điểm chung và là điểm quan trọng với dự án này: **quyết định cập nhật có một bước LLM ở giữa.**

---

## 3. Bảng 15 tiêu chí

Mỗi dòng là một yêu cầu đã có trong tài liệu dự án hoặc trong bộ chấm BTC, không phải tiêu chí chung chung. `E` = loại bằng chứng: **D** docs chính thức, **C** code đã đọc, **S** suy luận chưa đo.

| # | Yêu cầu (nguồn) | A: SQLite + policy | B: Mem0 OSS | E | Thắng |
|---|---|---|---|---|---|
| 1 | **Fact có kiểu, có khoá** — bất biến 1 active / `(customer, scope, key)` (`technology_decisions.md §3`) | Partial UNIQUE index enforce; vi phạm là lỗi DB | Memory là chuỗi NL + metadata; bất biến phải tự dựng lại, DB không enforce | D | **A** |
| 2 | **Truy hồi chính xác** theo `customer_ref` cho Call Brief (`architecture.md §2.4`) | `WHERE customer_ref AND status='active'` — xác định, lặp lại được | Truy hồi chính là semantic search; phụ thuộc embedding và top-k | D | **A** |
| 3 | **Truy hồi ngữ nghĩa** | Không có; FTS5 là tuỳ chọn | Có — thế mạnh thật | D | B, nhưng nhu cầu này ở **RAG chính sách** (đã chốt Chroma + multilingual-e5-small), không ở Profile/Episodic |
| 4 | **Supersede khi khách đổi ý**, một giá trị active, có transaction (`technology_decisions.md §3`) | Rule xác định trong code ta sở hữu; unit-test được | **Ở luồng `add()` mặc định**, bước quyết định cập nhật có một LLM chọn `ADD/UPDATE/DELETE/NONE` → không xác định, khó test lặp. Một số phiên bản/cấu hình có đường bỏ qua suy luận (ví dụ cờ `infer`) và thao tác tường minh, nhưng khi đó ta **vẫn phải tự viết** toàn bộ policy supersede/TTL/conflict — tức mất đúng phần giá trị mà framework hứa | D | **A** — lý do quyết định |
| 5 | **Provenance** `session/turn/tool` + evidence (`architecture.md §2.2`) | Cột NOT NULL; thiếu là ghi không được | Nhét metadata được, **không gì enforce** | D | **A** |
| 6 | **TTL theo nhóm** 12/6/3 tháng, 30 ngày (`business_process_spec.md §6.2`) | `valid_until` tính từ `call_date`, lọc lúc đọc | **Memory Decay là Platform-only**; OSS phải tự làm bằng metadata | D | **A** |
| 7 | **Xóa trong 72h, chứng minh được** (`architecture.md §3`) | Một transaction trên một file; kiểm bằng một truy vấn | Phải xóa trên vector store **và** history DB; `export` để đối chiếu là Platform-only | D | **A** |
| 8 | **Transaction / idempotency** (`technology_decisions.md §3`) | Transaction thật; UNIQUE trên `write_key` | `add()` nhiều bước có LLM ở giữa; không tài liệu nào bảo đảm nguyên tử giữa vector store và history | D | **A** |
| 9 | **Cô lập khách + kiểm quyền** | FK + `WHERE customer_ref`. **M1 đã chốt CD-01B: một lớp authorization ở harness** — `mcp-memory` thực thi contract nhưng không tự xác thực caller. Threat model và residual risk: [DESIGN_MEMORY §7.1](DESIGN_MEMORY.md) | `user_id` scoping có; `app_id` **Platform-only**; cũng không thay được trust boundary của ta | C+D | **A** (và việc chọn B **không** phải điểm trừ của A — Mem0 cũng không giải được) |
| 10 | **PII**: không gửi raw PII ra LLM ngoài (`architecture.md §3`) | **0 LLM call** trên đường ghi; tái dùng perception đã mask | `add()` **theo thiết kế** gửi nội dung hội thoại cho LLM + embedder → thêm một bề mặt PII và một nhà cung cấp | D | **A** |
| 11 | **Chạy local** | `sqlite3` trong stdlib, 0 tiến trình thêm. Lưu ý: `aiosqlite`/`langgraph-checkpoint-sqlite` **chưa** có trong `pyproject.toml`/`uv.lock` | Thêm Qdrant/pgvector + embedder + LLM; muốn local hẳn thì thêm cả Ollama | C+D | **A** |
| 12 | **Vận hành** | Backup = copy file (kèm `-wal`); một tiến trình | "Scaling and availability: your responsibility" + nhiều thành phần | D | **A** |
| 13 | **Độ trễ**: Call Brief ≤5s, total p95 ≤8s (DIEU-CHINH-DE §1) | Đọc: truy vấn index local. Ghi: 1 transaction, **0 LLM call** đường nóng | Mỗi `add()` ≈ 2 LLM call + 1 embedding; đặt ở đường nóng là ăn trực tiếp vào ngân sách | S | **A** (ước lượng theo số call tài liệu mô tả, **chưa đo**) |
| 14 | **Chi phí** | **Không phải "0".** Hạ tầng ~0 (`sqlite3` stdlib, không service thêm), nhưng có **chi phí viết và bảo trì policy** của ta: extract rule, L3/L4, TTL, CAS, migration khi KeyRegistry đổi. Chưa ước lượng bằng người-giờ | OSS miễn phí (Apache-2.0); chi phí là token LLM + embedding **mỗi lần ghi**, cộng vận hành vector store, cộng vẫn phải viết trace/schema adapter | D+S | **A**, nhưng so sánh là *chi phí hạ tầng + token* đối lại *chi phí nhân lực*, không phải "0 vs có phí" |
| 15 | **Kiểm thử / audit được output BTC** | Viết được case xác định cho `memory_writes`, `facts_used`, 4 nhánh `memory_expectation` | Phải freeze version + model + provider mới lặp lại được | S | **A** |

### Hai tiêu chí quyết định

**#4 — Quyền quyết định.** `technology_decisions.md §1` là tiền đề của cả hệ thống:

> "LLM hiểu lời khách và đề xuất hành động; **code quyết định** quyền thực thi, giá, trạng thái và **ghi nhớ**. Prompt không phải hàng rào an toàn duy nhất."

Mem0 đặt một LLM vào đúng chỗ "quyết định ghi nhớ". Dùng Mem0 là bỏ tiền đề đó ở tầng memory — đúng tầng mà yêu cầu đổi ý / TTL / provenance của đề bài đòi sự xác định. Không phải vì Mem0 làm kém, mà vì **bài toán này cần quyết định xác định, kiểm toán được**, không cần suy luận.

**#10 — Bề mặt PII.** `perception/extract.py` đã trích entity với PII token hoá và `source_text` ràng buộc nguyên văn. Đưa nội dung hội thoại qua extractor của Mem0 một lần nữa là làm lại việc đã làm, cộng một đường dữ liệu ra ngoài. Không có lợi ích bù lại.

---

## 4. Khuyến nghị

**Chọn A: SQLite làm system of record cho Profile, Episodic, Journey và Quote History. Không dùng Mem0 ở M1.**

**Nhưng lấy một ý tưởng của Mem0:** hình dạng pipeline `candidate → quyết định ADD/UPDATE/DELETE/NOOP đối chiếu trạng thái hiện tại`. Đó là abstraction tốt và [DESIGN_MEMORY.md §8](DESIGN_MEMORY.md) dùng lại nó — khác ở chỗ **code quyết định, không phải LLM**, và quyết định nằm trong cùng transaction với ghi.

### Trade-off chấp nhận

| Mất gì | Vì sao chấp nhận được |
|---|---|
| Không có semantic recall trên episodic | Call Brief truy hồi theo `customer_ref` + N phiên gần nhất — truy vấn theo khoá. Nhu cầu semantic nằm ở RAG chính sách, đã có Chroma |
| Phải tự viết extract + decide + TTL + CAS + migration | Đổi lấy tính xác định và 0 LLM call trên đường nóng. Mọi ghi đi qua một đường duy nhất nên là một điểm kiểm duy nhất. **Đây là chi phí nhân lực thật, chưa ước lượng** — không gọi phương án A là "miễn phí" |
| SQLite **một writer tại một thời điểm**; WAL **không chạy trên network filesystem** | M1 là demo một máy, một phiên hoạt động (`technology_decisions.md §1`). Nằm trong phạm vi |
| Mất type-check ở tầng DB (nếu chọn EAV) | Bù bằng `KeyRegistry` + validate ở L3; xem [SCHEMA §1](DESIGN_MEMORY_SCHEMA.md#1-keyregistry) |

### Lưu ý vận hành nếu triển khai (ngoài task này)

- Bật `journal_mode=WAL`: reader không chặn writer, nhưng **vẫn chỉ một writer**.
- `BEGIN IMMEDIATE` + `busy_timeout` cho mọi transaction ghi, tránh lỗi "database is locked" khi transaction deferred phải nâng cấp lock giữa đường.
- **Không** gọi LLM hay network bên trong một transaction đang mở — writer đang giữ lock.
- WAL là trạng thái bền của DB: copy/di chuyển file phải mang theo `-wal`; tách ra có thể mất giao dịch đã commit hoặc hỏng DB.
- Một reader chạy dài có thể chặn checkpoint và làm file WAL phình không giới hạn.
- Nếu chuyển checkpoint LangGraph sang SQLite: `langgraph-checkpoint-sqlite` có `AsyncSqliteSaver` (qua `aiosqlite`); **phải** đặt `LANGGRAPH_STRICT_MSGPACK=true` hoặc khai `allowed_msgpack_modules` — package cảnh báo deserialization checkpoint có thể thực thi code nếu DB bị can thiệp.

---

## 5. Điều kiện xem lại quyết định

Đặt trước để sau này không tranh luận bằng cảm tính.

| Điều kiện | Ngưỡng cụ thể | Khi đó chuyển sang |
|---|---|---|
| Truy hồi theo khoá không đủ cho Call Brief | Trên golden set, **>15%** phiên mà thông tin cần có trong episodic nhưng không nằm trong N phiên gần nhất | Thêm **tầng semantic phụ** trên `episode.summary_text` (Chroma đã có), **không** thay system of record |
| Ghi đồng thời thật | Nhiều worker / nhiều host, hoặc lỗi "database is locked" tái diễn **sau khi** đã dùng `BEGIN IMMEDIATE` | **PostgreSQL (D)** — không phải Mem0 |
| Cần reasoning quan hệ/thời gian phức tạp | Có yêu cầu nghiệp vụ được duyệt và SQLite schema không diễn đạt được với chi phí chấp nhận | Graph store, có ablation; Graph Memory của Mem0 là **Platform-only** nên kéo theo cả quyết định đưa dữ liệu ra ngoài |
| Một primitive cụ thể của Mem0 chứng minh có lợi | Qua ablation B0–B3 mà không vi phạm policy/PII/latency/budget | Cân nhắc **từng thành phần**, không cutover mặc định |
| **Cần ủy quyền độc lập phía server** | Chạy nhiều tiến trình/nhiều host, hoặc có yêu cầu nghiệp vụ về independent authorization | **CD-01A**: kênh credential tới `mcp-memory` + server verify + chống replay. Cùng trigger với dòng PostgreSQL ở trên |
| **CRM read-through quá chậm** | Call Brief vượt ngân sách ≤5s do latency tool CRM | Mở lại lựa chọn **import/seed** ở Pipeline D (Q4); mọi write vẫn qua L3/L4/L5 và chịu `DeletionMarker` |

---

## 6. Bằng chứng, giả định và thứ không dùng làm bằng chứng

- **Có bằng chứng tài liệu (D):** thành phần bắt buộc của Mem0 OSS; danh sách Platform-only; semantics `ADD/UPDATE/DELETE/NONE`; Apache-2.0; SQLite một writer và các caveat WAL; `AsyncSqliteSaver` cùng cảnh báo msgpack.
- **Có bằng chứng code (C):** `mcp_client.py:335` dùng `trusted_context` chỉ ở client; `_invoke` (`:370–377`) chỉ truyền `(mcp_name, args)`; `commerce_server.py` không có kiểm quyền; `pyproject.toml`/`uv.lock` không khai `aiosqlite`.
- **Suy luận có lý, chưa đo (S):** so sánh độ trễ và chi phí ghi (dòng #13, #14) — dựa trên số LLM/embedding call mà tài liệu mô tả, **không** phải benchmark. Task này không yêu cầu đo và không đo.
- **Không dùng làm bằng chứng:** các số accuracy/latency Mem0 công bố cho riêng họ trên benchmark hội thoại. Đó là **vendor claim** và là tác vụ khác (hồi tưởng hội thoại tự do), không phải tra fact theo khoá như bài này. Cũng không dùng GitHub stars.
- **Nguồn xung đột, đã nêu:** hạn mức giá Platform giữa tài liệu chính thức và các trang liệt kê bên thứ ba; nhánh "add là cộng thêm" so với "add có UPDATE/DELETE" giữa hai trang docs của Mem0.

---

## Nguồn

Mem0 (tài liệu chính thức):

- [Open Source overview](https://docs.mem0.ai/open-source/overview.md)
- [Configuration](https://docs.mem0.ai/open-source/configuration.md)
- [Platform vs OSS](https://docs.mem0.ai/platform/platform-vs-oss.md)
- [How it works](https://docs.mem0.ai/core-concepts/how-it-works)
- [Custom update memory prompt](https://docs.mem0.ai/open-source/features/custom-update-memory-prompt)
- [Platform pricing](https://docs.mem0.ai/platform/pricing.md)
- [LICENSE — Apache-2.0](https://raw.githubusercontent.com/mem0ai/mem0/main/LICENSE)

SQLite / LangGraph:

- [SQLite — Write-Ahead Logging](https://sqlite.org/wal.html)
- [langgraph-checkpoint-sqlite (PyPI)](https://pypi.org/project/langgraph-checkpoint-sqlite)
- [AsyncSqliteSaver — LangChain reference](https://reference.langchain.com/python/langgraph.checkpoint.sqlite/aio/AsyncSqliteSaver)

Tham chiếu cơ chế (chỉ để học, không tích hợp ở M1): [LangGraph SqliteStore](https://github.com/langchain-ai/langgraph/blob/main/libs/checkpoint-sqlite/langgraph/store/sqlite/base.py) — namespace, `supports_ttl=True`, vector index tuỳ chọn · [Graphiti](https://github.com/getzep/graphiti) — temporal validity, supersession · [Hindsight](https://github.com/vectorize-io/hindsight) — retain/recall/reflect. *Lưu ý bằng chứng:* Hindsight #3114 đã được fix (PR #3143, 19/08/2026); #3803 đã bị reporter đính chính và closed as not planned — không dùng hai issue này như chứng minh lỗi chưa sửa.

Trong repo: [architecture.md](architecture.md) §2–3 · [technology_decisions.md](technology_decisions.md) §1–5 · [business_process_spec.md](business_process_spec.md) §6.2 · [dataset/btc/DIEU-CHINH-DE.md](../dataset/btc/DIEU-CHINH-DE.md) §1, §6

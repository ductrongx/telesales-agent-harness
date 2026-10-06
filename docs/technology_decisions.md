# Quyết định công nghệ

## 1. Mục tiêu và phạm vi

Tài liệu xác định stack mục tiêu cho Harness Agent tư vấn bán hàng thương mại điện tử, theo đề SUDO CODE 2026 và các điều chỉnh của BTC. Ưu tiên hoàn thiện M1: chat tiếng Việt, xử lý file ghi âm offline, bộ nhớ xuyên phiên/đa kênh, tool nghiệp vụ, đánh giá có baseline và vòng cải tiến có kiểm soát.

Đây là quyết định thiết kế, không phải danh sách thành phần đã triển khai. Hiện `pyproject.toml` khai báo `openai`, `pydantic`, `python-dotenv` và `tqdm`; các công nghệ khác dưới đây chưa được tài liệu này thêm vào dependencies. Model và cấu hình khởi đầu phải được đo trên dữ liệu dự án, không được coi là đã đạt chỉ tiêu chất lượng hay độ trễ.

## 2. Stack được chọn

| Thành phần | Công nghệ | Quyết định và lý do |
| --- | --- | --- |
| Ngôn ngữ | Python 3.12 | Dùng chung cho agent, ASR, MCP, backend và evaluation; theo phiên bản mục tiêu trong README. |
| Quản lý môi trường | uv | Dùng `pyproject.toml` và `uv.lock` để quản lý dependencies và lệnh chạy tái lập. |
| Schema và validation | Pydantic | Kiểm tra input, kết quả trích xuất, memory candidate, brief và dữ liệu tool; tái sử dụng công nghệ đang có. |
| LLM | LiteLLM | Lớp gọi model đa provider cho agent runtime. Chọn model hỗ trợ tool calling, structured output và streaming; cấu hình provider/model ngoài business logic. Model cụ thể được chốt sau khi so sánh trên cùng bộ kịch bản. |
| Điều phối agent | LangGraph | Một graph điều phối chính, state có cấu trúc, routing có điều kiện và checkpoint. Các node không mặc nhiên là các agent độc lập. |
| Checkpoint và bộ nhớ có cấu trúc | SQLite | Persist state theo phiên; lưu profile, episode và nguồn gốc fact bằng schema riêng. Checkpoint và long-term memory có trách nhiệm riêng, dù có thể dùng cùng công nghệ lưu trữ. |
| Giao thức tool | MCP với FastMCP | Chọn hướng MCP thay vì A2A; triển khai ít nhất hai server, trong đó có `mcp-memory`. |
| Truy hồi ngữ nghĩa | Chroma | Index chính sách và nội dung episode khi cần tìm kiếm ngữ nghĩa. Không dùng làm nguồn sự thật cho danh tính, profile, giá hoặc tồn kho. |
| Embedding | multilingual-e5-small | Cấu hình khởi đầu cho retrieval đa ngôn ngữ. Đo Recall@3/@5 trước khi cân nhắc model lớn hơn. |
| ASR local | faster-whisper, Whisper small | Cấu hình khởi đầu cho file ghi âm offline, đáp ứng ràng buộc ASR local. Đo WER, CER và exact match số tiền/SĐT trên audio BTC và audio của team. |
| TTS sinh dữ liệu | edge-tts | Sinh audio từ transcript để hoàn thiện dataset. Không đồng nghĩa triển khai voicebot realtime. |
| Backend | FastAPI | Nhận message và metadata, quản lý phiên và gọi harness dùng chung. |
| Giao diện | Streamlit | Hiển thị chat, Call Brief và timeline bộ nhớ; tập trung vào bề mặt M1. |
| Evaluation | Harness của team + script tham chiếu BTC | `run_eval.py` chạy cùng harness với ứng dụng, xuất trace chuẩn; dùng bộ chấm BTC để tính chỉ số. |
| Cải tiến | Knowledge Gap Loop có người duyệt | Ghi câu hỏi chưa trả lời được, đề xuất bổ sung tri thức, duyệt thay đổi cần kiểm soát và đo lại trên bộ test cố định. Không fine-tune model. |

### Lớp gọi LLM

- LangGraph điều phối state và agent loop; các node gọi model qua thư viện LiteLLM trực tiếp. Chưa dựng LiteLLM Proxy server.
- Đổi provider/model bằng cấu hình đối với các model đã được kiểm tra tương thích với contract của agent; không viết adapter riêng cho từng provider khi chưa có nhu cầu đặc thù.
- Giao diện chung không bảo đảm mọi model có cùng năng lực. Kiểm tra tool calling, structured output và streaming cho model được chọn; dùng Pydantic để validate dữ liệu có cấu trúc nhận về.
- Cố định model/version và tham số cho mỗi lần đánh giá; không tự động fallback sang model/provider khác giữa phép đo full và baseline.
- OpenAI SDK hiện có tiếp tục phục vụ pipeline sinh dataset; quyết định này không chuyển đổi pipeline đó. LiteLLM là stack mục tiêu cho agent runtime, chưa được thêm vào dependencies bởi tài liệu này.

## 3. Luồng xử lý và vai trò công nghệ

Một request API có thể chứa cả `message`, `session_id` và metadata kênh như SĐT, Zalo ID hoặc Facebook ID. Không yêu cầu gửi định danh bằng một request riêng trước khi gửi message.

```text
API: message + metadata
          |
Load / Init graph state
          |
Perceive input mới
          |
Identity gate
  - Đã resolved, không có tín hiệu đổi người: dùng customer_id trong state
  - Chưa resolved hoặc có tín hiệu đổi người: resolve identity
          |
Memory bootstrap gate
  - Resolved và chưa nạp context cần thiết: gọi memory tools
  - Ambiguous/unresolved: bỏ qua memory riêng của khách
          |
Plan -> Guardrail -> Act -> Observe -> Plan
          |
Kiểm tra response -> Output
          |
Extract memory candidates -> Memory policy -> Persist
```

Khi identity chỉ phụ thuộc metadata, nhánh identity/retrieval có thể chạy song song với perceive. Nếu cần dữ kiện từ lời khách thì resolve sau khi có kết quả perceive.

### Perceive

- Chạy cho mỗi input mới: ASR nếu là audio, chuẩn hóa text/số và trích xuất intent/entity khi cần.
- Kết quả là dữ liệu có cấu trúc, không phải quyết định nghiệp vụ cuối cùng hay response gửi khách.
- ASR dùng model local; việc trích xuất có thể dùng LLM theo schema kết hợp quy tắc bằng code.

### Identity và retrieval

- Identity dùng metadata, dữ kiện khách cung cấp và đối chiếu CRM; không để LLM tự đoán customer_id.
- Nếu ambiguous, cập nhật state rồi đi tới Plan để hỏi làm rõ. Không nạp memory riêng của các candidate vào context tư vấn.
- Khi khách trả lời ở lượt sau, perceive trích thông tin mới, identity đối chiếu lại; chỉ retrieval theo khách khi đã resolve.
- Với cùng phiên đã resolved, không lookup danh tính hay nạp toàn bộ profile/episode lại mỗi lượt.
- Phiên mới cần nạp context mới. Nếu đổi người trong phiên, loại context riêng của người cũ trước khi tiếp tục.

Retrieval đầu phiên là gọi tool chủ động bằng code để lấy ngữ cảnh chắc chắn cần, tránh một vòng LLM lựa chọn tool. Retrieval trong agent loop là cùng capability được Plan gọi khi cần thêm memory hoặc chính sách. Hai đường dùng chung tool/service và kiểm soát truy cập; nếu tool được đóng gói MCP thì harness có thể gọi qua MCP client ở cả hai đường.

### State và persistence

- Graph state là working memory, chứa hội thoại hiện tại, entity, task, tool results và bản profile/episode đã retrieval.
- Checkpointer persist graph state; long-term store lưu profile/episode phục vụ các phiên sau.
- State cập nhật qua các node. Sau mỗi response, extractor đề xuất fact; memory policy quyết định ghi, supersede hoặc bỏ qua.
- Fact được chấp nhận cần cập nhật cả long-term memory và bản tương ứng trong state, không phải retrieval lại để biết điều vừa ghi.
- Episode biểu diễn một phiên: cập nhật episode đang mở khi cần và chốt cuối phiên, không tạo một episode cuộc gọi mới cho mỗi response.
- Handoff brief lấy từ state mới nhất, không đợi extraction cuối response.
- Lượt chỉ được coi là xử lý hoàn tất sau khi persistence cần thiết thành công; tránh lượt/phiên tiếp theo đọc memory cũ khi nhánh ghi còn đang chạy.

## 4. Thiết kế lưu trữ và nguồn sự thật

### SQLite

Profile được đọc chính xác theo customer_id, không tìm khách bằng vector similarity. Fact cần có scope, giá trị, nguồn session/turn, thời gian và trạng thái hiệu lực để xử lý khách đổi ý mà không giữ hai giá trị active mâu thuẫn.

Giá từng báo là lịch sử quote; không phải giá hiện hành. Tồn kho và khuyến mãi phải lấy từ tool nghiệp vụ ở thời điểm cần kiểm tra.

### Chroma và chính sách

Chroma chỉ là index có thể dựng lại từ dữ liệu nguồn. Chunk chính sách cần metadata `chunk_id`, thời gian hiệu lực, quyền truy cập và nguồn tài liệu. Truy hồi xét ngày áp dụng của nghiệp vụ: bản chính sách cũ có thể vẫn đúng với đơn cũ. Không đưa tài liệu nội bộ vào context trả lời khách.

### Thời gian và PII

- `call_date` của phiên được đưa vào state và truyền thành `on` cho tool; dùng cùng mốc thời gian cho TTL, khuyến mãi, chính sách và thời gian tương đối. Không thay bằng ngày máy tính khi chạy scenario.
- Định danh thật được xử lý trong lớp nội bộ; bảo vệ PII trước khi gửi model ngoài và lưu log/trace. Không để checkpoint trở thành đường lưu PII không được kiểm soát.
- Adapter lọc trường nội bộ khỏi kết quả đưa vào model/response, đặc biệt `_internal_price_floor_vnd` trong tool tham chiếu.

## 5. MCP thay vì multi-agent

### mcp-memory

Đọc/ghi profile và episode, truy hồi episode liên quan, supersede/invalidate fact và hỗ trợ xóa dữ liệu khách. Schema do team thiết kế phải thể hiện được nguồn gốc thay đổi trong trace.

### mcp-commerce

Bọc CRM, catalog, inventory, pricing, order, callback, handoff và có thể phục vụ truy hồi chính sách. Giữ tên tool và tham số theo schema BTC; tái sử dụng logic tham chiếu hoặc đảm bảo kết quả tương đương trên cùng đầu vào.

Tool cần xét không chỉ ba ví dụ trong PDF: bao gồm `order.update` cho đổi size, `schedule.callback`, `handoff.transfer`; chọn `pricing.get_quote` từ đầu để có một đường tính giá rõ ràng.

Một orchestrator cùng các node có trách nhiệm rõ là đủ. Chưa chọn CrewAI, AutoGen hay A2A vì chưa có yêu cầu cần nhiều agent tự chủ phối hợp để đạt M1.

## 6. Human-in-the-loop và việc chờ khách

Không dùng LangGraph `interrupt()` trong luồng tư vấn hiện tại vì đề không bắt buộc cơ chế này.

- **Đợi khách trả lời:** gửi response, persist state và kết thúc lượt. Message/audio tiếp theo tiếp tục xử lý với state đã lưu; không giữ request HTTP mở để chờ khách, không bắt khách điền form.
- **Chuyển cho người thật:** gọi `handoff.transfer` với brief từ state và chuyển trách nhiệm xử lý; không đồng nghĩa interrupt/resume graph.
- **Human-in-the-loop của vòng cải tiến:** xác định thay đổi nào cần người duyệt trước khi áp dụng, theo C.5 và định nghĩa ở Phụ lục C của đề. Workflow duyệt cập nhật KB/prompt/kịch bản tách khỏi cuộc tư vấn đang diễn ra.

Barge-in của voice M2 là xử lý khách nói chen khi bot phát audio, khác với interrupt chờ người duyệt.

## 7. Evaluation và chọn model

Ứng dụng và `run_eval.py` gọi cùng harness. Hai cấu hình dùng cùng model, tham số, tool, dữ liệu và thời gian scenario:

- `full`: nạp memory xuyên phiên.
- `baseline_no_memory`: không nạp memory phiên trước, nhưng vẫn giữ working memory trong cuộc gọi hiện tại.

Xuất trace theo `dataset/btc/schemas/trace_log.schema.json`, bao gồm câu hỏi, claim, tool call, fact được sử dụng, memory write và latency. Extractor phải phản ánh lời thoại thực tế; không dùng đáp án scenario làm đầu vào agent.

Đo RQR, CCR, TSR, hallucination theo claim, WER/CER và exact match tiền/SĐT. Đo thêm Call Brief latency, TTFT/total p95 và chi phí để kiểm tra thiết kế. Với RAG, đo Recall@3/@5 cùng các ca chính sách cũ, restricted và unanswerable.

Chưa chốt một model API là tốt nhất khi chưa có phép so sánh. Chọn model bằng chất lượng tool calling, TSR, hallucination, latency và chi phí trên cùng bộ kịch bản; ghi lại model/version và cấu hình của mỗi lần chạy.

## 8. Các lựa chọn chưa dùng

| Lựa chọn | Lý do chưa chọn / điều kiện xem xét lại |
| --- | --- |
| Python thuần cho orchestration | Đề cho phép, nhưng chọn LangGraph để dùng graph state/checkpoint có sẵn. Không xây thêm framework điều phối song song. |
| Pydantic AI | Là phương án orchestration thay thế; không cần chồng thêm lên LangGraph. Pydantic vẫn dùng cho schema. |
| Mem0 / Zep | Chưa dùng làm lõi memory để team tự kiểm soát quy tắc ghi, supersede, TTL và provenance. |
| Qdrant | Chưa cần một vector service riêng cho demo M1. |
| PostgreSQL + pgvector | Xem xét khi cần deployment dùng chung và nhiều phiên ghi đồng thời; chưa cần cho demo một phiên. |
| bge-m3 / embedding lớn hơn | Xem xét nếu chất lượng retrieval của cấu hình khởi đầu không đáp ứng kết quả đo. |
| PhoWhisper / ASR khác | So sánh nếu faster-whisper không đạt chất lượng cần thiết trên audio tiếng Việt của dự án. |
| pyannote.audio | Để M2 diarization. Silero VAD phát hiện tiếng nói, không thay thế diarization phân biệt người nói. |
| viXTTS / F5-TTS-Vietnamese | Chưa cần cho luồng sinh audio khởi đầu; đánh giá lại nếu dữ liệu TTS hiện tại không đáp ứng nhu cầu. |
| Next.js / React | Chưa chọn vì UI M1 có thể triển khai bằng Streamlit; cân nhắc nếu cần copilot/UI phức tạp. |
| Ollama / vLLM cho LLM local | Điểm thưởng hoặc lựa chọn triển khai sau khi M1 ổn, không phải điều kiện bắt buộc. |
| RAGAS / DeepEval / promptfoo | Không thay thế contract trace và bộ chấm BTC; chỉ bổ sung khi có nhu cầu đánh giá chưa được harness đáp ứng. |
| Langfuse | Chưa bắt buộc; trace chuẩn là nền tảng trước, bổ sung observability khi có nhu cầu. |
| Voice realtime | Là M2; chưa ưu tiên trước memory, baseline và vòng cải tiến M1. |

## 9. Nguồn yêu cầu và contract

- [Đề bài SUDO CODE 2026](../SUDO%20CODE%202026%20-%20%C4%90%E1%BB%81%20B%C3%A0i%20D%E1%BB%B1%20%C3%81n%20Cu%E1%BB%91i%20K%C3%AC.pdf): C.1–C.6, ràng buộc D, gợi ý công nghệ E và các phụ lục.
- [Điều chỉnh đề của BTC](../dataset/btc/DIEU-CHINH-DE.md).
- [Giải đáp mentor](../dataset/btc/GIAI-DAP-MENTOR.md).
- [Schema tool BTC](../dataset/btc/schemas/tools.schema.json).
- [Schema Call Brief](../dataset/btc/schemas/call_brief.schema.json).
- [Schema trace](../dataset/btc/schemas/trace_log.schema.json).
- [Kiến trúc hiện tại](architecture.md).

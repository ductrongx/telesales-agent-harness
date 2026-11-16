# Quyết định công nghệ

> **Thiết kế mục tiêu, chưa phải hiện trạng triển khai.** Ưu tiên M1 đầy đủ: tiếp nối xuyên phiên/đa kênh, tool đúng nghiệp vụ, ASR local, đánh giá có baseline và cải tiến có người duyệt. Xem [kiến trúc](architecture-v1.md) và [workflow agent](workflow_agent.md).

## 1. Cơ sở quyết định

- **Nguồn chuẩn:** đề BTC + điều chỉnh + schema/tool tham chiếu. `archive/business_process_spec.md` mô tả nghiệp vụ chi tiết; `stage_map.md` dùng để đối chiếu S1–S6/H1, không dùng các TBD cũ để thay thế chính sách đã có.
- **Một agent điều phối, hai MCP server.** Không cần multi-agent/A2A để giải bài toán này; giảm lượt gọi LLM, chi phí và lỗi đồng bộ ngữ cảnh.
- **LLM hiểu lời khách và đề xuất hành động; code quyết định quyền thực thi, giá, trạng thái và ghi nhớ.** Prompt không phải hàng rào an toàn duy nhất.
- **Demo một máy, một phiên hoạt động theo M1.** Đa kênh là hợp nhất định danh/lịch sử, không bắt buộc tích hợp tổng đài, Facebook hay Zalo thật; UI mô phỏng kênh phải đi qua cùng API/harness.

## 2. Stack được chọn

| Lớp | Công nghệ | Lý do và giới hạn sử dụng |
|---|---|---|
| Nền tảng | **Python 3.12 + uv** | Một môi trường cho agent, ASR, MCP và eval; khóa dependencies bằng `uv.lock`. |
| Contract | **Pydantic 2**, JSON Schema BTC | Validate input, plan, tool result, memory, Call Brief và Handoff Brief; giữ tên tool/tham số bắt buộc của BTC. |
| LLM | **API qua LiteLLM**, gọi thư viện trực tiếp | Một đường gọi hỗ trợ đổi provider bằng cấu hình; không dựng Proxy. Model phải hỗ trợ tool calling và structured output; chốt model/version sau phép đo ở mục 5. |
| Agent harness | **LangGraph** | Một graph với state, routing và checkpoint; node không phải agent tự chủ. Không chồng thêm CrewAI, AutoGen hoặc Pydantic AI. |
| Tool | **FastMCP**, hai server `mcp-memory` / `mcp-commerce` | Đáp ứng C.3; kết nối local bằng stdio, tái sử dụng client/session thay vì khởi động server mỗi lượt. Tool nghiệp vụ có thể mock nhưng phải chạy logic thật, có schema và trạng thái. |
| State và memory | **SQLite + checkpointer SQLite của LangGraph** | Đọc chính xác theo ID; transaction cho đổi ý/supersede. Tách database checkpoint, memory và commerce theo chủ sở hữu ghi; không dùng vector DB làm hồ sơ khách. |
| RAG chính sách | **Chroma persistent + multilingual-e5-small** | Index local có thể dựng lại; tìm chính sách/FAQ theo ngữ nghĩa. Dùng `query:` / `passage:` theo model; giữ `chunk_id` BTC và lọc quyền/ngày hiệu lực trước khi lấy top-k. |
| ASR local | **faster-whisper / Whisper small** | Cấu hình đầu: CPU `int8`, tiếng Việt; có GPU mới thử cấu hình nhanh hơn. Chuẩn hóa tiền/SĐT/size/ngày bằng quy tắc và từ điển SKU. Không khẳng định đạt chất lượng trước khi đo. |
| Sinh dataset | **OpenAI SDK + edge-tts** | Giữ pipeline generation đang có; sinh hội thoại đa phiên dựa trên catalog/chính sách BTC. TTS chỉ sinh dữ liệu, không đưa vào đường phản hồi M1. |
| API | **FastAPI** | Nhận text/audio + metadata kênh, quản lý phiên/quyền trả lời; gọi harness dùng chung với eval. ASR offline tách khỏi đường chat. |
| UI | **Streamlit** | Hai màn khách/nhân viên: chat, upload audio, Call Brief, timeline, hàng chờ và nhận bàn giao. Không dùng session state của UI làm nguồn lưu trữ chính. |
| Đánh giá | **Runner của team + bộ chấm BTC**, `jiwer`, JSONL | Xuất trace đúng schema; tính RQR/CCR/TSR/HR, WER/CER và exact match tiền/SĐT. Không thay bộ chấm BTC bằng framework eval khác. |
| Cải tiến | **Knowledge Gap Loop**, phiên bản KB/prompt + bảng duyệt SQLite | Thu outcome và điểm eval; gom câu thiếu tri thức, đề xuất có nguồn, người duyệt, regression rồi phát hành/hoàn tác. Không fine-tune. |

Hiện `pyproject.toml` mới khai báo `openai`, `pydantic`, `python-dotenv`, `tqdm`; tài liệu này **không cài thêm dependencies hoặc triển khai runtime**.

## 3. Quyết định kỹ thuật quan trọng

| Bài toán | Quyết định |
|---|---|
| Nhận diện đa kênh | CRM đối chiếu SĐT/Zalo ID/FB ID, liên kết có bằng chứng khách cung cấp; không tìm danh tính bằng embedding. Số dùng chung/ngữ cảnh lệch → hỏi xác minh, chưa nạp lịch sử riêng và chưa ghi vào hồ sơ nào. |
| Bộ nhớ ba tầng | Working trong graph/checkpoint; profile/fact và episodic trong `mcp-memory`. Đọc profile + các phiên/hành trình liên quan bằng SQL trước; chưa vector hóa toàn bộ lịch sử khách. |
| Đổi ý, TTL, provenance | Một giá trị active cho mỗi `(customer, scope, key)`; transaction vô hiệu giá trị cũ rồi ghi mới. TTL theo §6.2 nghiệp vụ: đặc điểm 12 tháng, giao nhận 6 tháng, nhu cầu 3 tháng, rào cản 30 ngày. Giá đã báo luôn là lịch sử có ngày, không phải giá hiện hành. |
| Giá và chính sách | `pricing.get_quote` được dùng ngay từ đầu; tính tiền bằng số nguyên VND, không bằng LLM/RAG. Giá/KM/tồn kho xét `on=call_date`; chính sách hậu mãi chọn phiên bản theo ngày tạo đơn, rồi kiểm điều kiện theo ngày yêu cầu/ngày nhận hàng. |
| Giỏ nhiều món | State giữ toàn bộ dòng hàng và tổng giỏ. Commerce kiểm biến thể, điều kiện KM, món rẻ hơn, COD và phần vượt ngân sách; giữ args từng dòng theo BTC, bổ sung `basket_skus`/ID nhóm khi cần. Không tự coi các lệnh tạo đơn rời rạc là một giao dịch nguyên tử. |
| Tạo đơn không trùng | Commerce lưu operation ID + hash giỏ đã xác nhận + kết quả; chống phát lại cùng thao tác. Timeout ghi **unknown** và tra cứu trước; idempotency ở adapter không chứng minh hệ thống ngoài chưa tạo đơn. Không xác minh được → bàn giao, không tạo lại mù. |
| Call Brief nhanh | Tính sẵn episode cuối phiên; khi nhận diện vẫn phải kiểm KM/tồn kho và tương tác kênh khác. Ghép brief từ dữ liệu có cấu trúc, không thêm một lượt LLM bắt buộc chỉ để viết lại tóm tắt. |
| Tối ưu lượt LLM | Chỉ truy hồi đầu phiên/khi context thay đổi; plan theo hành động kế tiếp, không sinh kế hoạch dài. Song song các tool **đọc độc lập**; tool ghi tuần tự. Trích entity/memory candidate cùng kết quả có cấu trúc khi phù hợp, không mặc định gọi thêm agent QA mỗi lượt. |
| Guardrail và streaming | Chỉ phát nội dung đã kiểm giá/nguồn/quyền/PII; không stream raw token rồi mới kiểm. Bản đầu kiểm toàn bộ draft trước khi phát; chấp nhận TTFT chịu chi phí này và đo thực tế, không dùng câu chờ để làm đẹp chỉ số. |
| PII | Tách dữ liệu nội bộ khỏi context model: token hóa tên/SĐT/địa chỉ, tool adapter khôi phục chỉ khi được phép. Loại CCCD/STK và nội dung y tế khỏi memory dài hạn; log/trace/checkpoint phải được lọc. Chi tiết y tế cần bàn giao chỉ qua kênh nhân viên được phép, không index RAG. |
| Một người trả lời | API giữ `owner`, kênh trả lời và phiên bản state của hành trình. Nhân viên bấm nhận mới đổi owner; chặn output AI đang chạy nếu owner/version đã đổi. |

### Phạm vi tool

- **`mcp-memory`:** `memory.read`, `memory.write`; mở rộng supersede/expire/delete theo schema của team. Server tự kiểm scope, nguồn và quyền ghi, không để LLM sửa SQL tùy ý.
- **`mcp-commerce`:** `crm.get_customer`, `catalog.search`, `inventory.check`, `pricing.get_quote`, `order.create`, `order.status`, `order.update`, `schedule.callback`, `handoff.transfer`; thêm truy hồi chính sách và tra operation khi cần.
- Dùng sớm `order.status` để xử lý đơn unknown/hậu mãi, dù đề xếp chức năng này vào M2. `order.update` cho đổi size và `schedule.callback` đã nằm trong contract M1 cập nhật.
- Tool tham chiếu là nền đối chiếu, **không phải backend hoàn chỉnh**: cần lớp lưu bền, quyền truy cập, kiểm điều kiện hậu mãi và kết quả thực thi. `pickup_scheduled` chỉ là đã lên yêu cầu lấy hàng, không phải đã đổi/hoàn tiền xong.

## 4. Phạm vi triển khai và điểm cần chốt

| Làm trong thiết kế lõi | Để sau khi M1 ổn |
|---|---|
| Chat + audio offline; memory xuyên phiên/đa kênh; giá/KM theo ngày; đổi ý; bàn giao; hẹn; hậu mãi; TTL/provenance để qua ca khó | Voice realtime, barge-in, diarization tự động, voiceprint, copilot/cảnh báo cho nhân viên |
| Hai MCP server; RAG chính sách có phiên bản/quyền; full/baseline; Knowledge Gap Loop qua hai vòng | Exemplar Bank là cơ chế thứ hai; simulator và LLM-judge đối chiếu ≥20 mẫu; ≥3 vòng và phân tích cải tiến gây hại |

**Chưa cần:** PostgreSQL/Redis/Celery, vector service riêng, Mem0/Zep, Langfuse, LLM local. Chỉ xem xét khi tải ghi đồng thời, job nền hoặc nhu cầu quan sát vượt mô hình một máy; tránh thêm hạ tầng trước khi có số đo.

**Quy tắc chưa được duyệt:** timeout chat 30 phút, phân nhiều hành trình, kênh mới nhất trả lời và một số thẩm quyền ở §6.4 vẫn ghi “Đề xuất”. Đưa vào cấu hình nghiệp vụ, không gọi là quyết định BTC. FL11 nói giữ ưu đãi khi tách đơn cùng ngày trong khi KM-05 BTC yêu cầu hai máy cùng đơn: không tự mở rộng ưu đãi; cần chốt quy tắc với nguồn chính sách có thẩm quyền. Không cam kết giảm thêm hoặc hạn báo lại khi chưa được duyệt.

## 5. Điều kiện chấp nhận thiết kế

- **Chọn model bằng đo lường:** so sánh ứng viên trên cùng tập phát triển theo tool-call/schema accuracy, TSR, HR, p95 và chi phí/cuộc; ưu tiên model nhỏ nhất đạt yêu cầu. Cố định provider/model/version, tham số và KB cho từng run; không tự fallback model giữa full/baseline.
- **Một harness, hai cấu hình:** `full` dùng memory xuyên phiên; `baseline_no_memory` xóa working state khi sang cuộc mới, không nạp profile/episode/brief/lịch sử qua CRM hoặc RAG. Vẫn cho phép tra dữ liệu nghiệp vụ cần thiết khi khách yêu cầu; không tắt tool để làm baseline yếu giả tạo.
- **Cô lập phép đo:** cùng scenario, model, tham số, ngày, seed dữ liệu và phần cứng; database/commerce state riêng cho từng run, giữ chuỗi phiên trong từng scenario. Không đưa `must_not_ask`, `must_carry_over`, `success_if` hoặc đáp án chấm vào agent; brief phải tự suy ra từ memory.
- **Bằng chứng bắt buộc:** ≥20 kịch bản đa phiên + ≥5 ca khó; RQR giảm tương đối ≥40%, TSR ≥70%, HR giá/KM ≤5%; báo TSR ca khó và vi phạm an toàn. Chấm claim/câu hỏi từ lời thoại thực tế, không lấy nhãn do agent tự khai làm kết quả cuối cùng.
- **Hiệu năng là mục tiêu, chưa phải kết quả:** Call Brief ≤5 giây; TTFT p95 ≤3 giây, total p95 ≤8 giây trên ≥100 lượt, bỏ 3 warm-up. Đo ASR riêng; WER/CER/entity accuracy trên audio BTC + ≥20 file của team. RAG đo Recall@3/@5, abstain/false-abstain trên tập BTC.
- **Cải tiến không làm sai phép so sánh:** vòng 0 và 1 dùng golden set giữ nguyên; câu mới được sinh thành regression candidate, bổ sung cho phiên bản bộ test tiếp theo. Thay đổi chỉ phát hành khi được duyệt, không tăng HR/vi phạm và không làm giảm KPI đã chốt; giữ phiên bản để hoàn tác.

## 6. Tài liệu căn cứ

- [Đề BTC](SUDO%20CODE%202026%20-%20%C4%90%E1%BB%81%20B%C3%A0i%20D%E1%BB%B1%20%C3%81n%20Cu%E1%BB%91i%20K%C3%AC.pdf) — C.1–C.6, D, F và phụ lục A–C.
- [Điều chỉnh BTC](../dataset/btc/DIEU-CHINH-DE.md), [giải đáp mentor](../dataset/btc/GIAI-DAP-MENTOR.md), [tool schema](../dataset/btc/schemas/tools.schema.json), [tool tham chiếu](../dataset/btc/eval/mock_tools.py).
- [Nghiệp vụ chi tiết](archive/business_process_spec.md), [stage map](archive/stage_map.md), [quy tắc KM](../dataset/btc/policy/dieu-khoan-khuyen-mai.md), [đo latency](../evals/huong-dan-do-latency.md).

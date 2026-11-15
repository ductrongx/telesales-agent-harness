# E-commerce Call Center Agent

Harness Agent tư vấn bán hàng thương mại điện tử bằng tiếng Việt, duy trì ngữ cảnh khách hàng xuyên phiên và đa kênh. Hệ thống hướng tới chat text và xử lý file ghi âm offline, kết hợp bộ nhớ khách hàng, tool nghiệp vụ, RAG, guardrails và đánh giá so với baseline không có bộ nhớ.

**Hiện trạng:** runtime chạy pipeline perceive trước LangGraph; graph bắt đầu `working → summarise → orchestrator`, tiếp theo là identity CRM và commerce tool/observe loop. Policy retrieval/handoff chưa cấu hình; profile/episodic có thể đọc từ memory store nếu được cấu hình. Input/Action/Result/Output Guard nằm ở runtime và wrapper harness, không phải node graph hoặc LLM mới. Chưa kiểm claim nghiệp vụ đầy đủ.

Nhánh trả lời: `orchestrator → respond → END`. Respond chốt AIMessage có sẵn vào `final_response`, không gọi thêm LLM hay append message; runtime áp dụng Output Guard rồi trả AgentResponse. Kiểm chứng tích hợp: **55 tests PASS** (harness, orchestration, identity integration, tool loop, contracts, CLI). Smoke graph với model theo kịch bản đã kiểm reply masked, không thêm reasoning call/message, xóa final_response khi lỗi và giữ replay.

## Công nghệ

Stack được chọn; không đồng nghĩa tất cả đã được cài đặt hoặc triển khai:

- **Python 3.12**, **uv** — ngôn ngữ và quản lý môi trường.
- **LangGraph** — graph điều phối agent, working state và checkpoint.
- **LiteLLM** — gọi LLM từ nhiều provider.
- **Pydantic** — schema và validation.
- **MCP / FastMCP** — cung cấp memory và business tools.
- **SQLite** — profile, episodic memory và checkpoint.
- **Policy RAG trên CPU** — agent mặc định dùng Jina v3 Hybrid, BGE-M3 là tùy chọn; không dùng Chroma. [Cài đặt, tích hợp và kết quả BTC](docs/RAG.md).
  Eval QA: `python -X utf8 scripts/run_rag_eval.py` tự ingest, nạp model một lần, xuất `labels/qa_labeled.json`, `results/rag_results.json`, `run.json` và in điểm reference ra terminal; không lưu report điểm. [Cách chạy và ghi report bằng reference](docs/RAG.md#xuất-labels-và-results-rag-bằng-một-lệnh).
- **faster-whisper / Whisper small** — ASR local.
- **edge-tts** — sinh audio cho dataset.
- **FastAPI** — backend.
- **Streamlit** — giao diện chat, Call Brief và memory timeline.
- **Harness đánh giá của team và bộ chấm BTC** — baseline, trace và metrics.

Pipeline generation hiện dùng **OpenAI SDK**, **python-dotenv** và **tqdm**, đọc cấu hình từ `.env`; chưa chuyển sang LiteLLM hoặc `configs/model.yaml`.

Dataset generation writes raw conversations to `<dataset>/conversation/conversations.jsonl`, one scenario per `(customer_id, journey_id)`, preserving raw turns and compact customer identity. `dataset_summary.json`, `judge_reviews.jsonl`, `judge_summary.json`, `testset.json`, and `private_test.json` remain at the dataset root; ASR/audio locations are unchanged. CLI `--dataset` and `--output-dir` continue to mean the dataset root. Raw turns are not entity-labeled, do not attach `audio_path`, and do not generate audio. Test reference files contain only selected scenario references; private is a self-authored holdout, not BTC's actual hidden tests. See [generation guide](docs/dataset_generation.md).

## Cấu trúc dự án

```text
.
├── src/
│   └── ecommerce_callcenter_agent/
│       ├── main.py              # Entrypoint backend ASGI
│       ├── api/                 # FastAPI app, routes, HTTP adapters và lifespan
│       ├── chat/                # DB và service chat vận hành, chỉ FastAPI sử dụng
│       ├── agent/               # Harness và các node trong graph
│       │   ├── __init__.py
│       │   ├── harness.py        # Điểm vào chung cho API và eval
│       │   └── nodes/           # Các bước xử lý trong graph
│       │       └── __init__.py
│       ├── llm/                 # Lớp gọi model
│       ├── perception/          # ASR, chuẩn hóa, trích intent/entity
│       ├── identity/            # Resolve danh tính khách hàng
│       ├── memory/              # Profile, episode, policy và Call Brief
│       ├── rag/                 # Index và truy hồi tài liệu
│       ├── tools/               # MCP client và xử lý tool call
│       ├── mcp_servers/         # Memory và commerce MCP entrypoints
│       ├── guardrails/          # Input/action/result/output boundaries + PII
│       ├── improvement/         # Feedback và knowledge gaps
│       └── prompts/             # Prompt của hệ thống
├── apps/
│   └── streamlit_app.py          # UI entrypoint
├── configs/
│   ├── model.yaml               # Alias model chính/dự phòng cho LiteLLM
│   └── mcp.json                 # Cấu hình MCP, hiện chưa có server
├── dataset/
│   ├── btc/                     # Dữ liệu và contract BTC, giữ nguyên
│   ├── genaration/              # Raw conversation generation
│   └── generated/               # Generated datasets and independent imports
├── evals/                       # Code đánh giá, tool tham chiếu và reports
├── scripts/                     # Entrypoint sinh/validate dataset
├── tests/                       # Test offline
├── docs/                        # Tài liệu dự án
├── run_eval.py                  # Chạy baseline/full và xuất trace BTC; không chấm metric
├── CONTRIBUTING.md              # Quy tắc branch, commit và PR
├── pyproject.toml
├── uv.lock
└── .env.example                 # Mẫu cấu hình generation, không chứa secret
```

Luồng chạy test, nguồn từng field trace và giới hạn rule extractor:
[docs/evaluation-trace-flow.md](docs/evaluation-trace-flow.md).

### Import test set từ Excel

Luồng Excel → BTC scenario là import riêng, không chạy LLM và không phải luồng
generation từ seed. Nguồn là [Google Sheet test_dataset](https://docs.google.com/spreadsheets/d/13I69MkmIsAgm4JVSLp4KKcS47fXepeeVncZ42iogg5E/edit).
Export Microsoft Excel (`.xlsx`) rồi thay
`dataset/genaration/input_data/test_dataset.xlsx`; giữ tab `public` và `private`.
Các tab backup được bỏ qua. `dataset_seed.xlsx` không phải nguồn của luồng này.

Chạy từ root (public là mặc định):

```bash
uv run python scripts/load_test_set.py --input dataset/genaration/input_data/test_dataset.xlsx --output-dir dataset/generated/test_set
uv run python scripts/load_test_set.py --input dataset/genaration/input_data/test_dataset.xlsx --output-dir dataset/generated/test_set --split public
uv run python scripts/validate_test_set.py --input-dir dataset/generated/test_set
uv run python scripts/validate_test_set.py --input-dir dataset/generated/test_set --split public
```

Workbook tab `public` và `private` tương ứng thư mục output cùng tên. Loader chỉ
xuất public mặc định; private phải chọn rõ `--split private`. Private hiện không
hợp lệ, và lỗi của split được chọn không được tự bỏ qua. Validator mặc định kiểm
tra cả hai split; `--split` giới hạn phạm vi. Nạp lại cần workbook đầy đủ và thay
snapshot scenario trong split đã chọn (nhận case thêm/sửa/xóa), không append delta;
split còn lại được giữ nguyên.

Các dòng Excel được nhóm theo `scenario_id` thành `calls` có `call_n` liên tục
1–3. `customer_id` nối CRM; khách mới có thể có `customer_phone`, `customer_name`,
`honorific` tường minh trong nguồn mà không cần thêm CRM. Cột JSON có cấu trúc
giữ kiểu JSON lồng nhau. Ngày Excel thành ISO date, kể cả hệ ngày 1904.
`expected_outcome` được bỏ nếu ô trống; nếu có phải là chuỗi outcome BTC canonical
(null trong JSON output không hợp lệ). Facebook/Zalo được chuẩn hóa channel canonical.
Ghi chú `test_notes` có thể khác nhau giữa các phiên: loader giữ đủ nội dung,
gắn nhãn `call_n` và gom vào `notes` cấp scenario theo thứ tự cuộc gọi.

Validator kiểm tra định dạng BTC từ `dataset/btc/schemas/scenario_format.md`,
tool contract và mẫu BTC: JSON/types, duplicate keys/nonfinite values, ID trùng,
`call_1..call_3` liên tục và tên tool hợp lệ. `expected_outcome`, `channel` và
các field cuộc gọi khác chỉ bắt buộc khi contract/mẫu yêu cầu; không bắt mọi
call có outcome. `args_match` là subset tool arguments, còn `facts_established` và
`ground_truth_facts` là object mở. Kiểm tra định dạng không chứng minh giá,
tồn kho hay trạng thái backend/đơn hàng và không reset memory. Facts là ground
truth evaluator/simulator, không được tự đưa vào memory của agent. Test set này
khác conversation/ASR. Ba file production của luồng: `dataset/genaration/load_test_set.py`,
`scripts/load_test_set.py`, `scripts/validate_test_set.py`. BTC README nhắc
`dataset/btc/eval/validate_scenarios.py`, nhưng file đó hiện không có trong checkout.

Đã chạy CLI trên Excel hiện tại: **public 51 scenario / 68 cuộc gọi**, validator
đọc output thành công; private chưa nạp (thư mục rỗng không có nghĩa đã kiểm
dữ liệu private). Hướng dẫn mapping và nguồn:
[README generation](dataset/genaration/README.md#nạp-bộ-test-scenario-từ-excel).

Handoff/retrieval có node trong graph nhưng chỉ báo `not_configured`; không có backend, service hooks hoặc memory persistence.

## Cấu hình model cho LiteLLM

`src/ecommerce_callcenter_agent/llm/router.py` cung cấp `load_model_list(path=...)`,
mặc định đọc `configs/model.yaml` theo thư mục dự án, không phụ thuộc thư mục chạy.
Có thể truyền đường dẫn `.yml` hoặc `.yaml` khác.

`fast` và `summary` dùng `openai/responses/gpt-6-luna`, `reasoning_effort: none`.
API runtime vẫn chọn alias `fast` qua `API_MODEL`; perception/extraction cũng
dùng model runtime này, không cấu hình thêm LLM riêng cho retrieval RAG.
Alias `reasoning` dùng `openai/responses/gpt-6.1-sol`, effort `low`. Cả ba
deployment dùng tiền tố `responses/` để bật bridge Responses API của LiteLLM.
`allowed_openai_params: [reasoning_effort]` chuyển tiếp tham số reasoning hợp lệ
cho model mới mà LiteLLM chưa nhận diện; không dùng `drop_params` để bỏ nó.
Không gửi `temperature`/`top_p` mặc định cho các deployment OpenAI này.
Fallback DeepSeek hiện có được giữ nguyên. `.env.example` chọn Luna cho hai
vai sinh hội thoại và Sol cho `JUDGE_LLM_MODEL`; judge là luồng offline riêng,
không phải alias `reasoning` của runtime. Kiểm tra lại latency, RQR/CCR/TSR
trên cùng bộ test trước khi kết luận model mới tốt hơn.

Smoke đổi model: 6 test gateway/JSON recovery đạt; request thật không fallback
đã qua tool roundtrip `auto` → `none` trên Luna/Sol, summary tiếng Việt,
structured extraction Luna và JSON judge Sol. Đây không phải benchmark TSR/CCR/RQR.
LiteLLM bridge hiện lỗi khi ép một tool bằng object `tool_choice` kiểu Chat
Completions (`tool_choice.name` bị thiếu); runtime đang dùng `auto`/`none`,
không dùng dạng ép tên tool đó.

```python
import yaml
from litellm import Router
from ecommerce_callcenter_agent.llm.router import DEFAULT_CONFIG_PATH, load_model_list

with DEFAULT_CONFIG_PATH.open(encoding="utf-8") as stream:
    config = yaml.safe_load(stream)

model_list = load_model_list()
router = Router(model_list=model_list, **config["router_settings"])
```

- Mỗi phần tử trong `configs/model.yaml` có `model_name` và `litellm_params`
  độc lập; không dùng YAML anchor hay metadata dùng chung.
- Tham số từng model: `model`, `temperature`, `top_p`, `max_tokens`, `timeout`.
  `top_p` là nucleus sampling; chỉ thêm `top_k` nếu provider hỗ trợ.
  Các model OpenAI/DeepSeek hiện cấu hình không hỗ trợ `top_k`.
- `litellm_params.api_key` là **tên biến môi trường**, ví dụ `OPENAI_API_KEY`.
  Loader lấy giá trị bằng `os.environ[tên_biến]`; thiếu biến sẽ báo `KeyError`.
  Loader không tự đọc `.env`. Danh sách trả về chứa API key thật: không log danh sách này.
- `router_settings.fallbacks` giữ các tuyến dự phòng và được truyền vào Router
  như ví dụ trên; từng model dự phòng cũng có cấu hình đầy đủ riêng.
- Loader chỉ thay tên biến môi trường trong `api_key` bằng giá trị thật.
  `model`, `api_base` (nếu có) và mọi tham số khác được giữ nguyên như trong YAML.

Chạy kiểm tra load cấu hình (không gọi API):

```bash
uv run python src/ecommerce_callcenter_agent/llm/router.py
```

Entry point này đọc `.env` ở thư mục gốc dự án, giữ nguyên biến môi trường đã có,
và in số model cùng alias/model ID; không in API key.

### LLMClient — cổng gọi model của hệ thống

Các thành phần gọi model qua `src/ecommerce_callcenter_agent/llm/client.py`,
không tự tạo Router hoặc gọi provider riêng. Tạo một client dùng lại cho nhiều request:

```python
from dotenv import load_dotenv
from ecommerce_callcenter_agent.llm.client import LLMClient

load_dotenv()
client = LLMClient()  # Hoặc LLMClient(config_path="configs/model.yaml")

response = client.completion(
    model="fast",
    messages=[{"role": "user", "content": "Xin chào"}],
    temperature=0.3,
)
print(response.choices[0].message.content)
```

- Trong hàm async, dùng `await client.acompletion(model=..., messages=...)`.
- Client đọc `model_list` qua loader hiện có và áp dụng `router_settings` từ cùng YAML.
  Alias và fallback do LiteLLM Router xử lý; không có retry/fallback riêng ở client.
- `messages` theo định dạng OpenAI (`role`, `content`, `tool_calls`, `tool_call_id`).
  Nếu lấy từ `AgentState`, dùng `langchain_core.messages.convert_to_openai_messages`
  để chuyển các LangChain message trước khi gọi.
- Tham số keyword như `temperature`, `max_tokens`, `tools`, `response_format` được
  truyền cho LiteLLM; giá trị theo request ghi đè mặc định của model.
- Trả nguyên response gồm content, tool calls và usage. Với `stream=True`,
  trả iterator/async iterator của LiteLLM; lỗi từ LiteLLM được truyền về caller.
- Constructor không tự đọc `.env`; entrypoint ứng dụng chịu trách nhiệm nạp môi trường.
  Cần cung cấp key của mọi deployment khai báo trong YAML trước khi tạo client.

Chạy smoke test gọi API thật qua alias `fast` (có tính phí theo provider):

```bash
uv run --directory src python -m ecommerce_callcenter_agent.llm.client
```

Entry point nạp `.env` ở thư mục gốc, giới hạn output 32 token và in model,
câu trả lời, usage; không in API key.

#### Tool calling

`completion()` và `acompletion()` nhận danh sách schema tool qua tham số `tools`:

```python
response = client.completion(
    model="fast",
    messages=[{"role": "user", "content": "Kiểm tra tồn kho SKU-1"}],
    tools=[{
        "type": "function",
        "function": {
            "name": "get_stock",
            "description": "Tra tồn kho theo SKU",
            "parameters": {
                "type": "object",
                "properties": {"sku": {"type": "string"}},
                "required": ["sku"],
            },
        },
    }],
)
tool_calls = response.choices[0].message.tool_calls or []
```

Model tự quyết định có gọi tool hay không theo mặc định của provider.
Client không thực thi tool: caller cần kiểm tra tên tool, parse/validate JSON
`call.function.arguments`, kiểm tra quyền rồi gọi tool nghiệp vụ.
Để model trả lời tiếp, thêm assistant message chứa `tool_calls` vào lịch sử,
sau đó thêm message `role="tool"`, `tool_call_id=call.id`, `content` là kết quả tool
đã serialize thành chuỗi và gọi client lần nữa. Không bỏ assistant tool-call message
hoặc làm mất liên kết `tool_call_id`.

Kiểm tra gateway bằng HTTP server OpenAI-compatible chạy local, không dùng API key thật:

```bash
uv run python -m unittest tests.test_llm -v
```

### FastAPI — backend cho frontend

Cài và chạy **từ root repo**, không chạy trực tiếp `api/app.py`:

```powershell
uv sync --locked
Copy-Item .env.example .env  # chỉ lần đầu; không ghi đè .env đã cấu hình
# Điền key của các deployment trong configs/model.yaml.
uv run python -m ecommerce_callcenter_agent.main
```

Mặc định server nghe `http://127.0.0.1:8000`; Swagger tại `/docs`, schema tại
`/openapi.json`. `main.py` chỉ đọc cấu hình và chạy Uvicorn một worker;
`api/app.py::create_app` sở hữu app/lifespan. LLM gateway, commerce MCP và một
AgentRuntime được tạo khi startup, dùng chung cho các request và đóng khi shutdown
hoặc startup thất bại. Không load model/kết nối backend lúc import.

| Biến `.env` | Mặc định | Ý nghĩa |
|---|---|---|
| `API_HOST`, `API_PORT` | `127.0.0.1`, `8000` | Bind server; `0.0.0.0` chỉ khi chủ động cho phép truy cập mạng |
| `API_MODEL` | `fast` | Alias trong cấu hình LLM hiện có |
| `API_MODEL_CONFIG` | `configs/model.yaml` của repo | Cấu hình dùng chung cho LLMClient |
| `API_MCP_CONFIG` | `configs/mcp.json` của repo | Commerce MCP hiện có |
| `API_MEMORY_DB` | không bật | Đường dẫn SQLite memory; bỏ trống để dùng baseline không-memory |
| `API_CHAT_DB` | không bật | SQLite chat riêng: conversation, tin nhắn, bàn giao và SSE events; không dùng chung file memory |
| `API_AGENT_TIMEOUT` | `120` giây | Ngân sách perceive + agent graph; không phải kết quả đo p95 |
| `API_UPLOAD_MAX_BYTES` | `10485760` (10 MiB) | Giới hạn file upload đo từ dữ liệu thực |
| `API_JSON_MAX_BYTES` | `65536` (64 KiB) | Giới hạn JSON và phần dung lượng phụ cho multipart |
| `API_AUDIO_TIMEOUT` | `120` giây | Ngân sách xử lý recording; native inference đang chạy phải kết thúc an toàn trước khi đóng upload |
| `API_ASR_MODEL` | `small` | Whisper multilingual model hoặc thư mục weights local; không dùng `small.en` cho tiếng Việt |
| `API_ASR_DEVICE`, `API_ASR_COMPUTE_TYPE` | `cpu`, `int8` | Backend faster-whisper/CTranslate2 |
| `API_ASR_CORRECTIONS_PATH` | `configs/asr_product_patterns.json` của repo | Regex phát âm cho tên sản phẩm canonical; nạp khi khởi động API |
| `API_AUDIO_MAX_DURATION_SECONDS` | `1800` giây | Giới hạn decoded audio, độc lập giới hạn byte |
| `API_CORS_ORIGINS` | rỗng | Origin frontend, phân tách bằng dấu phẩy, ví dụ `http://localhost:5173`; không wildcard/credentials |

Đường dẫn cấu hình tương đối được hiểu từ thư mục chạy (root repo theo lệnh trên).
Frontend khác origin cần cấu hình CORS; CORS **không phải authentication**.
Demo M1 chỉ một process/worker. Checkpoint và vault của agent vẫn ở RAM;
DB chat chỉ lưu hội thoại vận hành, không thay thế checkpoint. Không triển khai
authentication: `staff_id` chỉ ghi nhận người thao tác. Không mở API này ra mạng
công khai; CORS không ngăn người khác đọc/gửi tin hoặc tự nhận là sale.

Bật memory dài hạn bằng `.env`:

```dotenv
API_MEMORY_DB=data/memory.sqlite3
```

Sau đó khởi động lại backend. Lifespan mở `SqliteMemoryStore`, tạo thư mục cha,
chạy migrations và truyền `MemoryServices` vào AgentRuntime. Store dùng chung trong
process, đóng khi shutdown hoặc startup thất bại. DB lỗi/không tương thích làm
startup thất bại, không âm thầm chuyển sang chế độ không-memory.

Không đặt hoặc để trống `API_MEMORY_DB` thì memory tắt; có thể chọn lại baseline
mà không xóa DB. Profile và dữ liệu memory đã ghi có thể được nạp lại cho khách
đã nhận diện sau restart. **Checkpoint và vault vẫn ở RAM**, không được khôi phục
từ DB memory hay DB chat. HTTP request kết thúc không tự gọi `close_session`;
chỉ API đóng conversation bên dưới mới kết thúc phiên chat và chốt episode nếu có state.

Kiểm chứng bật/tắt memory, recall sau app restart, đóng SQLite và lỗi migration:
`uv run python -X utf8 -m unittest tests.test_api_memory tests.test_api_settings tests.test_api_message -q`
— **20 tests PASS**. Smoke HTTP qua hai process backend kế tiếp dùng cùng DB đã
nạp lại `room_area_m2=37` vào prompt của lượt sau; dùng SQLite, CRM MCP và runtime
thật, LLM HTTP local theo kịch bản. Không tuyên bố session checkpoint bền qua restart.

#### Chat vận hành: customer → agent → sale

Backend gồm FastAPI, `chat/ChatService` và `ConversationCoordinator`. Chỉ bổ sung
metadata tùy chọn trong `AgentState`; không đổi runtime, graph routing, prompt,
tool executor, AgentResponse, memory hoặc logic eval. Bật bằng `.env`, rồi chạy lại:

```dotenv
API_CHAT_DB=data/chat.sqlite3
# Độc lập; chỉ bật nếu muốn dùng memory dài hạn:
API_MEMORY_DB=data/memory.sqlite3
```

Lifespan tạo thư mục, migrate chat DB và đóng connection khi shutdown/startup lỗi.
Hai cấu hình DB phải trỏ tới hai file khác nhau. Không đặt `API_CHAT_DB` thì các
route chat trả `503 chat_not_configured`; `/agent/message` cũ vẫn hoạt động.

**Một `conversations.id` chính là một `AgentRequest.session_id` = một phiên chat.**
Không tạo ID/bảng session thứ hai. Handoff không đổi ID; đóng conversation kết
thúc phiên. `client_message_id` của mỗi tin khách được dùng làm `turn_id`; ID
UUID của bản ghi message là khóa lưu trữ, không phải session ID.

| Bảng chat chính | Dữ liệu |
|---|---|
| `conversations` | Kênh/ngày, identity hints, định danh CRM đã resolve, trạng thái, owner và sale phụ trách |
| `messages` | Tin customer/agent/staff, thứ tự trong phiên, liên kết reply, receipt chống chạy lại |
| `handoffs` | Liên kết conversation + turn công bố state, ticket provider, brief snapshot và assignment |
| `events` | Sự kiện bền trong DB, cursor tăng dần để SSE nhận mới và replay khi reconnect |

`chat_schema_migrations` và `handoff_cursors` là bảng phụ trợ version/cursor.
Đây không phải các bảng profile/episodic trong [MEMORY.md](docs/MEMORY.md).

Luồng xử lý:

1. API lưu tin khách trước khi gọi `AgentRuntime.run()`, dùng nguyên conversation ID.
2. Coordinator đọc checkpoint RAM trước/sau inference qua `runtime.session_state()`;
   nhận kết quả bàn giao từ các field state riêng, **không đọc `tool_calls` hoặc
   suy luận từ lời agent**. Brief/ticket được lưu đúng đầu vào producer cung cấp.
3. Queued chỉ là chờ nhận: coordinator chuyển owner sang queue qua `set_owner()`
   có sẵn, lưu tin khách tiếp theo nhưng không gọi agent. Sale accept mới gán
   owner=staff; đồng bộ `handoff_status=accepted`, `assigned_staff_id` vào RAM.
   Backend chỉ cập nhật metadata điều phối, không sửa working slots, giỏ hoặc quote.
4. Tin customer/staff sau accept chỉ lưu DB và phát SSE, không đi qua LLM.
   Đóng phiên chặn tin mới; retry tin đã nhận không chạy lại LLM/tool.

**Contract nối producer handoff — phần tạo brief do người triển khai agent cung cấp:**

| Field tùy chọn trong `AgentState` | Quy tắc |
|---|---|
| `handoff_brief` | Object brief đã bảo vệ PII; phải có nội dung khi queued/unknown |
| `handoff_status` | Producer công bố `queued`, `unknown` hoặc `failed`; vắng/`none` nghĩa chưa có handoff |
| `handoff_ticket_id` | Ticket thực tế; chuỗi không rỗng bắt buộc khi queued |
| `handoff_turn_id` | Đúng `turn_id` đã tạo kết quả bàn giao; không dùng lại kết quả cũ cho turn mới |
| `assigned_staff_id` | Backend gán khi sale nhận; producer không tự gán |

Producer ghi bốn field handoff vào checkpoint của đúng session trước khi trả quyền
điều khiển về backend; không tự đổi owner, không tự đánh dấu accepted/closed.
Coordinator nhận cả queued/unknown/failed, còn accepted/closed do backend quản lý.
Không có notice mới thì không tạo case, dù trace chứa `handoff.transfer`.

**Chưa triển khai producer brief trong agent:** thay đổi này chỉ hoàn thiện backend
tiêu thụ state. Tool BTC hiện tại không tự điền những field mới; cần nối producer
của bạn thì handoff mới tự chuyển sang hàng chờ backend. Không có LLM bổ sung,
không tạo brief giả, không fallback sang trace. Nếu runtime lỗi, producer phải
bảo đảm kết quả handoff còn hiện diện ở state tại boundary trả về; backend không
thể phục hồi một notice đã bị rollback hoặc chưa được công bố.

Brief/ticket đã công bố cho cùng turn không được thay nội dung qua retry.
Queued thiếu brief/ticket bị từ chối `invalid_handoff_state`, không tạo case thành công.
RAM giữ trạng thái phiên đang chạy; DB lưu bền case/assignment và làm nguồn đối soát
cho metadata điều phối. Không tạo checkpoint thiếu working state khi khôi phục DB.


| Method | Endpoint | Mục đích |
|---|---|---|
| POST | `/conversations` | Tạo phiên; body `channel`, `call_date`, `identifiers` tùy chọn |
| GET | `/conversations?owner_type=agent&status=active` | Giám sát phiên; lọc thêm `staff_id`, phân trang ổn định bằng `before_id`, `limit` |
| GET | `/conversations/{id}` | Trạng thái và người phụ trách phiên |
| GET | `/conversations/{id}/messages?after_sequence=0&limit=50` | Lịch sử theo thứ tự, phân trang bằng sequence |
| POST | `/conversations/{id}/messages` | Tin khách: `client_message_id`, `content` |
| POST | `/staff/conversations/{id}/messages` | Tin sale: thêm `staff_id`; phải là sale đã nhận phiên |
| GET | `/staff/conversations/{id}/context` | Conversation, case/brief, định danh đã resolve và projection memory cho sale |
| GET | `/staff/handoffs?status=queued` | Hàng chờ; hỗ trợ `unknown`, `accepted`, `all`, `staff_id`, `after`, `limit` |
| GET | `/staff/handoffs/{id}` | Brief snapshot và conversation ID của case |
| POST | `/staff/handoffs/{id}/accept` | Body `{"staff_id":"sale-01"}`; nhận lại cùng sale là idempotent |
| GET | `/conversations/{id}/events` | SSE; reconnect bằng `Last-Event-ID` hoặc `after_id` |
| POST | `/conversations/{id}/close` | Kết thúc phiên chat |

Danh sách giám sát có tin mới nhất của từng phiên; mở phiên dùng endpoint lịch sử
và SSE hiện có. Xem phiên không tự nhận hoặc đổi owner. Danh sách dùng thứ tự tạo
phiên để phân trang không nhảy khi có tin mới; `updated_at` phản ánh hoạt động.
Frontend cần refresh danh sách; SSE hiện là theo từng conversation, không phải
luồng sự kiện toàn cục cho tất cả phiên.

Staff context không gọi LLM hoặc dựng lại handoff brief. Memory lấy từ các API đọc
hiện có theo customer_ref mà runtime đã resolve và backend lưu lại; không chọn
khách bằng phone/customer_id trong brief hoặc request của người xem. Memory có
status `available`, `disabled`, `identity_unresolved` hoặc `error`. History phân
trang qua endpoint messages riêng, không nhồi toàn bộ vào một response context.
Migration chat v2 giữ lịch sử/case cũ và thêm định danh đã resolve cho việc đọc
memory sau restart; dữ liệu v1 chưa biết khách vẫn unresolved, không đoán từ hints.


Ví dụ PowerShell, không cần Authorization header:

```powershell
$base = "http://127.0.0.1:8000"
$created = Invoke-RestMethod -Method Post "$base/conversations" -ContentType "application/json" -Body '{"channel":"web_chat","call_date":"2026-10-20","identifiers":{}}'
$id = $created.conversation.id
Invoke-RestMethod -Method Post "$base/conversations/$id/messages" -ContentType "application/json" -Body '{"client_message_id":"customer-01","content":"Xin chao"}'
Invoke-RestMethod "$base/conversations/$id/messages"
curl.exe -N "$base/conversations/$id/events"
```

`POST messages` trả receipt gồm `message`, `agent_message`, `status`, `error`.
`processing` trả HTTP 202 khi retry tin đang chạy; `failed` trả 502;
`interrupted` trả 409; `completed`, `queued`, `staff_owned`, `closed` trả 200.
Tin mới vào phiên đã đóng, ID trùng khác nội dung/người gửi, hoặc sale chưa nhận
phiên trả 409. `client_message_id` phải duy nhất trong phiên, kể cả tin sale;
frontend nên dùng UUID và giữ nguyên ID/nội dung khi retry.

SSE phát `message.created`, `message.processed`, `handoff.queued/unknown/failed`,
`handoff.accepted`, `conversation.closed` và `conversation.recovery_required`
nếu có turn dở khi startup. Client deduplicate bằng event ID/message ID; SSE có
thể replay sự kiện sau reconnect, không bảo đảm mỗi sự kiện chỉ được nhận một lần.
Hàng chờ có case `unknown` nghĩa chưa biết chắc provider đã nhận, không phải
ticket đã xác nhận; hệ thống không tự gọi lại tool để đoán kết quả.

**Giới hạn restart:** lịch sử, receipt, brief và sale assignment bền; khách–sale
tiếp tục trên cùng ID sau restart. Checkpoint/vault agent không bền và không được
API tự dựng từ tin nhắn. Phiên đang do agent xử lý bị mất runtime trả lỗi
`runtime_session_unavailable` cho tin mới; đọc lịch sử/retry receipt vẫn được.
Turn dở được đánh dấu interrupted và giữ owner queue, không tự chạy lại tool.
Cần đóng phiên cũ và tạo phiên mới để chạy agent, không giả rằng chat DB là checkpoint.
Tool provider và SQLite không có transaction chung: crash trước khi API nhận/lưu
response có thể cần đối soát provider; đây không phải cam kết exactly-once giao dịch.

**Dữ liệu riêng tư:** DB lưu nguyên nội dung customer/staff để làm lịch sử hội thoại;
reply lưu bản khách đã thấy: tên/địa chỉ được khôi phục từ vault của phiên, còn SĐT,
STK và CCCD chỉ hiện tối đa bốn số cuối (`******5678`). Các token còn lại được
khôi phục từ mapping; token không tồn tại hiển thị `[thông tin đã ẩn]`, không đoán.
Producer chịu trách nhiệm brief an toàn PII trước khi đưa vào state; backend không
tự tạo/sửa nội dung brief. Brief chỉ trả ở API staff context/case, không trả trong
public conversation hoặc SSE event.
Không trả raw graph state, vault hay raw tool result cho client chat. Bảo vệ file
SQLite; chưa có auth, mã hóa DB hoặc retention. Frontend Streamlit đã nối các API chat vận hành bên dưới.

Output rendering chạy local trong `guardrails/pii.py`, không gọi/import helper BTC
hoặc thêm model/MCP call. Model và checkpoint/replay vẫn giữ token; chỉ response cho
khách được khôi phục. Replay render lại từ bản nội bộ đã mask; đổi người/định danh
loại mapping cũ trước khi phát phản hồi. Đây không phải mã hóa hoặc xác thực danh tính.
Runner eval mask lại `agent_text` bằng vault của runtime trước khi ghi trace và
sidecar; annotations lấy bằng chứng từ đúng bản log đó. Frontend chỉ format dữ liệu
backend và escape HTML, không token hóa, resolve hoặc mask PII. API chat bảo vệ tin
khách/nhân viên, preview, brief và memory bằng `guardrails/output.py::render_chat_payload`
cho cả JSON/SSE; giữ nguyên reply agent đã render và không sửa storage nghiệp vụ.
Luồng upload audio và hypotheses ASR không chuyển sang cơ chế khôi phục cho khách này.

Kiểm chứng customer-output: **141 regression tests PASS** trên privacy display,
runtime/replay/identity, perception, tool/result boundaries, frontend state và eval
trace. Smoke real-model qua HTTP + browser đã thấy tên/địa chỉ thật và SĐT/STK/CCCD
chỉ còn bốn số cuối; UI khớp reply backend. Smoke runner riêng xác nhận model input,
checkpoint và trace/sidecar không chứa các PII gốc của mẫu; validator BTC pass và
guardrail violations bằng 0. Đây là bằng chứng theo mẫu, không bảo đảm nhận diện
mọi PII tự do hoặc hoàn thành toàn bộ quyền xóa dữ liệu M2.
Cutover loại bỏ mask còn sót ở frontend: **39 tests PASS** cho API chat, frontend
state, PII display và customer reply. Smoke trên API/SQLite/Streamlit thật với
message seed xác nhận HTTP/SSE/UI khớp nhau, tin khách/brief được che tại backend,
reply agent giữ nguyên và HTML không được thực thi.

Kiểm chứng cutover state: các nhóm API/chat/store/memory, harness/orchestration,
tool loop và eval boundary/trace đã chạy; lỗi receipt và projection memory phát
hiện trong lượt đầu đã được sửa, các test lỗi đã chạy lại và PASS. Smoke HTTP/SSE
thật dùng SQLite, AgentRuntime và CRM MCP, model theo kịch bản; **đầu vào producer
là fixture công bố state**, không phải tính năng tự sinh brief trong agent.
Đã quan sát queue → giữ tin chờ → accept → cập nhật owner/status/assignment RAM →
chat customer–sale; giám sát/last message, context/memory đúng khách, SSE live và
replay, restart giữ lịch sử/brief/assignment/memory và đóng phiên chặn tin mới.


#### `POST /agent/message`

Lưu ví dụ sau thành `request.json`; `session_id`/`turn_id` là ID opaque, không dùng
SĐT/email/CCCD làm ID. `identifiers` chỉ nhận `phone`, `fb_id`, `zalo_id`, có thể `{}`.

```json
{
  "session_id": "demo-web-01",
  "turn_id": "turn-01",
  "message": "Tôi muốn tìm máy lọc không khí dưới 5 triệu.",
  "channel": "web_chat",
  "call_date": "2026-10-15",
  "identifiers": {}
}
```

```powershell
curl.exe -X POST http://127.0.0.1:8000/agent/message -H "Content-Type: application/json" --data-binary "@request.json"
```

Response dùng `AgentResponse`, ví dụ shape (nội dung reply do harness/model thực tạo):

```json
{
  "session_id": "demo-web-01",
  "turn_id": "turn-01",
  "status": "completed",
  "reply": "Dạ, anh/chị muốn tư vấn cho phòng diện tích bao nhiêu ạ?",
  "identity_status": "unresolved",
  "stop_reason": "final",
  "tool_calls": [],
  "error": null
}
```

Tiếp tục phiên: giữ `session_id`, dùng `turn_id` mới. Retry/replay: gửi lại đúng
payload với cùng `session_id`/`turn_id`; runtime trả kết quả đã chốt, không gọi lại
agent. Cùng ID nhưng payload khác trả `409`. Request cùng session đang chạy chờ
per-session lock. Staff-owned trả `200` với `status=staff_owned`, `reply=null`,
không chạy LLM hoặc replay reply AI cũ. Client không được gửi owner, customer_ref,
identity/state, private visibility, tool result hay guard decision.

#### `POST /perception/audio` — recording offline, không chạy sales graph

Cài dependency và tải model trước khi chạy upload:

```powershell
uv sync --locked --extra audio --extra audio-diarization
uv run --no-sync python scripts/download_diarization_models.py --backend sherpa-onnx
# Chuẩn bị Whisper small khi có mạng; có thể dùng API_ASR_MODEL trỏ weights local:
uv run --no-sync python -c "from faster_whisper import WhisperModel; WhisperModel('small', device='cpu', compute_type='int8')"
```

Model diarization nằm ở `models/diarization/sherpa-onnx`, không tải ngầm trong server.
Backend mặc định là sherpa-onnx CPU; chọn `API_DIARIZATION_BACKEND=pyannote` nếu
muốn dùng pyannote.audio 3.x với model `speaker-diarization-3.1`. Nhánh này cần
extra `audio-pyannote` và script tải `--backend pyannote`, dùng biến môi trường
`HF_TOKEN` có quyền model 3.1, `segmentation-3.0` và embedding phụ thuộc.
Không commit token hoặc weights. Có thể đổi `API_DIARIZATION_MODEL_DIR`,
`API_DIARIZATION_DEVICE`, `API_DIARIZATION_NUM_THREADS`; chỉ đặt
`API_DIARIZATION_NUM_SPEAKERS` khi biết chắc số người nói.

Whisper `small` chạy local qua faster-whisper; PyAV decode/resample 16 kHz.
VAD lọc vùng không có tiếng nói, còn diarization phân nhóm giọng nói.
Word timestamps được căn chỉnh với khoảng speaker rồi gộp thành turn.
Speaker ID không chứng minh vai trò khách/nhân viên; không rõ thì giữ `unknown`.
ASR và diarization nạp model lazy, tái sử dụng; LLM dùng gateway/config hiện có.

Debug raw ASR: chạy `uv run --extra audio python src/ecommerce_callcenter_agent/audio/recognition.py`
để chọn ngẫu nhiên 3 file trong `dataset/generated/audio` và ghi text Whisper nguyên
bản vào `asr_samples.txt` ở root (ghi đè mỗi lần chạy, không ITN/normalize hay gọi LLM).

Hậu xử lý audio dùng `ProductNameCorrector` từ `audio/corrections.py` với
`configs/asr_product_patterns.json`: mỗi tên sản phẩm canonical ánh xạ tới đúng
một regex phát âm, không danh mục CSV hay fuzzy matching. Regex biểu diễn biến thể
phonetic/khoảng trắng ở cấp ký tự và khớp transcript nguyên bản; không liệt kê
các cụm sai hoàn chỉnh. Cùng pipeline correction được dùng bởi API và runner eval.
Ví dụ rule `"Xiaomi": "[xs][hi]?a[ou]?\\s*m[iy]"` ghép các biến đổi âm/chữ
và khoảng trắng trong một pattern; không cần thêm từng chuỗi sai làm key.
Tiếp theo nhánh hệ thống bảo vệ PII rồi chạy ITN
tiền/SĐT/ngày hẹn trong `perception/audio_text.py` trước Perceive/extract.
Nhánh chấm WER/CER lấy text **sau bước 1, trước bước 2**: số, ngày, khoảng số
và chữ cái trong mã được đọc thành chữ bởi `evaluation/asr_normalize.py`,
cùng rule với reference. `AX40` → `a ích bốn mươi`, `H13` → `hát mười ba`,
`SKU-AP-X` → `ét ca u a pê ích`; không đánh vần toàn bộ tên sản phẩm.
Không đổi “ngày mai” thành ngày lịch, không thêm “đồng” vào text chấm.
Chat vẫn qua normalize và Perceive trước graph, không chạy ASR: mỗi run extract
lượt khách hiện tại với tối đa **3 turn trước** từ state, gồm lời khách/agent và
giữ ID nguồn; loại private/tool messages. `perceive_only=True` vẫn stateless.
Upload gọi `prepare_recording`: tối đa `API_EXTRACTION_BATCH_SIZE` turn mỗi request
LLM (mặc định 12), có 3 turn trước làm context ở ranh giới batch. Entity từng turn
và aggregate được giữ riêng, không gọi LLM lần nữa chỉ để gộp.
Cả hai nhánh kiểm tra bằng chứng/nguồn, tiền và các định danh quan trọng sau extract;
giá quan sát không thay thế giá có thẩm quyền từ commerce tool.
Upload không gọi `AgentRuntime.run`, sales graph, CRM/commerce hay memory.
Chưa triển khai realtime voice hoặc import memory từ recording.

Multipart có đúng `file` và `metadata` JSON string, không nhận server path.
Metadata là recording, **không phải session/turn tương tác**:

```json
{"recording_id":"audio-demo-01","channel":"hotline","call_date":"2026-10-15"}
```

```powershell
curl.exe -X POST http://127.0.0.1:8000/perception/audio -F "file=@sample.wav" -F "metadata=<metadata.json"
```

HTTP 200 trả `AudioResponse`: `recording_id`, `status`, `text` (PII-safe),
`normalized_text`, `perception` tổng hợp, `segments`, `turns`, `asr` và `timing`.
Mỗi turn có `turn_id`, `start/end`, `speaker_id`, `role`, `text`,
`normalized_text`, `perception` (intent/entities/evidence/uncertainties).
Timing có thời gian diarization/căn chỉnh riêng. `text` là raw ASR đã bảo vệ PII
để debug; model trích evidence từ từng turn đã bảo vệ PII, không từ đáp án.

Smoke diarization trên WAV tổng hợp `S065-1` (21,34 giây): HTTP 200, hai speaker,
hai turn; vai trò đều `unknown` đúng với nguồn mono chưa có mapping.
Một lần chạy CPU quan sát ASR 11,61 giây, diarization 5,33 giây, cả pipeline
24,61 giây (gồm LLM); không phải benchmark chất lượng hoặc p95.
UI tab **Lượt thoại** đã được kiểm tra bằng upload thật.
Nhánh pyannote đã có setup checkpoint local và kiểm tra đường dẫn setup;
chưa chạy inference model gated vì môi trường kiểm chứng không có `HF_TOKEN`.

WAV đã smoke thực tế; định dạng khác phải decode thành công qua PyAV, không tin
đuôi file hoặc Content-Type. Không bảo đảm mọi codec/container đều được hỗ trợ.

Caller Python được cấp quyền có thể dùng cùng pipeline:

```python
from ecommerce_callcenter_agent.audio.contracts import AudioMetadata
from ecommerce_callcenter_agent.audio.pipeline import AudioPipeline
from ecommerce_callcenter_agent.audio.recognition import LocalRecognizer
from ecommerce_callcenter_agent.llm.client import LLMClient

# Trong async function; credentials LLM đã nạp vào environment.
recognizer = LocalRecognizer(model="small", device="cpu", compute_type="int8")
pipeline = AudioPipeline(recognizer, client=LLMClient(), model="fast")
try:
    with open("sample.wav", "rb") as audio:
        result = await pipeline.process(audio, AudioMetadata(
            recording_id="sample-01", channel="hotline", call_date="2026-10-15"))
    safe_response = result.response.model_dump(mode="json")
    trusted_hypothesis = result.hypothesis.model_dump(mode="json")
finally:
    recognizer.close()
```

`hypothesis` có `text` raw/spoken và `entities` canonical; chứa PII được resolve
local, **không đưa lên HTTP/log/UI**. Nhiều giá trị khác nhau giữ thành list theo
thứ tự extraction; không có labels/reference trong predictor. Đây là contract
để runner tương lai nhận và xuất file; pipeline chưa tự ghi hypotheses hay chấm
điểm. Runner phải thống nhất cách biểu diễn số cho WER/CER theo BTC.

Giới hạn mặc định: file 10 MiB, tổng multipart 10 MiB + 64 KiB, decoded audio
30 phút. Filename không dùng tạo đường dẫn; upload tạm được đóng cả khi lỗi.
`422 invalid_audio/no_speech`, `413 audio_too_long/upload_too_large`,
`503 asr_unavailable`, `502 audio_processing_failed`, `504 audio_timeout`.
Timeout không thể cưỡng bức dừng native inference: phải chờ worker hoàn tất trước
khi đóng file, nên phản hồi timeout có thể muộn hơn ngân sách cấu hình.

ITN hệ thống nhận `4,89 triệu`, `4 triệu 890.000`, `bốn triệu tám trăm chín mươi`
→ `4890000 đồng`; `hai trăm bốn chín k` → `249000 đồng`. Dạng thiếu căn cứ như
`cao hơn 310`, `4 triệu 890`, `hai triệu năm trăm` giữ nguyên. SĐT đọc từng chữ số,
số viết tách nhóm và tiền tố `+84` được đồng nhất trước khi bảo vệ PII. Ngày hẹn
tương đối dùng `call_date`; ngày không hợp lệ, tên người Mai và giờ thiếu AM/PM
không bị tự suy diễn. Patterns chỉ chứa tên/mẫu phát âm, không giá, stock, ground truth hoặc danh sách
lỗi theo ID audio. Đổi `API_ASR_CORRECTIONS_PATH` rồi restart API; eval dùng cùng
cấu hình. Rule chỉ sửa những span được hỗ trợ; không khôi phục mọi từ Whisper nghe
sai hoặc thông tin bị mất.

Runner: `scripts/run_asr_eval.py`; [lệnh chạy và artifact](docs/run-eval.md#5-eval-asr-offline-audio--hypotheses--điểm).
Raw ASR là baseline/debug; text chấm chính lấy sau sửa tên/mã sản phẩm,
**không lấy bản ITN nghiệp vụ**. Nếu perception lỗi, runner vẫn giữ raw và text
sau bước 1 để WER không thành lỗi xóa toàn bộ lời nói; run vẫn failed và entities
rỗng. Không tuyên bố parser bao phủ mọi PII.

Chưa có API resume từ perception thành agent. Không gửi token trong kết quả
perceive-only độc lập sang session khác để mong khôi phục PII: vault đánh giá là tạm.
Client muốn chạy agent hiện gửi một request text mới hợp lệ vào `/agent/message`;
không đưa raw ASR transcript chưa bảo vệ lên frontend hoặc giả transcript cho luồng này.

#### HTTP errors và quyền riêng tư

| HTTP | Body / ý nghĩa |
|---|---|
| `200` | AgentResponse `completed/staff_owned`, hoặc AudioResponse `completed`; không chứng minh tạo đơn thành công |
| `409` | AgentResponse `failed`, `error.code=turn_conflict` |
| `413` | ErrorResponse `request_too_large`, `upload_too_large` hoặc `audio_too_long` |
| `422` | ErrorResponse `validation_error`, `invalid_audio` hoặc `no_speech`; không echo PII |
| `502` | AgentResponse `failed/execution_error`, hoặc ErrorResponse `backend_error/audio_processing_failed` |
| `503` | ErrorResponse `backend_unavailable`, `audio_pipeline_unavailable` hoặc `asr_unavailable` |
| `504` | AgentResponse `failed/turn_timeout`, hoặc ErrorResponse `backend_timeout/audio_timeout` |
| `500` | ErrorResponse `internal_error` cho lỗi HTTP nội bộ |

ErrorResponse có shape `{"error":{"code":"validation_error","message":"Yêu cầu không hợp lệ."}}`.
Các trường nullable của AgentResponse được giữ; không đổi lỗi thành reply thành công.
ASGI access log bị tắt để không ghi URL/query do client kiểm soát; API boundary tắt
LangSmith tracing và provider debug log, kể cả `.env` bật tracing cho CLI.
Response có `Cache-Control: no-store`. Không trả token map, raw CRM, graph state,
audio bytes hoặc provider diagnostics. PII recognition vẫn có giới hạn regex của
runtime hiện có; API không tuyên bố nhận diện được mọi tên/địa chỉ tự do.

Kiểm chứng HTTP: `uv run python -m unittest tests.test_api_message tests.test_api_settings -q`.
Smoke đã chạy server bằng module chính qua HTTP thật, LLMClient/Router gọi provider
local theo kịch bản, commerce MCP và harness/respond thật: message/history/replay,
conflict `409`, inventory theo call_date và metadata `422`. Upload đã smoke riêng
với Whisper small CPU INT8 + LLM thật trên `S001-1.wav` (107,83 giây): HTTP 200,
budget 5.000.000 VND; file corrupt và PCM im lặng trả 422. UI `/ghi-am` cũng đã
upload recording thật và hiển thị transcript/kết quả; không coi smoke là benchmark corpus.
Smoke lỗi provider cũng đã chạy qua server thật: provider trả diagnostics chứa
sentinel/SĐT, API trả `502 execution_error`; response và server logs không chứa
sentinel/SĐT, kể cả khi cấu hình bật LangSmith tracing. Đây là kiểm chứng theo mẫu,
không phải bảo đảm phát hiện mọi PII tự do.
Regression API/settings và các nhóm perception/harness/identity/tool-loop/result-guard/
CLI/LLM đã chạy **88 tests PASS**:

```powershell
uv run python -X utf8 -m unittest tests.test_api_message tests.test_api_settings tests.test_perception tests.test_harness tests.test_identity_integration tests.test_agent_loop tests.test_result_guard tests.test_cli tests.test_llm -q
```


### Streamlit — workspace AI telesale

UI chỉ là HTTP client: không tạo AgentRuntime/LLM/MCP/ASR, không đọc DB trực tiếp
và không sửa logic agent/eval. Đã thay luồng case/mock cũ bằng chat API vận hành;
không còn mode preview hoặc trạng thái bàn giao chỉ tồn tại trong trình duyệt.

Cấu hình `.env` từ root:

```dotenv
API_CHAT_DB=data/chat.sqlite3
API_MEMORY_DB=data/memory.sqlite3
UI_API_BASE_URL=http://127.0.0.1:8000
API_AUDIO_TIMEOUT=600
UI_API_TIMEOUT=660
```

`API_MEMORY_DB` tùy chọn; không bật thì UI nói rõ memory đang tắt, không điền hồ sơ mẫu.

`UI_API_TIMEOUT` là thời gian HTTP client phía Streamlit chờ backend, độc lập với
`API_AUDIO_TIMEOUT`. Khi xử lý audio lâu, đặt UI lớn hơn backend (ví dụ 660/600
giây) để còn nhận lỗi/kết quả backend; client không tự cắt cấu hình ở 300 giây.
Giá trị hữu hạn dương được áp dụng trực tiếp. Sau khi sửa `.env`, dừng và khởi động
lại cả backend lẫn Streamlit: `load_dotenv(override=False)` không ghi đè environment
đã có trong process. Native inference có thể kết thúc muộn hơn ngân sách backend
như giới hạn đã nêu ở phần audio.
Chạy hai terminal:

```powershell
# Terminal 1 — backend
uv run python -m ecommerce_callcenter_agent.main

# Terminal 2 — frontend
uv run streamlit run apps/streamlit_app.py
```

| Đường dẫn UI mặc định | Vai trò |
|---|---|
| `http://localhost:8501/` | Workspace telesale: giám sát agent, hàng chờ, phiên của tôi, chat và context |
| `http://localhost:8501/khach-hang` | Trang mô phỏng khách riêng; không có menu nhân viên, brief nội bộ hoặc bộ nhớ |
| `http://localhost:8501/hieu-qua` | Vận hành thực, báo cáo BTC đã chấm, mô hình tác động kinh doanh và hướng dẫn demo |
| `http://localhost:8501/ghi-am` | Upload offline → ASR local → preparation/extraction → kết quả PII-safe; không chạy sales graph/voice realtime |

#### Workspace nội bộ

- Ba vùng trên desktop: inbox / hội thoại / ngữ cảnh. Mobile xếp dọc, ưu tiên
  hội thoại đang chọn; tablet chuyển context xuống dưới, không ép ba cột hẹp.
- Lọc Tất cả, AI đang tư vấn, Chờ tiếp nhận, Của tôi, Đã kết thúc; tìm trong
  danh sách đã tải, tải thêm theo cursor. Không coi số phiên đã tải là toàn DB.
- Mở phiên agent chỉ quan sát. Khi backend có case queued/unknown, đọc brief rồi
  **Nhận phiên** qua API thật; unknown được phân biệt với ticket đã xác nhận.
- Chỉ đúng nhân viên đã nhận mới có ô gửi. Tin staff và customer ở cùng
  conversation ID; đóng phiên cần xác nhận và gọi backend, không tự bật lại AI.
- Context gồm brief đã công bố, profile có hiệu lực/cần xác nhận/đã phủ nhận,
  nguồn, episode và báo giá lịch sử. Giá lịch sử không được trình bày thành giá
  hiện hành; usable không tự đồng nghĩa khách đã xác nhận.
- Mã sale trong popover là attribution, không phải đăng nhập. Chưa có auth;
  dùng local/mạng tin cậy, không mở API hoặc UI này công khai.

#### Trang khách riêng

- Tạo conversation thật qua API với Web chat/Facebook/Zalo, identity hint tùy chọn
  và ngày demo. Contact chỉ dùng các field backend hỗ trợ, không đưa lên URL.
- Có thể mở trang khách ở cửa sổ khác với workspace. Không phụ thuộc cùng
  Streamlit session state: hai vai đọc/lưu qua backend và nhìn cùng lịch sử.
- URL chỉ giữ UUID conversation để reload lại đúng phiên; không chứa SĐT/email.
  Tạo cuộc trò chuyện mới kết thúc phiên cũ qua API rồi mới bỏ lựa chọn local;
  không xóa lịch sử đã lưu trong DB hoặc tự mang contact sang phiên mới.
- Khách vẫn gửi được khi chờ hoặc sau khi sale nhận. Phân biệt AI/nhân viên bằng
  nhãn và màu; chỉ nói đã tiếp nhận sau trạng thái backend xác nhận.
- Không có nút tạo handoff giả hoặc tab cuộc gọi chưa có backend. Gợi ý nội dung
  chỉ điền bản nháp; chỉ gửi khi người dùng bấm Gửi.

#### Đồng bộ, retry và quyền riêng tư

UI dùng `st.fragment` polling GET mỗi 3 giây cho inbox/hội thoại/context; số
vận hành cập nhật 5 giây. Không mở SSE vô hạn trong Streamlit và không cần thêm
WebSocket backend. Độ trễ hiển thị có thể thêm một chu kỳ polling; không phải TTFT
của agent hoặc số đo latency BTC.

Chỉ hành động người dùng mới POST. Payload và client_message_id được giữ khi
timeout/processing để kiểm tra lại cùng tin; không tự tạo UUID mới hoặc chạy lại
giao dịch trong poll. Lỗi có receipt đã chốt được phân biệt với mất kết nối.
Tin đã tải giữ lại khi mạng lỗi, không thay bằng fixture. Chuyển phiên không giữ
context của khách cũ. Nội dung render được escape/bảo vệ PII; không đưa vault,
graph state, raw tool trace hoặc provider diagnostics vào UI.

#### Bằng chứng và tác động kinh doanh

- Vận hành hiển thị trạng thái từ tối đa 100 phiên mới nhất trong lần lấy dữ liệu;
  nói rõ phạm vi quan sát. Phiên đóng không được suy ra là đơn đã chốt.
- Upload `report-btc.json` do `evals/reference_eval.py` sinh (tối đa 2 MiB).
  UI chỉ whitelist số đo RQR/CCR/TSR/HR và số lượt, không chấm lại, không render
  raw examples và không tự điền baseline/giá trị bị thiếu.
- Mô hình năng lực phục vụ có đầu vào giả định: lưu lượng, thời gian xử lý,
  tỷ lệ AI tự xử lý, giá trị giờ công và chi phí AI. Có công thức và độ nhạy;
  giữ cả kết quả âm. Đây là giá trị năng lực, không cam kết giảm lương/tăng doanh thu.
- Trang demo hướng dẫn hai lần liên hệ, tiếp nối memory, bàn giao có brief và
  đối chiếu baseline. Không lấy expected outcome/ground truth đưa cho model.

**Ranh giới:** UI không tạo brief hoặc công bố handoff state thay agent. Producer
do người triển khai agent cung cấp vẫn cần nối vào contract ở mục Chat vận hành.
Nếu chưa có producer, gọi tool BTC không tự tạo hàng chờ backend/UI. Hồ sơ chỉ
hiện sau khi backend thực sự resolve đúng khách; không giả Call Brief trước nhận diện.
Không có outcome/feedback CRM hoặc doanh thu thực tế được lưu bởi UI này.

**Kiểm chứng:** 10 regression state/client/ước lượng/report PASS. Browser thật đã
chạy hai vai: tạo phiên, tin tiếng Việt, giám sát AI, giữ tin chờ không thêm lời AI,
nhận phiên, gửi staff sang khách, xem memory, đóng phiên và chặn ô gửi khách;
nạp report BTC thực và thử ước lượng âm. Đã quan sát desktop 1440, mobile 375 và
landscape 812, sửa lỗi cột mobile. Smoke dùng runtime/SQLite/CRM thật, model kịch
bản và **fixture công bố state handoff tại boundary**; không phải producer agent
đã được triển khai hoặc đánh giá chất lượng hội thoại với live LLM.

### CLI harness — Perception và Identity

Chạy từ thư mục gốc sau khi cấu hình các key trong `.env`:

```powershell
uv sync --locked
uv run python -X utf8 -m ecommerce_callcenter_agent.agent.cli
```
Khi mở CLI, chọn **1: SĐT**, **2: Facebook ID** hoặc **3: Zalo ID**, rồi nhập định danh
của khách thử nghiệm từ `dataset/btc/catalog/crm_seed.json`. Ô nhập ẩn giá trị khi chạy
trong terminal; không nhập định danh thật. Định danh trống bị yêu cầu nhập lại,
`/back` tại ô giá trị chọn lại loại và `/quit` thoát.

- Mỗi phiên giữ context riêng trong runtime. Tạo phiên mới hỏi định danh mới; chọn lại phiên cũ tiếp tục context hiện tại, không áp lại định danh khởi tạo.
- CLI chỉ truyền định danh nhập lúc mở phiên qua `AgentRequest.identifiers` ở request đầu tiên được runtime xử lý, không ghép vào message hoặc gửi lại mỗi lượt. Khi khách nói “tôi là người khác”, identity cũ được gỡ và không tự phục hồi ở lượt sau; agent có thể hỏi định danh mới trong hội thoại.
- Kênh mô phỏng vẫn giữ theo phiên: SĐT → `hotline`, Facebook → `chat_fanpage`, Zalo → `zalo_oa`.
Mỗi lượt hiện `Identity` và tên tool bán hàng thực sự đã gọi; không in raw CRM/định danh.
CRM lookup resolve ngay khi có duy nhất một khách; identifier dùng chung giữ trạng thái
`ambiguous` cùng các kết quả đã mask để planner hỏi làm rõ. Identity là tra cứu CRM, không phải
xác thực production.

Smoke CLI thực tế với model/CRM MCP thật: nhập SĐT dùng chung từ fixture → `ambiguous`
→ hỏi SKU-AP-X → model gọi catalog/inventory/pricing và trả kết quả; không lộ định danh
trong stdout/stderr. Regression kiểm cả ba loại định danh và quay lại phiên cũ.

Kiểm chứng CLI sau cập nhật harness: **39 tests PASS** (CLI, harness, identity integration, orchestration). Smoke chạy Prompt thật qua stdin với CRM/catalog MCP thật và model theo kịch bản: Facebook ID fixture → resolved → catalog search → đổi người → unresolved ở hai lượt liên tiếp, không in raw identifier và thoát mã 0. Startup lỗi cấu hình được báo an toàn; MCP đã mở được đóng nếu khởi tạo runtime thất bại.


CLI chờ tối đa **45 giây/lượt** cho perception, identity và các vòng model/tool. Có thể
đổi bằng `--turn-timeout 60`. Đây là cấu hình thử tương tác, không chứng nhận đạt
latency M1; `AgentRuntime` vẫn mặc định 8 giây nếu caller không truyền cấu hình.
Khi hết hạn, CLI hiện mã `turn_timeout` thay vì gộp vào lỗi thực thi chung.
`/quit` và `/back` cũng hoạt động tại ô nhập tên phiên.

Các slash command trong ô chat chỉ đọc dữ liệu của **phiên đang chọn**, không tạo
turn, không gọi model, không ghi vào conversation và không tiêu thụ định danh khởi tạo:

| Lệnh | Dữ liệu hiển thị |
|---|---|
| `/help` hoặc `/?` | Danh sách lệnh |
| `/state` | Toàn bộ checkpoint hiện tại, gồm messages, perception, identity, working slots, orchestration và replay results |
| `/state <field>` | Một field top-level, ví dụ `/state working_slots`, `/state confirmed_slots`, `/state retrieval_context`, `/state orchestration` |
| `/working` | Projection working memory mà model được thấy; không phải toàn bộ state |
| `/memory` | `retrieved_snapshot` đã load vào state và `stored` đang đọc từ SQLite: profile, tối đa 3 episode gần nhất, tối đa 2 journey đang mở, lịch sử giá |
| `/tools` | Trace tool của lượt gần nhất; lịch sử tool message đầy đủ nằm trong `/state messages` |

Trước lượt đầu chưa có checkpoint nên lệnh xem dữ liệu sẽ báo chưa có state.
Lệnh `/...` không tồn tại được báo tại CLI, không gửi sang agent. JSON được wrap để
không mất nội dung dài ở terminal hẹp. Đây là snapshot **sau lượt xử lý**, không phải
stream thay đổi sau từng node; host context, kết nối và raw PII vault không được dump.
Chỉ dùng dữ liệu fixture, không chia sẻ output debug có thông tin riêng của khách.

Mặc định CLI không bật memory dài hạn. Bật SQLite bằng:

```powershell
uv run python -X utf8 -m ecommerce_callcenter_agent.agent.cli --memory-db .local/agent_cli.sqlite3
```

CLI migrate DB rồi inject `MemoryServices` vào runtime; kết nối được đóng khi thoát.
`/memory` chỉ đọc store khi identity đã `resolved`, không đọc ký ức của các ứng viên
ambiguous. `retrieved_snapshot` có thể khác `stored` ngay sau lượt vừa ghi memory:
snapshot được đọc trước câu trả lời, còn memory ghi sau khi câu trả lời qua kiểm tra.
UUID của turn là ID opaque, không được chuyển thành số thứ tự BTC; các nhãn số
như `turn7` vẫn có ordinal.

Checkpoint hội thoại vẫn ở RAM; file memory không khôi phục checkpoint khi restart.
Khi dùng lại một file DB cho cuộc gọi mới, chọn tên phiên mới để không tái sử dụng
episode của phiên cũ. CLI này chưa tự đóng/tóm tắt episode khi `/quit`; dùng
`scripts/chat_memory.py` nếu cần workflow `/close` và `/newcall`.

Graph dùng owner gate, perception, working, summary, orchestrator, identity/retrieval, control dispatch, commerce tool/quote/observe và respond. Identity lookup đọc CRM seed. Khi có `--memory-db`, retrieval đọc profile/episodic/commerce memory; policy retrieval vẫn chưa có backend. Handoff dùng tool BTC `handoff_transfer`, không có node hoặc nhóm state riêng; ticket queued chưa phải nhân viên nhận phiên.
Orchestrator bind control tool `route_identity` cùng commerce tools. Mỗi batch phải là một control action duy nhất hoặc commerce calls, không trộn; dispatch kiểm tra rồi chuyển node. Control action được ghép capability result/ToolMessage để observe, không thực thi như commerce tool. Tối đa 4 vòng chung cho control/tool và 1 lần sửa validation; deadline runtime mặc định 8 giây. Runtime dùng `InMemorySaver`; memory được inject sẽ ghi qua `remember_turn` sau khi câu trả lời đã validate/mask, không qua model-visible memory write tools.
Các guard là logic tập trung ở runtime/harness boundary, không phải graph nodes và không thêm LLM call. Bốn guards: Input (request/admission, schema, dedup và PII), Action (common node-entry execution gate, owner/deadline cùng tool/control validation), Result (sanitize node messages/state patch trước checkpoint; sanitized tool-boundary trace để cancellation) và Output (runtime owner/epoch/version cùng final-text PII). Chi tiết điểm tích hợp và giới hạn hiện trạng tại [architecture](docs/architecture.md#3-ranh-giới-an-toàn-và-tính-nhất-quán). Identity vẫn là CRM lookup, không authentication; backend result schema validation thuộc MCP client. Chưa có universal patch schema, claim verification, moderation/classifier hay business writing guards mới.
Loop bookkeeping nằm trong `orchestration.tool_outcomes`, `tool_rounds`, `tool_repairs`, `stop_reason` và `identity_attempted_for_turn_id`; retrieval freshness/attempt metadata nằm trong `retrieval_context.status` (`policy_turn_id`, `episodic_scope`, `profile_turn_id`, `errors`). Đây là field lồng, không phải top-level AgentState fields. `tool_outcomes` được observe xử lý rồi xóa; proposal nằm trong `AIMessage.tool_calls`/`invalid_tool_calls`, lỗi trong `ToolMessage.status`.

Result Guard giữ nguyên metadata protocol (`tool_outcomes[].id/name`, `task.call_id/action`, message call IDs và tên tool trong trace); chỉ mask arguments/payload/trace args-result. Không miễn mask field `id` trong dữ liệu nghiệp vụ. Sau sửa lỗi correlation ID bị nhầm CCCD và lỗi tracing `set_owner` đọc state trước khi load: full suite **201 tests PASS**. Regression dùng ID cố định chứa 12 chữ số qua nhánh sửa arguments, commerce và control route. Smoke catalog MCP thật với model kiểm protocol theo kịch bản đã giữ khớp call/result IDs và vẫn mask PII; không dùng live LLM.

Kiểm chứng guard tập trung: `uv run python -X utf8 -m unittest discover -s tests -q` — **195 tests PASS**. Smoke với MCP thật/model theo kịch bản đã kiểm input và checkpoint/output được mask, chặn model gọi CRM trusted nhưng vẫn chạy inventory hợp lệ, giữ replay và loại draft đến muộn khi nhân viên nhận quyền. Không dùng live LLM trong smoke này; chưa kiểm claim nghiệp vụ đầy đủ.

Kiểm chứng sau tối giản: `uv run python -X utf8 -m unittest tests.test_orchestration tests.test_harness tests.test_identity_integration tests.test_agent_loop -q` — **37 tests PASS**. Smoke graph với model theo kịch bản đi qua retrieval và handoff, nhận hai kết quả `not_configured`/`ok=false`, vẫn trả response; owner giữ `agent`, không tạo ticket hay refresh dữ liệu.

Kiểm chứng harness trước khi tối giản capability: full suite 196 test PASS và focused 29 test PASS. Đây là mốc lịch sử của implementation có service hooks, không phải nghiệm thu retrieval/handoff hiện tại.

Các số liệu kiểm chứng dưới đây là báo cáo lịch sử, không phải kết quả kiểm tra migration state lần này.


Regression loop qua MCP thật, model theo kịch bản:

```powershell
uv run python -m unittest tests.test_agent_loop -v
```

Smoke model thật đã quan sát inventory + pricing trong cùng lượt, nhận hai ToolMessage
đúng pairing rồi trả tồn 40 chiếc và giá 4.890.000 VND cho SKU-AP-X ngày 2026-10-15;
kết quả tool được đối chiếu lại qua MCP. Đây không phải nghiệm thu toàn bộ #10 hoặc latency.
Smoke discovery động: server tạm công bố duy nhất một tool tồn kho có tên ngẫu nhiên
`stock_probe_<uuid>`; model thật tự gọi tool đó, nhận tồn 40 chiếc cho SKU-AP-X ngày
2026-10-15. Agent không cần sửa danh sách tên tool; kết quả được đối chiếu qua MCP thật.
Smoke tìm hàng theo nhu cầu rộng cũng gặp Perception trả entity sai contract
(money/qty không phải integer hoặc value null), nên dừng trước planner. Giữ nguyên
validation, không bỏ kiểm nguồn/schema để ép demo qua; đây là giới hạn upstream chưa sửa trong task loop.
Kiểm chứng sau tích hợp: `uv run python -X utf8 -m unittest discover -s tests -q`
chạy **188 test, tất cả thành công, không skip**; bao gồm 11 regression loop/discovery với MCP thật,
đã kiểm tool tên mới tự bind/thực thi, chặn trusted/unlabelled/unknown tool,
batch trộn call hợp lệ/sai JSON và lỗi không bị che bởi observation thành công cuối batch.

- `perception/perceive.py`: clean chat → structured extraction → validate
  PerceptionResult và kiểm `source_text/source_turn_id` theo nguồn gốc.
  Intent là chuỗi mở; các slot phổ biến dùng tên theo contract.
- `perception/pipeline.py::run_pipeline(messages, turn_id, call_date, *, client, model="fast")`
  chọn message hiện tại và context không private, rồi gọi logic perceive hiện có.
  Pipeline không phụ thuộc LangGraph Runtime; `identity_node(state)` vẫn là node graph.
- `await runtime.run(request, perceive_only=True)` trả `PerceptionResult`, không chạy
  agent graph/CRM/tools, không đọc/ghi checkpoint, replay hay memory của session.
  Mỗi request đánh giá độc lập, identifiers/message vẫn được mask trong vault tạm.
  Lỗi pipeline và timeout được raise cho caller; không tạo `AgentResponse` giả.
  Chạy mặc định trả `AgentResponse`, dùng lịch sử phiên và cùng deadline cho pipeline + graph.
  ASR upload chạy độc lập qua AudioPipeline; `scripts/run_asr_eval.py` xuất bản hậu xử lý để chấm và raw ASR làm baseline riêng.

  ```python
  perception = await runtime.run(request, perceive_only=True)
  print(perception.model_dump(mode="json"))
  response = await runtime.run(request)  # perceive → agent graph
  ```
- `identity/resolver.py`: gọi CRM qua `CommerceMCPClient` + `TrustedContext`;
  không tìm thấy, nhiều ứng viên và lỗi lookup được phân biệt. Một customer duy nhất
  resolve ngay. Raw identifiers/CRM records chỉ tồn tại trong vùng trusted; state giữ
  `identity.status`, `identity.customer_ref`, `identity.identifiers`,
  `identity.matches` và `identity.reason`, với identifiers/matches đã mask. Mỗi match
  có `customer_ref`, `identifiers` và `customer_data`; các khóa định danh là `*_ref`.
  Ambiguous matches sẵn có để planner hỏi làm rõ. `input_revision` và
  `checked_revision` theo dõi revision đầu vào lookup, không phải xác minh danh tính.
- Runtime giữ raw identifiers và cache lookup trong trusted per-session context. Nó token hóa
  PII trước model/checkpoint. Bộ lọc che SĐT/CCCD/email và tên/địa chỉ có nhãn; chưa nhận diện
  mọi loại PII tự do.
- Khi định danh đổi, gỡ private context, summary, slot, quote và message liên quan trước planner.
  Fact công khai được host đánh dấu `public:` hoặc message visibility `public` có thể giữ lại.
  Phân loại công khai/riêng là quyết định host, không lấy từ metadata tự khai của khách.
- `await runtime.set_owner(session_id, staff_id)` là đường takeover nội bộ.
  Nếu nhân viên đang phụ trách, lưu lượt cho nhân viên và không chạy model/node.
  Takeover giữa lượt chặn phản hồi AI cũ; không phải giao diện handoff hoàn chỉnh.

`AgentRuntime(client, model="fast", crm_client=crm, turn_timeout=8.0)` dùng
InMemorySaver theo `session_id`; checkpoint và metadata tin cậy mất khi restart.
Lock và owner gate chỉ bảo vệ một runtime/process, không hỗ trợ nhiều worker
hoặc exactly-once side effect. Deadline mặc định 8 giây là giới hạn thực thi,
chưa phải bằng chứng đạt latency p95.

`runtime.run(request)` nhận AgentRequest duy nhất; không có `trusted_evidence`. Mỗi lượt chỉ thêm
message mới. Request cùng turn ID/cùng payload trả kết quả đã chốt, kể cả lỗi; khác payload trả
`turn_conflict`. Owner/identity gate được kiểm trước khi replay phản hồi cũ. Thay định danh có
thể vô hiệu cache phản hồi của khách cũ. Lượt thử lại sau lỗi đã chốt cần turn ID mới.
Không tự phát lại tool ghi theo cơ chế này.

Smoke check CRM MCP thật và demo model thật (lệnh sau có gọi API tính phí):

```powershell
uv run python -X utf8 scripts/smoke_thao.py
uv run python -X utf8 scripts/smoke_thao.py --live-model
uv run python -m unittest tests.test_perception tests.test_identity tests.test_identity_integration -v
```

Smoke check chỉ in tên kiểm tra, trạng thái và số entity; định danh CRM lấy từ
fixture lúc chạy, không in ra. Live demo kiểm ngân sách, SKU/giá/tồn kho ở bước
hiểu câu hỏi, chào hỏi, nguồn của “mẫu đó”, và graph đổi người. Script này không phải
bộ nghiệm thu commerce loop hoặc toàn bộ #10.

Regression CLI: `uv run python -m unittest tests.test_cli tests.test_perception -v`.
Bao gồm UUID có đuôi toàn số không bị nhầm là CCCD trong metadata nguồn; dữ liệu
PII trong nội dung/entity vẫn bị kiểm. Giữ đúng nguồn của entity, không bỏ kiểm tra
nguồn để cho model output sai đi qua.

Mốc kiểm chứng perception/identity trước khi bổ sung loop (**historical**): **178 test, 1 skip,
không lỗi**. Live-model smoke đã qua model thật và CRM MCP thật, bao gồm graph đổi người.
Đây không phải chứng nhận hiệu năng, authentication production hoặc toàn bộ M1; regression
commerce loop nằm ở `tests/test_agent_loop.py`.

## Commerce MCP server — 10 tool nghiệp vụ BTC

`fastmcp==4.1.3` đã có trong dependency và lockfile. Báo cáo A1/A2/A3 trước khi nối
agent loop nằm tại [docs/COMMERCE_MCP_A1_A2_A3.md](docs/COMMERCE_MCP_A1_A2_A3.md);
các số liệu/blocker trong báo cáo đó là mốc lịch sử, không phải kết quả nghiệm thu #10 hiện tại.

`src/ecommerce_callcenter_agent/mcp_servers/commerce_server.py` bọc logic tham chiếu BTC
(`dataset/btc/eval/mock_tools.py`, không sửa dataset) và công bố 10 tool qua stdio:
CRM, catalog, inventory, pricing đơn vị/đơn hàng, order create/status/update, callback và handoff ticket.
Hợp đồng đầy đủ: [docs/tool_contract.md](docs/tool_contract.md).

### Cài dependency

Server/client dùng `fastmcp==4.1.3` đã pin; cài đúng môi trường dự án:

```bash
uv sync --locked
```

### Chạy server bằng tay

```bash
uv run --directory src python -m ecommerce_callcenter_agent.mcp_servers.commerce_server
```

Server nói JSON-RPC trên **stdout** và không in gì khác ra đó; log và banner của FastMCP đi
**stderr**. Biến môi trường:

| Biến | Mặc định | Tác dụng |
|---|---|---|
| `COMMERCE_MCP_LOG_LEVEL` | `INFO` | mức log ghi ra stderr |
| `BTC_MOCK_TOOLS_PATH` | `dataset/btc/eval/mock_tools.py` | đổi nơi nạp module tham chiếu BTC |

### Gọi từ code qua client dùng chung

Mọi thành phần gọi tool qua `tools/mcp_client.py`; **không** import `mock_tools` trong harness.
`configs/mcp.json` dùng placeholder `${PYTHON}`, được thay bằng `sys.executable`, nên server chạy
cùng môi trường với client và không cần `uv` trong PATH.

```python
import asyncio
from ecommerce_callcenter_agent.tools.mcp_client import CommerceMCPClient, TrustedContext

async def main():
    async with CommerceMCPClient.from_config("configs/mcp.json", "commerce") as client:
        # Danh sách cho model: tool CRM không xuất hiện ở đây.
        tools = await client.list_tools()

        result = await client.call_tool(
            "inventory_check", {"sku": "SKU-AP-X", "on": "2026-10-15"},
        )
        if result.ok:
            print(result.data)                 # {'sku': ..., 'in_stock': True, 'qty': 40}
            print(result.as_tool_call()["name"])  # 'inventory.check' -> ghi vào trace
        else:
            print(result.error.kind, result.error.message)

        # Tool trusted cần context do code host tạo, model không tạo được.
        crm = await client.call_tool(
            "crm_get_customer", {"phone": "0901234567"},
            trusted_context=TrustedContext("identity resolution"),
        )

asyncio.run(main())
```

`on` là **bắt buộc** trên `inventory_check`, `pricing_get_quote`, `order_create` và `order_update`.
Host luôn dùng `call_date` của request; thiếu `on` khi gọi trực tiếp thì bị từ chối.
Agent không tự truyền SĐT: host điền từ hồ sơ CRM đã resolve, kiểm tra đơn thuộc hồ sơ đó
hoặc receipt tạo đơn của phiên hiện tại, và khôi phục token địa chỉ ở ranh giới tool.
Trace/state vẫn che PII. `resolved` không phải xác thực bảo mật cho triển khai production.

`result.error.kind` có năm giá trị: `validation`, `business`, `transport`, `timeout`, `protocol`.
SKU không tồn tại là `business` — tool chạy thành công, nghiệp vụ trả lời không tìm thấy — chứ không
phải lỗi hệ thống. `timeout` nghĩa là **chưa biết** tool đã chạy xong hay chưa.

### Chạy test

```bash
uv run python -X utf8 -m unittest tests.test_commerce_mcp_server tests.test_commerce_mcp_client tests.test_commerce_mutations tests.test_commerce_host_boundary -v
```

Các suite kiểm tra MCP thật, gồm server chết giữa lượt gọi, tool quá deadline, mutation
và đường gọi từ graph; stateful mutation tests dùng transport in-memory riêng cho mỗi test.

Kiểm chứng cập nhật tool BTC: **114 test PASS** trong 10 suite commerce/graph/identity/eval
liên quan. Smoke model thật + MCP thật đã tra giá/tồn, tạo đơn, đọc lại đơn và xác nhận đúng
khách/ngày/địa chỉ trong backend, không có SĐT/địa chỉ thật trong tool trace.
Chưa chạy lại toàn bộ benchmark 404 turn sau cập nhật này.

### Lỗi thường gặp

| Hiện tượng | Nguyên nhân |
|---|---|
| `ModuleNotFoundError: fastmcp` | chưa chạy `uv sync --locked` hoặc dùng sai interpreter |
| `FileNotFoundError: BTC reference module not found` | chạy từ bản checkout thiếu `dataset/btc`; đặt `BTC_MOCK_TOOLS_PATH` |
| `error.code = trusted_tool_requires_context` | gọi `crm_get_customer` mà không có `TrustedContext` — đúng như thiết kế |
| `error.code = trusted_argument_requires_context` | truyền `customer_phone` từ phía model |
| `error.kind = validation`, message có `invalid_argument` | `on` không đúng dạng `YYYY-MM-DD` |

### Giới hạn mock commerce

Orders, callback, ticket và lịch sử dùng KM chỉ sống trong process BTC mock.
`handoff.transfer` tạo ticket `queued`, không kết nối nhân viên thật hoặc đổi owner của phiên.
`order.update(action=update_address)` không sửa địa chỉ trong đơn; wrapper giữ nguyên hành vi BTC.
Không tự retry mutation sau timeout vì chưa biết thao tác đã commit hay chưa.

## Tài liệu

- [C1, C2, C3 — Perception, Identity và tích hợp (#4, #6, #8)](docs/C1_C2_C3.md)
- [Stage map cho khách mua hàng và nhân viên tư vấn](docs/stage_map.md)
- [Contract các tool commerce MCP](docs/tool_contract.md)
- [Tổng hợp A1/A2/A3 commerce MCP: cách xây dựng, đánh giá và ràng buộc](docs/COMMERCE_MCP_A1_A2_A3.md)
- [Kiến trúc hệ thống](docs/architecture.md)
- [Workflow agent: planning và gọi tool](docs/workflow_agent.md)
- [Contract giao tiếp giữa các thành phần](docs/communication_contract.md)
- [Quyết định công nghệ](docs/technology_decisions.md)
- [Sinh dataset và các lệnh chạy](docs/dataset_generation.md)
- [Contract và quy trình chấm BTC](dataset/btc/README.md)
- [Cách đo latency](evals/huong-dan-do-latency.md)
- [Hướng dẫn đóng góp](CONTRIBUTING.md)

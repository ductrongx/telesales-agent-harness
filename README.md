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
- **RAG JSON + Linked BM25** — backend policy hiện có; Jina v3 Hybrid là lựa chọn CPU, BGE-M3 là tùy chọn; không dùng Chroma. [Tổng hợp RAG, kết quả và lệnh chạy](docs/rag-system-guide.md).
- **faster-whisper / Whisper small** — ASR local.
- **edge-tts** — sinh audio cho dataset.
- **FastAPI** — backend.
- **Streamlit** — giao diện chat, Call Brief và memory timeline.
- **Harness đánh giá của team và bộ chấm BTC** — baseline, trace và metrics.

Pipeline generation hiện dùng **OpenAI SDK**, **python-dotenv** và **tqdm**, đọc cấu hình từ `.env`; chưa chuyển sang LiteLLM hoặc `configs/model.yaml`.

## Cấu trúc dự án

```text
.
├── src/
│   └── ecommerce_callcenter_agent/
│       ├── main.py              # Entrypoint backend ASGI
│       ├── api/                 # FastAPI app, routes, HTTP adapters và lifespan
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
│   ├── genaration/              # Pipeline sinh dataset hiện tại
│   └── generated/               # Dataset tự sinh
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
| `API_AGENT_TIMEOUT` | `8` giây | Ngân sách perceive + agent graph; không phải kết quả đo p95 |
| `API_UPLOAD_MAX_BYTES` | `10485760` (10 MiB) | Giới hạn file upload đo từ dữ liệu thực |
| `API_JSON_MAX_BYTES` | `65536` (64 KiB) | Giới hạn JSON và phần dung lượng phụ cho multipart |
| `API_AUDIO_TIMEOUT` | `120` giây | Cấu hình dự kiến cho #14; chưa áp dụng inference vì ASR chưa được bàn giao |
| `API_CORS_ORIGINS` | rỗng | Origin frontend, phân tách bằng dấu phẩy, ví dụ `http://localhost:5173`; không wildcard/credentials |

Đường dẫn cấu hình tương đối được hiểu từ thư mục chạy (root repo theo lệnh trên).
Frontend khác origin cần cấu hình CORS; CORS **không phải authentication**.
Demo M1 chỉ một process/worker, dùng `InMemorySaver` và vault trong RAM:
không chia sẻ session giữa worker, restart mất session. API này chưa bổ sung
authentication production; không công bố trực tiếp cho client không đáng tin cậy.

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
đã nhận diện sau restart. **History/checkpoint, replay cache và vault vẫn ở RAM**,
không được khôi phục từ DB này. API chưa có endpoint đóng phiên; kết thúc một
HTTP request không tự gọi `close_session` hoặc chốt episode.

Kiểm chứng bật/tắt memory, recall sau app restart, đóng SQLite và lỗi migration:
`uv run python -X utf8 -m unittest tests.test_api_memory tests.test_api_settings tests.test_api_message -q`
— **20 tests PASS**. Smoke HTTP qua hai process backend kế tiếp dùng cùng DB đã
nạp lại `room_area_m2=37` vào prompt của lượt sau; dùng SQLite, CRM MCP và runtime
thật, LLM HTTP local theo kịch bản. Không tuyên bố session checkpoint bền qua restart.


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

#### `POST /perception/audio` — chưa sẵn sàng vì phụ thuộc #14

**Chưa có ASR local/ITN/contract audio từ #14 trong repo; hiện không bật định dạng
audio nào.** Endpoint công bố đúng trạng thái `503 audio_pipeline_unavailable`;
không trả transcript giả, không gọi `AgentRuntime.run`, orchestrator, CRM/tool hoặc
memory. Chưa nghiệm thu nhận dạng file hợp lệ/im lặng/hỏng, role mapping hoặc ASR timeout.
Không cần cài model ASR cho API hiện tại; hướng dẫn cài model/định dạng sẽ dựa trên
bàn giao #14, không dựng pipeline thứ hai trong API.

Multipart gồm đúng `file` và `metadata` (JSON string), không nhận server path.
Lưu `metadata.json` với `session_id`, `turn_id`, `channel`, `call_date`, ví dụ:

```json
{"session_id":"audio-demo-01","turn_id":"turn-01","channel":"hotline","call_date":"2026-10-15"}
```

```powershell
curl.exe -X POST http://127.0.0.1:8000/perception/audio -F "file=@sample.wav" -F "metadata=<metadata.json"
```

Response hiện tại:

```json
{"error":{"code":"audio_pipeline_unavailable","message":"Pipeline ASR/ITN #14 chưa được bàn giao; chưa hỗ trợ nhận dạng audio."}}
```

Giới hạn tổng multipart = upload limit + JSON limit; giới hạn file kiểm từ số byte
parser đã nhận, không tin filename, Content-Type hay Content-Length. Filename không
được dùng tạo đường dẫn. Upload tạm do multipart parser quản lý được đóng sau
request, kể cả lỗi; không tạo bản sao audio lưu lâu dài. Body bị hủy trước parse
không tạo file tạm. Chưa diễn giải/kiểm codec khi pipeline audio chưa khả dụng.

Chưa có API resume từ perception thành agent. Không gửi token trong kết quả
perceive-only độc lập sang session khác để mong khôi phục PII: vault đánh giá là tạm.
Client muốn chạy agent hiện gửi một request text mới hợp lệ vào `/agent/message`;
không đưa raw ASR transcript chưa bảo vệ lên frontend hoặc giả transcript cho luồng này.

#### HTTP errors và quyền riêng tư

| HTTP | Body / ý nghĩa |
|---|---|
| `200` | AgentResponse `completed` hoặc `staff_owned`; completed không chứng minh tạo đơn thành công |
| `409` | AgentResponse `failed`, `error.code=turn_conflict` |
| `413` | ErrorResponse `request_too_large` hoặc `upload_too_large` |
| `422` | ErrorResponse `validation_error`; không echo input, tên field lạ hoặc PII |
| `502` | AgentResponse `failed/execution_error`, hoặc ErrorResponse `backend_error` nếu chưa có runtime response |
| `503` | ErrorResponse `backend_unavailable` hoặc `audio_pipeline_unavailable` |
| `504` | AgentResponse `failed/turn_timeout`, hoặc ErrorResponse `backend_timeout` |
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
conflict `409`, inventory theo call_date, metadata `422`, audio unavailable `503`.
Không dùng live LLM trong smoke này; chưa chạy ASR thật vì thiếu #14.
Smoke lỗi provider cũng đã chạy qua server thật: provider trả diagnostics chứa
sentinel/SĐT, API trả `502 execution_error`; response và server logs không chứa
sentinel/SĐT, kể cả khi cấu hình bật LangSmith tracing. Đây là kiểm chứng theo mẫu,
không phải bảo đảm phát hiện mọi PII tự do.
Regression API/settings và các nhóm perception/harness/identity/tool-loop/result-guard/
CLI/LLM đã chạy **88 tests PASS**:

```powershell
uv run python -X utf8 -m unittest tests.test_api_message tests.test_api_settings tests.test_perception tests.test_harness tests.test_identity_integration tests.test_agent_loop tests.test_result_guard tests.test_cli tests.test_llm -q
```


### Streamlit — giao diện sản phẩm

Chạy từ thư mục gốc:

```powershell
uv sync --locked
uv run streamlit run apps/streamlit_app.py
```

Mở `http://localhost:8501`. UI chỉ là HTTP client: không import AgentRuntime,
không tạo LLM/MCP/ASR client và không mở DB riêng. Bố cục sản phẩm đã tách:

| Khu vực | Hành vi |
|---|---|
| **Khách hàng** | Màn chat tập trung; gửi tới `POST /agent/message`, hiển thị đúng completed/failed/staff_owned và giữ retry cùng turn |
| **Workspace nhân viên / Telesale** | Khung nội bộ ba vùng: danh sách tình huống, Call Brief + hội thoại, hồ sơ/lịch sử/việc còn chờ |
| **Ghi âm** | Upload multipart tới `POST /perception/audio`; hiện phản ánh `503 audio_pipeline_unavailable`, không tạo transcript giả |
| **Trình diễn / Kết quả demo** | Điều khiển phiên, kênh, ngày và chế độ xem ở popover nội bộ; không xuất hiện trên màn khách |

Workspace nhân viên ở `UI_MODE=preview` có mock state đầy đủ để trình diễn:
hàng chờ → nhận xử lý → chat hai chiều → hoàn tất → outcome/feedback. Khách
preview và workspace dùng cùng case/mock state; chuyển trang không tạo lịch sử
độc lập. Đây chỉ là hành vi UI, không tạo ticket, owner, memory hoặc quyền
backend. Khi có API, thay adapter mock state bằng adapter HTTP mà không đổi layout.
Trong `UI_MODE=api`, các thao tác nhân viên vẫn khóa vì chưa có endpoint handoff/
messaging; chat khách và audio vẫn gọi đúng hai endpoint hiện có.

#### Luồng màn khách

Màn khách có hai tab:

- **Chat:** chọn Facebook hoặc Zalo, nhập ID, bấm **Tạo phiên chat** rồi mới mở
  ô gửi. Đóng phiên sẽ xoá lịch sử UI hiện tại và tạo một session ID mới; không
  dùng lại identifier của phiên cũ.
- **Call:** nhập số điện thoại và tạo phiên để xem giao diện hotline. Đây mới là
  UI chuẩn bị; chưa có realtime audio/WebRTC/WebSocket nên các nút cuộc gọi bị
  khóa và không tạo request backend.

Trên màn khách có link **Mở Workspace Telesale** để người demo chuyển sang view
nhân viên. Hai view có thể dùng chung mock state ở Preview nhưng vẫn là hai vai
hiển thị tách biệt.

#### Chế độ dữ liệu

Trong `.env`:

```dotenv
UI_API_BASE_URL=http://127.0.0.1:8000
UI_API_TIMEOUT=60
UI_MODE=api
```

`UI_MODE=api` là chế độ mặc định; chỉ chat và upload gọi backend khi người dùng
chủ động gửi/xử lý. Backend lỗi được hiển thị, **không silent fallback** sang
fixture. Có thể xem bố cục độc lập:

```powershell
$env:UI_MODE = "preview"
uv run streamlit run apps/streamlit_app.py
```

Trong preview, màn khách và workspace nhân viên dùng mock state tương tác; audio
không gửi API và dữ liệu có nhãn `MINH HOẠ · TƯƠNG TÁC`. Có thể chuyển mode trong
popover **Trình diễn** ở workspace nội bộ; đây là điều khiển demo, không phải
authentication/authorization.

#### Session, retry và quyền riêng tư

- Tạo hội thoại mới trong popover tạo `session_id` mới. Kênh/ngày/định danh chỉ
  là metadata bootstrap; không gửi lại identifier sau lượt đã chốt.
- Mỗi tin nhắn sinh một `turn_id`. Mất kết nối giữ payload/ID để retry, không thêm
  tin nhắn trùng; chuyển trang, đổi phiên hoặc rerun không tự gọi API.
- Màn khách không hiện profile, Call Brief, raw CRM, tool trace, graph state hoặc
  JSON. Text hiển thị qua PII projection; raw retry payload chỉ ở state nội bộ.
- Upload audio chỉ xảy ra sau nút **Xử lý ghi âm**, dùng tên kỹ thuật thay filename
  gốc, nghe lại chỉ sau khi người dùng bật. Không chạy agent/tool/memory sau upload.
- #14 chưa bàn giao ASR/ITN nên các tab Transcript, Chuẩn hoá/ITN, Thực thể và
  Điểm chưa rõ chỉ hiện empty state sau lỗi 503; không suy diễn transcript.

#### Cách demo sản phẩm

1. Mở màn khách, gửi một nhu cầu qua API.
2. Vào workspace nội bộ, mở Call Brief/tình huống quay lại để giải thích bố cục
   continuity; fixture được đánh dấu minh họa.
3. Mở Ghi âm, upload file và kiểm tra lỗi pipeline thật; không gọi tiếp agent.
4. Khi backend có các endpoint còn thiếu, thay đúng các panel khóa bằng contract
   thật; không nối fixture thành dữ liệu thật.

Smoke browser đã kiểm tra màn khách, retry, tạo/đổi phiên, chuyển API/preview,
workspace chọn case, audio upload 503, không lộ PII và không horizontal overflow
ở desktop 1440, tablet 900 và mobile 390 px. Regression state/client/API/settings/
memory: **30 tests PASS**:

```powershell
uv run python -X utf8 -m unittest tests.test_frontend_state tests.test_api_message tests.test_api_settings tests.test_api_memory -q
```

Smoke hiện dùng FastAPI, AgentRuntime, commerce MCP và model HTTP local theo
kịch bản; chưa có smoke ASR thành công vì #14 chưa bàn giao pipeline.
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

Graph giữ nguyên các node hiện tại với owner gate, perception, working, summary, orchestrator, identity/retrieval, control dispatch, commerce tool/quote/observe và respond. Identity lookup đọc CRM seed. Khi có `--memory-db`, retrieval đọc profile/episodic/commerce memory; policy retrieval và handoff vẫn chưa có backend. Không cấu hình memory thì retrieval báo `not_configured`, ghi attempt metadata để tránh lặp cùng turn.
Orchestrator bind control tools `route_identity`, `route_retrieval`, `route_handoff` cùng commerce tools. Mỗi batch phải là một control action duy nhất hoặc commerce calls, không trộn; dispatch xác thực rồi chuyển node. Control action được ghép capability result/ToolMessage để observe, không thực thi như commerce tool. Tối đa 4 vòng chung cho control/tool và 1 lần sửa validation; deadline runtime mặc định 8 giây. Runtime dùng `InMemorySaver`; memory được inject sẽ ghi qua `remember_turn` sau khi câu trả lời đã validate/mask, không qua model-visible memory write tools.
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
  Refactor này chưa thêm ASR, hypotheses, WER/CER hoặc phép chấm identity accuracy.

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

## Commerce MCP server — 9 tool nghiệp vụ BTC

`fastmcp==4.1.3` đã có trong dependency và lockfile. Báo cáo A1/A2/A3 trước khi nối
agent loop nằm tại [docs/COMMERCE_MCP_A1_A2_A3.md](docs/COMMERCE_MCP_A1_A2_A3.md);
các số liệu/blocker trong báo cáo đó là mốc lịch sử, không phải kết quả nghiệm thu #10 hiện tại.

`src/ecommerce_callcenter_agent/mcp_servers/commerce_server.py` bọc logic tham chiếu BTC
(`dataset/btc/eval/mock_tools.py`, không sửa dataset) và công bố 9 tool qua stdio:
CRM, catalog, inventory, pricing, order create/status/update, callback và handoff ticket.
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

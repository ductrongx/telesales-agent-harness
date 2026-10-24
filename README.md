# E-commerce Call Center Agent

Harness Agent tư vấn bán hàng thương mại điện tử bằng tiếng Việt, duy trì ngữ cảnh khách hàng xuyên phiên và đa kênh. Hệ thống hướng tới chat text và xử lý file ghi âm offline, kết hợp bộ nhớ khách hàng, tool nghiệp vụ, RAG, guardrails và đánh giá so với baseline không có bộ nhớ.

**Hiện trạng:** đã có LLMClient và luồng chat text `message → plan → response`, chạy bằng LangGraph và CLI Rich. Node plan tạm thời chỉ gọi model để trả lời. LangGraph giữ AgentState qua InMemorySaver theo session. Perception/identity, commerce MCP và các node nghiệp vụ chưa được nối vào graph.

## Công nghệ

Stack được chọn; không đồng nghĩa tất cả đã được cài đặt hoặc triển khai:

- **Python 3.12**, **uv** — ngôn ngữ và quản lý môi trường.
- **LangGraph** — graph điều phối agent, working state và checkpoint.
- **LiteLLM** — gọi LLM từ nhiều provider.
- **Pydantic** — schema và validation.
- **MCP / FastMCP** — cung cấp memory và business tools.
- **SQLite** — profile, episodic memory và checkpoint.
- **Chroma**, **multilingual-e5-small** — truy hồi ngữ nghĩa.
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
│       ├── api/                 # FastAPI entrypoint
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
│       ├── guardrails/          # Kiểm soát hành động, claim và PII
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
├── run_eval.py                  # Entrypoint eval, chưa triển khai
├── CONTRIBUTING.md              # Quy tắc branch, commit và PR
├── pyproject.toml
├── uv.lock
└── .env.example                 # Mẫu cấu hình generation, không chứa secret
```

Các mô tả package thể hiện trách nhiệm dự kiến; hiện phần lớn package mới có `__init__.py` và entrypoint rỗng. Chưa tạo module handoff riêng.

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

### CLI harness

Chạy CLI từ thư mục gốc dự án:

```bash
uv run --directory src python -m ecommerce_callcenter_agent.agent.cli
```

#### Thành phần và giới hạn hiện tại

- `agent/harness.py`: chỉ build graph `START → plan → END`, dùng `AgentState` từ `agent/state.py`.
- `agent/nodes/plan.py`: tạm thời gọi `LLMClient`, đưa câu trả lời vào messages.
- `prompts/chat.py`: system prompt cho node plan.
- `agent/runtime.py`: `await runtime.run(request: AgentRequest) -> AgentResponse`;
  lấy metadata từ request và dùng `thread_id=session_id` để nạp/lưu state qua checkpointer.
- `agent/cli.py`: công cụ test Rich, tạo `AgentRequest` và hiển thị `AgentResponse`.

`build_graph(checkpointer)` trả `CompiledStateGraph`, dùng schema `AgentState` và context `LLMContext`.
Node plan nhận `AgentState` và `Runtime[LLMContext]`, trả partial update
`dict[str, list[AIMessage]]`; node này chỉ hỗ trợ phản hồi text không streaming.

Runtime tạo `InMemorySaver` rồi truyền vào `build_graph`; harness không tự tạo checkpointer.
Đây là nơi giữ state duy nhất, không có dict session riêng. Mỗi lượt chỉ thêm message mới; reducer `add_messages` ghép với lịch sử
trong checkpoint. Checkpoint hiện nằm trong RAM và mất khi tiến trình kết thúc.

Runtime khóa theo `session_id` từ lúc đọc checkpoint đến khi chốt response/rollback;
các session khác vẫn chạy song song. Dict trong runtime chỉ giữ lock, không giữ state.
`AgentState.turn_results` lưu fingerprint SHA-256 của toàn bộ request đã chuẩn hóa
và response đã chốt theo `turn_id`; không lưu thêm nguyên request hay đưa metadata này vào prompt.
Cùng ID/cùng payload trả lại response cũ, kể cả lỗi; cùng ID/khác payload trả
`turn_conflict` mà không gọi model. Request trùng đang chạy chờ lock rồi nhận kết quả đã lưu.
Muốn thử lại một lượt đã chốt lỗi, caller phải tạo `turn_id` mới.

Bảo vệ này dành cho **một runtime dùng chung, một process/event loop**. Lock không phân tán;
`InMemorySaver` mất cả state và kết quả lượt khi restart. Chưa có bảo đảm exactly-once
qua crash hoặc cho tool ghi; không áp dụng cơ chế rollback này cho side effect nghiệp vụ.

Các node khác chưa được triển khai và không tham gia graph. Khi có implementation,
thêm import, `add_node` và edge trực tiếp trong `harness.py`; không có cơ chế load động.
Chưa gọi MCP, xác minh identity hoặc thực hiện nghiệp vụ; kiến trúc đích hai MCP server
không thay đổi. Lịch sử mất khi thoát chương trình. Chỉ nhập **nội dung công khai**:
luồng này chưa có bộ lọc PII. Mỗi lượt chat gọi API thật và có thể phát sinh chi phí.

Runtime không tự sinh ID lượt hoặc ngày nghiệp vụ. Lượt thành công trả
`status="completed"`, `reply` và `stop_reason="final"`; lỗi thực thi trả
`status="failed"`, `reply=null`, `stop_reason="error"` cùng `Error` an toàn.
Hiện chưa có identity/tool node nên identity vẫn `unverified`, trace tool rỗng.
Metadata `identifiers` không được đưa vào messages gửi model; điều này không
thay thế việc lọc PII trong nội dung text.

## Commerce MCP server (tuần 1, 4 tool đọc)

> **Trạng thái: chưa được nghiệm thu.** Code đã có và test đã chạy qua MCP thật, nhưng `fastmcp`
> **chưa** nằm trong `pyproject.toml`/`uv.lock` và contract client chưa được A/B/C ký. Tổng hợp đầy
> đủ những gì A1/A2/A3 đã làm, đã đánh giá và còn vướng:
> [docs/COMMERCE_MCP_A1_A2_A3.md](docs/COMMERCE_MCP_A1_A2_A3.md).

`src/ecommerce_callcenter_agent/mcp_servers/commerce_server.py` bọc logic tham chiếu BTC
(`dataset/btc/eval/mock_tools.py`, chỉ đọc) và công bố đúng bốn tool đọc qua stdio. Không có tool
ghi. Hợp đồng đầy đủ: [docs/tool_contract.md](docs/tool_contract.md).

### Cài dependency (do B thực hiện)

Server và client cần `fastmcp`, hiện chưa khai báo. B sở hữu lockfile:

```bash
uv add fastmcp
```

Chưa có bước này thì hai test MCP tự `skip` và server không chạy được bằng interpreter của dự án.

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

`on` là **bắt buộc** trên `inventory_check` và `pricing_get_quote`, lấy từ `call_date` của request.
Thiếu `on` thì bị từ chối chứ không rơi về mặc định của BTC.

`result.error.kind` có năm giá trị: `validation`, `business`, `transport`, `timeout`, `protocol`.
SKU không tồn tại là `business` — tool chạy thành công, nghiệp vụ trả lời không tìm thấy — chứ không
phải lỗi hệ thống. `timeout` nghĩa là **chưa biết** tool đã chạy xong hay chưa.

### Chạy test

```bash
uv run python -m unittest tests.test_commerce_mcp_server tests.test_commerce_mcp_client -v
```

Hai suite này chạy server thật trong subprocess, gồm cả ca server chết giữa lượt gọi và ca tool treo
quá deadline. Chúng tự `skip` khi chưa có `fastmcp`.

Kết quả thực tế đã đo: **72/72 PASS** trên môi trường prototype có `fastmcp 4.1.3`; suite gốc của dự
án vẫn **44/44 PASS** với `skipped=2` khi thiếu `fastmcp`.

### Lỗi thường gặp

| Hiện tượng | Nguyên nhân |
|---|---|
| `ModuleNotFoundError: fastmcp` | B chưa chạy `uv add fastmcp` |
| `FileNotFoundError: BTC reference module not found` | chạy từ bản checkout thiếu `dataset/btc`; đặt `BTC_MOCK_TOOLS_PATH` |
| `error.code = trusted_tool_requires_context` | gọi `crm_get_customer` mà không có `TrustedContext` — đúng như thiết kế |
| `error.code = trusted_argument_requires_context` | truyền `customer_phone` từ phía model |
| `error.kind = validation`, message có `invalid_argument` | `on` không đúng dạng `YYYY-MM-DD` |

### Ngoài phạm vi tuần 1

Chưa có: tool ghi đơn (`order.create`/`order.update`), `schedule.callback`, `handoff.transfer`,
memory MCP, Profile/Episodic, RAG chính sách, ASR, FastAPI và UI.

## Tài liệu

- [Stage map cho khách mua hàng và nhân viên tư vấn](docs/stage_map.md)
- [Contract bốn tool commerce MCP](docs/tool_contract.md)
- [Tổng hợp A1/A2/A3 commerce MCP: cách xây dựng, đánh giá và ràng buộc](docs/COMMERCE_MCP_A1_A2_A3.md)
- [Kiến trúc hệ thống](docs/architecture.md)
- [Workflow agent: planning và gọi tool](docs/workflow_agent.md)
- [Contract giao tiếp giữa các thành phần](docs/communication_contract.md)
- [Quyết định công nghệ](docs/technology_decisions.md)
- [Sinh dataset và các lệnh chạy](docs/dataset_generation.md)
- [Contract và quy trình chấm BTC](dataset/btc/README.md)
- [Cách đo latency](evals/huong-dan-do-latency.md)
- [Hướng dẫn đóng góp](CONTRIBUTING.md)

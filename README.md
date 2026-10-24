# E-commerce Call Center Agent

Harness Agent tư vấn bán hàng thương mại điện tử bằng tiếng Việt, duy trì ngữ cảnh khách hàng xuyên phiên và đa kênh. Hệ thống hướng tới chat text và xử lý file ghi âm offline, kết hợp bộ nhớ khách hàng, tool nghiệp vụ, RAG, guardrails và đánh giá so với baseline không có bộ nhớ.

**Hiện trạng:** đã nối `owner gate → perceive → identity → plan → response` bằng LangGraph, CLI Rich và CRM MCP thật. Có chuẩn hóa/trích xuất chat, kiểm nguồn entity, nhận diện và gỡ context khi đổi người. Planner vẫn trả lời text, chưa có tool loop bán hàng #7. State dùng InMemorySaver theo session; chưa có memory dài hạn hoặc xác minh production.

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

### CLI harness — Perception và Identity

Chạy từ thư mục gốc sau khi cấu hình các key trong `.env`:

```powershell
uv sync --locked
uv run python -X utf8 -m ecommerce_callcenter_agent.agent.cli
```

CLI chờ tối đa **45 giây/lượt** để chạy thử hai lời gọi model liên tiếp. Có thể
đổi bằng `--turn-timeout 60`. Đây là cấu hình thử tương tác, không chứng nhận đạt
latency M1; `AgentRuntime` vẫn mặc định 8 giây nếu caller không truyền cấu hình.
Khi hết hạn, CLI hiện mã `turn_timeout` thay vì gộp vào lỗi thực thi chung.
`/quit` và `/back` cũng hoạt động tại ô nhập tên phiên.

Graph hiện chạy **owner gate → perceive → identity → plan → phản hồi**.
CLI mở commerce MCP dùng chung cho CRM; planner hiện vẫn trả lời text, chưa có
tool loop bán hàng của #7. Không coi câu trả lời model là giá/tồn kho đã kiểm chứng.

- `perception/perceive.py`: clean chat → structured extraction → validate
  PerceptionResult và kiểm `source_text/source_turn_id` theo nguồn gốc.
  Intent là chuỗi mở; các slot phổ biến dùng tên theo contract.
- Hai node `perceive_node(state)`, `identity_node(state)` nhận dịch vụ qua
  LangGraph Runtime context và trả partial update, không append trùng message.
- `identity/resolver.py`: gọi CRM qua `CommerceMCPClient` + `TrustedContext`;
  không tìm thấy, nhiều ứng viên và lỗi lookup được phân biệt. Một ứng viên
  hoặc định danh tự khai chưa đủ xác minh.
- `IdentityEvidence` do host/adapter tin cậy cung cấp ngoài AgentRequest,
  có session, subject, nguồn và hạn dùng. Demo dùng nguồn `internal_demo`,
  không phải OTP hay xác thực production. Không có evidence thì unverified.
- Runtime token hóa PII bằng quy tắc trước model/checkpoint, giữ vault, định danh,
  evidence và cache lookup trong vùng tin cậy riêng theo session. Bộ lọc che
  SĐT/CCCD/email và tên/địa chỉ có nhãn; chưa nhận diện mọi loại PII tự do.
- Message có `turn_id` nguồn. Khi đổi người/thu hồi xác minh, gỡ private context,
  summary, slot, quote và message liên quan trước planner. Fact công khai được
  host đánh dấu `public:` hoặc message visibility `public` có thể giữ lại.
  Phân loại công khai/riêng là quyết định host, không lấy từ metadata tự khai của khách.
- `await runtime.set_owner(session_id, staff_id)` là đường takeover nội bộ.
  Nếu nhân viên đang phụ trách, lưu lượt cho nhân viên và không chạy model/node.
  Takeover giữa lượt chặn phản hồi AI cũ; không phải giao diện handoff hoàn chỉnh.

`AgentRuntime(client, model="fast", crm_client=crm, turn_timeout=8.0)` dùng
InMemorySaver theo `session_id`; checkpoint và metadata tin cậy mất khi restart.
Lock và owner gate chỉ bảo vệ một runtime/process, không hỗ trợ nhiều worker
hoặc exactly-once side effect. Deadline mặc định 8 giây là giới hạn thực thi,
chưa phải bằng chứng đạt latency p95.

`run(request, trusted_evidence=...)` chỉ nhận evidence từ host; không mở field
verified/evidence trên public request. Mỗi lượt chỉ thêm message mới. Request
cùng turn ID/cùng payload trả kết quả đã chốt, kể cả lỗi; khác payload trả
`turn_conflict`. Owner/identity gate được kiểm trước khi replay phản hồi cũ.
Thay danh tính có thể vô hiệu cache phản hồi của người cũ. Lượt thử lại sau lỗi
đã chốt cần turn ID mới. Không tự phát lại tool ghi theo cơ chế này.

Smoke check CRM MCP thật và demo model thật (lệnh sau có gọi API tính phí):

```powershell
uv run python -X utf8 scripts/smoke_thao.py
uv run python -X utf8 scripts/smoke_thao.py --live-model
uv run python -m unittest tests.test_perception tests.test_identity tests.test_identity_integration -v
```

Smoke check chỉ in tên kiểm tra, trạng thái và số entity; định danh CRM lấy từ
fixture lúc chạy, không in ra. Live demo kiểm ngân sách, SKU/giá/tồn kho ở bước
hiểu câu hỏi, chào hỏi, nguồn của “mẫu đó”, và graph đổi người. Không chứng nhận
model đã gọi tool bán hàng; integration đó còn thuộc #7/#10.

Regression CLI: `uv run python -m unittest tests.test_cli tests.test_perception -v`.
Bao gồm UUID có đuôi toàn số không bị nhầm là CCCD trong metadata nguồn; dữ liệu
PII trong nội dung/entity vẫn bị kiểm. Giữ đúng nguồn của entity, không bỏ kiểm tra
nguồn để cho model output sai đi qua.

Kiểm chứng local ngày 25/10/2026: `python -m unittest discover -s tests -v`
chạy **178 test, 1 skip, không có lỗi** (đã gồm regression sửa CLI). Skip là nhóm commerce agent-layer chưa có
tool loop #7. `scripts/smoke_thao.py --live-model` đã qua model thật và CRM MCP
thật, bao gồm graph đổi người với evidence `internal_demo`. Đây là kiểm chức năng,
không phải chứng nhận hiệu năng, xác thực production hoặc toàn bộ M1.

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

- [C1, C2, C3 — Perception, Identity và tích hợp (#4, #6, #8)](docs/C1_C2_C3.md)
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

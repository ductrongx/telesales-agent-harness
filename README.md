# E-commerce Call Center Agent

Harness Agent tư vấn bán hàng thương mại điện tử bằng tiếng Việt, duy trì ngữ cảnh khách hàng xuyên phiên và đa kênh. Hệ thống hướng tới chat text và xử lý file ghi âm offline, kết hợp bộ nhớ khách hàng, tool nghiệp vụ, RAG, guardrails và đánh giá so với baseline không có bộ nhớ.

**Hiện trạng:** LangGraph dùng `perceive → orchestrator`, identity CRM và commerce tool/observe loop. Retrieval/handoff chỉ báo `not_configured`, chưa có backend hoặc service hooks. Input/Action/Result/Output Guard tập trung ở runtime và wrapper harness, không phải node graph hoặc LLM mới. Chưa có memory persistence hoặc kiểm claim nghiệp vụ đầy đủ.

Nhánh trả lời: `orchestrator → respond → END`. Respond chốt AIMessage có sẵn vào `final_response`, không gọi thêm LLM hay append message; runtime áp dụng Output Guard rồi trả AgentResponse. Kiểm chứng tích hợp: **55 tests PASS** (harness, orchestration, identity integration, tool loop, contracts, CLI). Smoke graph với model theo kịch bản đã kiểm reply masked, không thêm reasoning call/message, xóa final_response khi lỗi và giữ replay.

## Công nghệ

Stack được chọn; không đồng nghĩa tất cả đã được cài đặt hoặc triển khai:

- **Python 3.12**, **uv** — ngôn ngữ và quản lý môi trường.
- **LangGraph** — graph điều phối agent, working state và checkpoint.
- **LiteLLM** — gọi LLM từ nhiều provider.
- **Pydantic** — schema và validation.
- **MCP / FastMCP** — cung cấp memory và business tools.
- **SQLite** — profile, episodic memory và checkpoint.
- **RAG JSON + linked BM25** — backend policy hiện có; E5-small và BGE-M3 là các cấu hình thử nghiệm dùng NumPy, không dùng Chroma. [Tổng hợp RAG, kết quả và lệnh chạy](docs/rag-system-guide.md).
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
├── run_eval.py                  # Entrypoint eval, chưa triển khai
├── CONTRIBUTING.md              # Quy tắc branch, commit và PR
├── pyproject.toml
├── uv.lock
└── .env.example                 # Mẫu cấu hình generation, không chứa secret
```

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
- Hai node `perceive_node(state)`, `identity_node(state)` nhận dịch vụ qua
  LangGraph Runtime context và trả partial update, không append trùng message.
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

## Commerce MCP server (tuần 1, 4 tool đọc)

`fastmcp==4.1.3` đã có trong dependency và lockfile. Báo cáo A1/A2/A3 trước khi nối
agent loop nằm tại [docs/COMMERCE_MCP_A1_A2_A3.md](docs/COMMERCE_MCP_A1_A2_A3.md);
các số liệu/blocker trong báo cáo đó là mốc lịch sử, không phải kết quả nghiệm thu #10 hiện tại.

`src/ecommerce_callcenter_agent/mcp_servers/commerce_server.py` bọc logic tham chiếu BTC
(`dataset/btc/eval/mock_tools.py`, chỉ đọc) và công bố đúng bốn tool đọc qua stdio. Không có tool
ghi. Hợp đồng đầy đủ: [docs/tool_contract.md](docs/tool_contract.md).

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
| `ModuleNotFoundError: fastmcp` | chưa chạy `uv sync --locked` hoặc dùng sai interpreter |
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

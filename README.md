# E-commerce Call Center Agent

Harness Agent tư vấn bán hàng thương mại điện tử bằng tiếng Việt, duy trì ngữ cảnh khách hàng xuyên phiên và đa kênh. Hệ thống hướng tới chat text và xử lý file ghi âm offline, kết hợp bộ nhớ khách hàng, tool nghiệp vụ, RAG, guardrails và đánh giá so với baseline không có bộ nhớ.

**Hiện trạng:** đã có pipeline sinh dataset, bộ chấm tham chiếu BTC, schema giao tiếp Pydantic và định nghĩa `AgentState` cho LangGraph. Harness, các node nghiệp vụ, API, MCP servers và UI chưa có runtime hoàn chỉnh.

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
│   ├── model.yaml               # Cấu hình model, hiện chưa có giá trị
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

## Tài liệu

- [Stage map cho khách mua hàng và nhân viên tư vấn](docs/stage_map.md)
- [Kiến trúc hệ thống](docs/architecture.md)
- [Workflow agent: planning và gọi tool](docs/workflow_agent.md)
- [Contract giao tiếp giữa các thành phần](docs/communication_contract.md)
- [Quyết định công nghệ](docs/technology_decisions.md)
- [Sinh dataset và các lệnh chạy](docs/dataset_generation.md)
- [Contract và quy trình chấm BTC](dataset/btc/README.md)
- [Cách đo latency](evals/huong-dan-do-latency.md)
- [Hướng dẫn đóng góp](CONTRIBUTING.md)

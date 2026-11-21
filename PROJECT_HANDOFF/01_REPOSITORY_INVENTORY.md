# 01 · Repository Inventory

← [00_EXECUTIVE_SUMMARY.md](00_EXECUTIVE_SUMMARY.md) · Tiếp: [02_SYSTEM_ARCHITECTURE.md](02_SYSTEM_ARCHITECTURE.md)

---

## 1. Roots, branch, worktrees

```text
root   : ecommerce-callcenter-agent/   (workspace VSCode đang mở)
git    : branch feature/streamlit-update, HEAD 5289f1b
trạng thái: SẠCH — không còn .git/MERGE_HEAD, không file unmerged, không conflict marker
```

| Kiểm chứng (read-only) | Kết quả 2026-11-19 |
|---|---|
| `ls .git/MERGE_HEAD` | **không tồn tại** — merge trước đã được commit |
| `git status --porcelain` | 1 file xoá chưa stage (`THIET-KE-KIEN-TRUC-HARNESS-MEMORY.md`) + 1 untracked (master prompt) |
| `compileall src/ tests/ apps/` | **COMPILE_OK** |

### 1.1. Worktrees và ranh giới phạm vi

```text
ecommerce-callcenter-agent   5289f1b [feature/streamlit-update]  ← PHẠM VI
s4-verification              9a4b295 [main]                      ← ngoài phạm vi
sudo-s4                      46d3c75 [s4-btc-verification]       ← ngoài phạm vi
```

Hai worktree kia là **checkout khác của cùng repo** cho lane xác minh "S4" (memory supersede).
Chúng **không phải project khác**. Agent 1 chỉ chạy `git worktree list`, không mở nội dung.
Agent 2 **không** được chạm vào.

> ⚠️ `run_eval.py` ghi chú: venv chứa editable install trỏ vào **một** working tree, nên một
> checkout thứ hai có thể âm thầm chạy code của tree khác. Luôn chạy Python từ root repo chính.

## 2. Số liệu repo

| Đại lượng | Giá trị | So với 2026-11-17 |
|---|---|---|
| File được git track | **682** | +91 |
| Python | 406 file | +77 |
| `src/` LOC | ~28.000 | +6.000 |
| `tests/` LOC · file test | 32.641 · **156** | +4.875 · +33 |
| `apps/` LOC | 1.603 | +234 |
| Markdown | 59 | +13 |
| SQL migrations | **9** (2 chat + 6 memory + 1 improvement) | +1 |
| Frontend JS/TS | **0** — không `package.json`, không `index.html` | — |

LOC theo package `src/ecommerce_callcenter_agent/`:

| Package | LOC | Vai trò |
|---|---|---|
| `agent` | 7.052 | Graph, runtime, nodes, brief, checkout, working, verifier, handoff_rules, persona, advisor |
| `memory` | 5.681 | Profile/episodic/journey store, outbox, Mem0 gateway, recall |
| `evaluation` | 3.287 | Scenario runner, trace, ASR eval, validation |
| `perception` | 2.075 | Normalize, ITN số/ngày, entity extraction, evidence, fallback |
| `mcp_servers` | 1.488 | commerce / memory / rag / product MCP server |
| **`improvement`** | **1.387** | ✨ C.5 Exemplar Bank: feedback, candidates, proposals, releases, CLI |
| `rag` | 1.257 | Ingestion, embeddings, hybrid search, applicability |
| **`simulator`** | **1.099** | ✨ Customer simulator chuẩn BTC: personas, rules, speaker, runner, report |
| `api` | 983 | FastAPI app, 4 router, settings, middleware |
| `guardrails` | 967 | input / action / result / output / pii |
| `chat` | 892 | Store + service + coordinator cho chat vận hành |
| `audio` | 857 | Recognition, diarization, postprocess, pipeline |
| `tools` | 554 | MCP client, trusted context, arg validation |
| `skills` | 479 | Skill registry/selector/render |
| `llm` | 333 | LiteLLM client + router + usage meter |
| `prompts` | 277 | System prompt chat + perception |
| `identity` | 242 | Resolver, context invalidation, self_identification |
| `catalog` | 101 | Fuzzy product name search |

**Module mới trong `agent/`** (không có ở bản phân tích trước): `advisor.py`, `ask_guard.py`,
`catalog_adapter.py`, `catalog_resolver.py`, `checkout.py` (803 LOC), `handoff_rules.py` (357),
`persona.py`, `promotions.py`, `turn_kind.py`, `verifier.py` (379).

## 3. Entry points

| Entry point | Lệnh | Vai trò |
|---|---|---|
| **Backend ASGI** | `uv run python -m ecommerce_callcenter_agent.main` | Uvicorn, **1 worker**, `access_log=False` |
| **App factory** | `create_app(settings, service_factory)` | FastAPI + lifespan + **4 router** + SafetyMiddleware + CORS |
| **Frontend hiện tại** | `uv run streamlit run apps/streamlit_app.py` | 4 `st.Page`, HTTP client thuần |
| **Setup một lệnh** | `uv run python scripts/setup.py` | ✨ Kiểm key, dựng index chính sách, tải model (~1,6 GB), in `[ok]`/`[FAIL]` |
| **CLI terminal** | `python -X utf8 -m ecommerce_callcenter_agent.agent.cli` | Chat + inspect state |
| **Chat memory demo** | `python scripts/chat_memory.py --db <file>` | Demo không cần UI (`--baseline` để tắt memory) |
| **Eval runner** | `python run_eval.py --scenarios <dir> --config full --out <file.jsonl>` | ✨ `--config` (1 arm) hoặc `--configs` (2 arm), `--workers`, `--no-warmup` |
| **Chấm điểm** | `python evals/reference_eval.py --scenarios <dir> --trace <f> --baseline <f>` | Bảng A.6 (RQR, CCR, TSR, HR) |
| **Simulator** | `python run_simulator.py --scenarios <dir> --out <dir>` | ✨ Nhiều seed, TSR ± stdev, spread ≤10 điểm |
| **C.5 CLI** | `python -m ecommerce_callcenter_agent.improvement.cli --db <f> proposal list` | ✨ proposal/release/rollback |
| **RAG eval** | `python scripts/run_rag_eval.py --qa <f> --out <dir>` | Recall@3/@5, từ chối đúng |
| **ASR eval** | `python scripts/run_asr_eval.py --ground-truth <f> --audio-dir <d> --out <d>` | WER, CER, Entity Accuracy |
| **MCP ×3** | `python -m …mcp_servers.{commerce,memory,rag}_server` (cwd=`src`) | stdio JSON-RPC |

> **Không có entry point web nào khác.** Website là **greenfield**.

## 4. Tech stack

### 4.1. Bắt buộc

Python `>=3.12` · `fastapi>=0.115,<1` · `uvicorn>=0.34,<1` · `python-multipart` · `streamlit>=1.49,<2`
· `httpx>=0.28,<1` · `fastmcp==4.1.3` · `langchain-core` · `langgraph>=1.2.16` · `langsmith`
· `litellm>=1.83.0` · `openai` · `pydantic>=2.13.5` · `jsonschema` · `pyyaml` · `python-dotenv`
· `rich` · `typing-extensions`

### 4.2. Optional extras — ảnh hưởng trực tiếp tới website

| Extra | Gói | Thiếu extra thì sao |
|---|---|---|
| `audio` | `faster-whisper>=1.1,<2` | `POST /perception/audio` trả **503 `asr_unavailable`** |
| `audio-diarization` | `sherpa-onnx>=1.12,<3` | **503 `diarization_unavailable`** |
| `audio-pyannote` | `pyannote.audio>=3.3,<4` | backend diarization thay thế |
| `mem0` | `mem0ai>=2.2,<3` | Tầng semantic tắt (cần cả `SUDO_MEM0_RUNTIME=1`) |
| `rag-e5` | `sentence-transformers`, `torch>=2.6,<3` | RAG dense tắt; còn Linked BM25 |
| `tts` | `zerotts==0.1.5` | **hiện đang thiếu trên máy này** |

### 4.3. Model providers — ✨ đã đổi

`configs/model.yaml`: `api_key` là **TÊN biến môi trường**, không phải giá trị.

| Alias | Primary | Fallback đang route |
|---|---|---|
| `fast` | `openai/gpt-4.1-mini` | `gemini/gemini-2.5-flash` |
| `summary` | `openai/gpt-4.1-mini` | `gemini/gemini-2.5-flash` |
| `reasoning` | `openai/responses/gpt-6.1-sol` | `gemini/gemini-2.5-pro` |

DeepSeek vẫn còn cấu hình (`*-fallback-1`) nhưng **không được nối vào route**; muốn dùng lại
thì đổi 3 dòng `fallbacks` cuối file. Default của API là alias `fast`.

### 4.4. Lưu trữ — ✨ nay là 3 DB

| Store | Công nghệ | Bền qua restart? |
|---|---|---|
| Chat vận hành | SQLite WAL, `synchronous=FULL`, 2 migration | **Có** |
| Memory dài hạn | SQLite **STRICT**, 6 migration | **Có** |
| **C.5 Improvement** ✨ | SQLite, 1 migration, **có trigger chống sửa/xoá release** | **Có** |
| Graph checkpoint | `InMemorySaver` | **KHÔNG** |
| PII vault | `dict` trong process (`SessionTrust`) | **KHÔNG** |
| Commerce state | module-level dict trong MCP subprocess | **KHÔNG** |
| RAG index | `outputs/rag/index.json` (gitignored) | Có, phải ingest trước |

**Ba file DB phải khác nhau** — `Settings.separate_databases()` kiểm từng cặp.

### 4.5. Biến môi trường (chỉ TÊN, không giá trị)

`.env.example` (nhóm dataset/LLM): `OPENAI_API_KEY`, **`GEMINI_API_KEY`** ✨, `DEEPSEEK_API_KEY`,
`SALES_LLM_PROVIDER/MODEL`, `CUSTOMER_LLM_PROVIDER/MODEL`, **`JUDGE_LLM_PROVIDER/MODEL`** ✨,
`LANGSMITH_*` ×5.

Nhóm API/UI (từ `api/settings.py` + `docs/SETUP.md`):

| Biến | Default | Ghi chú |
|---|---|---|
| `API_HOST`, `API_PORT` | `127.0.0.1`, `8000` | |
| `API_MODEL` | `fast` | |
| `API_MODEL_CONFIG`, `API_MCP_CONFIG` | `configs/model.yaml`, `configs/mcp.json` | |
| `API_MEMORY_DB` | **tắt** | bỏ trống = baseline không-memory |
| `API_CHAT_DB` | **tắt** | không bật = mọi route chat trả `503` |
| **`API_IMPROVEMENT_DB`** ✨ | **tắt** | không bật = route `/improvement/*` trả `503` |
| **`API_C5_DEMO_ENABLED`** ✨ | `false` | `true` mới cho chạy `POST /improvement/c5-demo` |
| `API_AGENT_TIMEOUT` / `API_AUDIO_TIMEOUT` | `120.0` s | |
| `API_UPLOAD_MAX_BYTES` / `API_JSON_MAX_BYTES` | 10 MiB / 64 KiB | |
| `API_ASR_MODEL` / `_DEVICE` / `_COMPUTE_TYPE` | `small` / `cpu` / `int8` | **không** dùng `small.en` |
| `API_DIARIZATION_*` ×5 | `sherpa-onnx`, `cpu`, `2` threads | |
| `API_EXTRACTION_BATCH_SIZE` | `12` | |
| `API_CORS_ORIGINS` | rỗng | CSV tường minh; **wildcard bị từ chối** |
| `UI_API_BASE_URL` / `UI_API_TIMEOUT` | `http://127.0.0.1:8001` (code) / `150` | ⚠️ README nói `:8000` → [R-06](10_RISKS_GAPS_AND_ASSUMPTIONS.md#r-06) |
| **`SUDO_POLICY_MODE`** ✨ | `linked` | truy hồi mỗi lượt: `linked`/`hybrid`/`dense`/`off` |
| **`SUDO_RAG_MCP_MODEL`** ✨ | `jina-v3` | `linked` để chạy không cần model |
| **`SUDO_MEM0_RUNTIME`** ✨ | `0` | `1` bật tầng semantic Mem0 |
| **`SUDO_SKILL_RUNTIME`** ✨ | `off` | `off`/`shadow`/`active` |
| `C5_DB_PATH` ✨ | — | thay thế cho `API_IMPROVEMENT_DB` ở CLI |

`Settings` dùng `extra="forbid"`; cấu hình sai → process exit code **2**.

<a id="5-coverage-ledger"></a>

## 5. Coverage ledger

**analyzed**: `full` = đọc hết · `iface` = interface/schema/điểm nối · `skim` = tên + mẫu · `no` = không mở.

| module / path | analyzed | importance | evidence | open questions |
|---|---|---|---|---|
| `src/…/api/` (11 file, 983 LOC) | **full** | **critical** | đọc `app.py`, `improvement.py` (214 dòng) hết; diff đầy đủ `settings/chat/services/message/audio/middleware/errors` vs `46b37d3` | — |
| `src/…/chat/` (892 LOC) | **full** | **critical** | diff cho thấy **chỉ 1 thay đổi** (`input_mode="text"`); `get_staff_context` đọc lại nguyên văn | thân `store.py` chưa đọc từng dòng |
| `apps/` (1.603 LOC) | **partial** | **critical** | diff đầy đủ; đọc `presenter.py` outline (5 tab) + `client.py` method list | **Chưa đọc thân** 189 dòng C.5 UI mới trong `presenter.py` |
| `src/…/agent/contracts.py` (221) | **full** | **critical** | đọc `AgentRequest`, `AgentResponse`, diff đầy đủ | — |
| `src/…/improvement/` (1.387 LOC) | **iface** | **high** ✨ | `store.py` 21 method + migration SQL đầy đủ | `candidates.py` (472), `extraction.py` (222) chưa đọc |
| `src/…/agent/harness.py` (99) | **full** | high | graph wiring — **không đổi** | — |
| `src/…/agent/nodes/tool.py` | **partial** | **high** | `_handoff_notice` (301-318), `ORDER_TOOLS`/`_order_owned` (114, 339, 482-504) | 700+ dòng còn lại chưa đọc |
| `configs/{mcp.json,model.yaml}` | **full** | high | — | — |
| `src/…/agent/runtime.py` (504) | **iface** | high | `InMemorySaver` xác nhận dòng 42 | +59 dòng so bản cũ, chưa đọc delta |
| `src/…/agent/handoff_rules.py` (357) | **iface** | medium-high ✨ | outline đầy đủ | logic regex chưa đọc |
| `src/…/memory/migrations/*.sql` | **partial** | medium-high | 001/004/005 đọc ở bản trước, không đổi | 002/003/006 theo tên |
| `src/…/mcp_servers/commerce_server.py` | **iface** | high | 10 tool description; `grep -c owner` = **0** | `mock_tools.py` chưa đọc |
| `src/…/simulator/` (1.099 LOC) | **skim** ✨ | low | docstring `run_simulator.py` | toàn bộ thân chưa đọc |
| `src/…/{memory,evaluation,rag,perception,audio,guardrails,skills,identity,llm,catalog,tools,prompts}/` | **iface** | medium | signature + bản phân tích trước | thuật toán bên trong `[?]` |
| `tests/` (156 file, 32.641 LOC) | **skim** | medium | **đã chạy toàn bộ**; đọc tên | nội dung từng test chưa đọc |
| `README.md` (282 dòng) | **full** ✨ | high | đọc hết | — |
| `docs/SETUP.md` (117) | **full** | high | bảng env + model | — |
| `docs/ARCHITECTURE.md` (438) | **partial** | high | mục lục + §7.4 + §10 + §11 | §1-6, §8-9 chưa đọc |
| `docs/EVALUATION_REPORT.md` (292) | **partial** | high | mọi bảng — **phát hiện toàn ô `…`** | văn xuôi chưa đọc |
| `docs/` còn lại (10 file cấp 1) | **no** | medium | — | `MEMORY.md` (1.043), `dataset_generation.md` (952), `ASR_AND_EVAL_ARCHITECTURE.md` (702), `run-eval.md` (438), `evaluation-trace-flow.md` (303), `tool_contract.md` (230), `C5_IMPROVEMENT.md` (219), `ISSUE_23_HANDOFF.md` (183), `RAG.md` (181), `BTC_REACHABILITY_AUDIT.md` (160), `DATASET.md` (154), `C5_EXPANDED_EXPERIMENT.md` (88) |
| `docs/archive/` (17 file) | **no** | low | — | Gồm `ui-product-design.md` + 3 SVG — **nay đã archived** |
| `dataset/btc/` (56 file) | **skim** | medium | liệt kê | `mock_tools.py`, schema JSON chưa đọc |
| `dataset/generated/` (120 file) | **no** | low | chỉ đếm | **Có thể chứa PII** — cố ý không mở |
| `runs/` (43 run) | **partial** | low | chỉ `evals/runs/report.json` | 43 run không mở (trace có hội thoại) |
| `scripts/` (38 file) | **skim** | low | liệt kê + README | — |
| `models/`, `data/` | **full (ls)** | medium | **cả hai RỖNG / không tồn tại** | Môi trường chưa setup |
| `.env` | **KHÔNG MỞ** | — | cố ý | Chỉ lấy tên từ `.env.example` |
| `.venv/`, `outputs/`, `__pycache__/`, `experiments/` | **no** | — | artifact/cache | — |

### Path bị bỏ qua có chủ ý

| Path | Lý do |
|---|---|
| `.env` | Chứa secret |
| `dataset/generated/`, `runs/*/*.jsonl`, `dataset/genaration/input_data/*.jsonl` | Dữ liệu hội thoại sinh ra, có thể chứa PII |
| `.git/objects`, `.venv`, `outputs`, `__pycache__` | Binary/cache lớn |
| `uv.lock` | Thông tin cần đã có ở `pyproject.toml` |
| `docs/*.pdf` (đề bài) | Thông tin cần đã có trong `docs/*.md` |

## 6. Test và cách chạy

**Toàn bộ test dùng `unittest`, KHÔNG dùng pytest.** `uv` không có trên PATH của máy này:

```bash
# Toàn bộ (lâu — xem README §3.1 cho kết quả thật)
./.venv/Scripts/python.exe -X utf8 -m unittest discover -s tests -t . -q

# Nhóm liên quan trực tiếp tới website
./.venv/Scripts/python.exe -X utf8 -m unittest \
  tests.test_api_chat tests.test_api_message tests.test_api_settings \
  tests.test_api_memory tests.test_chat_store tests.test_frontend_state \
  tests.test_handoff_flow tests.test_audio_pipeline tests.test_pii_display -q
```

| Nhóm test đáng chú ý cho Agent 2 | File |
|---|---|
| Chat API end-to-end | `tests/test_api_chat.py` |
| **Handoff end-to-end** ✨ | `tests/test_handoff_flow.py`, `test_handoff_rules.py`, `test_handoff_brief_history.py` |
| Chat store invariants | `tests/test_chat_store.py` |
| **State machine của UI frontend** | `tests/test_frontend_state.py` |
| Hiển thị PII an toàn | `tests/test_pii_display.py`, `test_pii_audit.py` |
| Memory bật/tắt qua API | `tests/test_api_memory.py` |
| **C.5 Improvement** ✨ | `tests/improvement/` (6 module) |
| Simulator ✨ | `tests/simulator/test_rules.py` |
| Ranh giới host ↔ commerce tool | `tests/test_commerce_host_boundary.py` |
| Output guard / grounding | `tests/test_output_guard.py`, `test_order_claims_need_evidence.py` |

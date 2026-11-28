# E-commerce Call Center Agent

Harness Agent hỗ trợ Call Center bán hàng online (Telesale) bằng tiếng Việt. Agent **nhớ khách
xuyên phiên và xuyên kênh** (hotline, Fanpage, Zalo OA): khách gọi lại được nhận diện, Call Brief
được nạp trước khi trả lời, agent mở đầu bằng xác nhận tiếp nối thay vì hỏi lại từ đầu. Giá và
khuyến mãi luôn lấy từ tool. Hệ thống tự đo mình so với baseline không có bộ nhớ.

Dự án cuối kỳ SUDO CODE 2026 — Vòng 1.

| Tài liệu nộp | |
|---|---|
| [Kiến trúc](docs/ARCHITECTURE.md) | Sơ đồ hệ thống, vòng lặp harness, bộ nhớ, tool, quyết định thiết kế |
| [Dataset](docs/DATASET.md) | Cách sinh, phân bố, hạn chế, xử lý thông tin cá nhân |
| [Báo cáo đánh giá](docs/EVALUATION_REPORT.md) | Chỉ số, so sánh baseline, trước/sau cải tiến, phân tích lỗi |
| Video demo | _(link điền sau)_ |
| Slide | _(link điền sau)_ |

---

## 1. Chạy nhanh

Cần [uv](https://docs.astral.sh/uv/) và một API key DeepSeek. Có thể chạy trên CPU.

```powershell
git clone <repo-url>
cd ecommerce-callcenter-agent
if (!(Test-Path .env)) { Copy-Item .env.example .env }
# Mở .env, điền DEEPSEEK_API_KEY
uv sync --extra tts --extra voice
uv run --no-sync python scripts/setup.py
uv run --no-sync python -m ecommerce_callcenter_agent.main
```

`.env.example` đặt key cần điền và hai đường dẫn SQLite ngay đầu file. Các tùy chọn nằm theo nhóm bên dưới.
Trên Linux/macOS, dùng `test -e .env || cp .env.example .env` để tạo file lần đầu.

Khi server chạy, mở [trang khách](http://127.0.0.1:8000/chat) và [Workspace](http://127.0.0.1:8000/workspace).

`setup.py` kiểm tra key, dựng index chính sách và tải model (Jina v3, Whisper — khoảng 1,6 GB; thêm khoảng 1,1 GB
cho giọng nói nếu đã cài extra `voice`), in `[ok]` / `[FAIL]` cho từng bước. Thấy `Ready.` là chạy được.
Chưa cài extra `voice` thì bước `voice` tự bỏ qua và nói cách bật. Dùng `--no-sync` (hoặc gọi thẳng
`.\.venv\Scripts\python.exe`) để `uv run` không tự gỡ các extra vừa cài.

Không tải được model, cài offline hoặc lỗi khác: [docs/SETUP.md](docs/SETUP.md).

## 2. Đánh giá agent (lệnh chấm chéo của BTC)

Kích hoạt môi trường một lần (`.\.venv\Scripts\Activate.ps1`, Linux/macOS: `source .venv/bin/activate`).

**Lệnh mẫu:**

```powershell
python run_eval.py --scenarios <thư mục kịch bản> --config full --out <trace full.jsonl>
python run_eval.py --scenarios <thư mục kịch bản> --config baseline_no_memory --out <trace baseline.jsonl>
python -X utf8 dataset/btc/eval/reference_eval.py --scenarios <thư mục kịch bản> --trace <trace full.jsonl> --baseline <trace baseline.jsonl>
```

- `<thư mục kịch bản>`: định dạng như `dataset/btc/test_set/public_sample/`.
- `full` có bộ nhớ xuyên phiên; `baseline_no_memory` mỗi cuộc gọi độc lập. Hai cấu hình chạy
  cùng runtime, model, prompt và tool — **chỉ khác ở việc nạp bộ nhớ phiên trước**.
- Lệnh thứ ba in bảng A.6 (RQR, CCR, TSR, Hallucination, so baseline).

**Ví dụ** với 7 kịch bản mẫu của BTC:

```powershell
python run_eval.py --scenarios dataset/btc/test_set/public_sample --config full --out full.jsonl
python run_eval.py --scenarios dataset/btc/test_set/public_sample --config baseline_no_memory --out baseline.jsonl
python -X utf8 dataset/btc/eval/reference_eval.py --scenarios dataset/btc/test_set/public_sample --trace full.jsonl --baseline baseline.jsonl
```

Bộ test có sẵn (thay vào `--scenarios`):

| Bộ | Thư mục |
|---|---|
| 7 kịch bản mẫu BTC | `dataset/btc/test_set/public_sample` |
| 51 kịch bản của team | `dataset/generated/test_set/public` |
| 12 kịch bản holdout của team | `dataset/generated/test_set/private` |
| 7 kịch bản mở rộng (đổi ý, đổi trả) — báo cáo riêng | `dataset/btc/scenarios_extended` |

Mỗi lệnh với `--out <tên>.jsonl` chỉ xuất file trace đã kiểm tra. Dùng tên file mới cho mỗi lần chạy.
Thêm `--keep-run-artifacts` nếu cần giữ manifest, log và DB của lượt chạy trong thư mục `<tên>.run/`.
Khi dùng `--sample`, runner giữ thư mục này để lưu các kịch bản được chọn.

## 3. Đánh giá RAG và ASR

Mỗi phần gồm hai bước: chạy runner để tạo kết quả, rồi chấm bằng `evals/reference_eval.py`. Runner cũng in điểm
ra terminal. `<...>` là chỗ cần thay; thư mục kết quả phải là thư mục **mới**.

### 3.1. RAG — Recall@3/@5, từ chối đúng

**Lệnh mẫu:**

```powershell
python scripts/run_rag_eval.py --qa rag/qa_labeled.json --audit-evidence --call-date 2026-10-15 --model jina-v3 --mode hybrid --out <thư mục kết quả RAG>
python evals/reference_eval.py --rag <thư mục kết quả RAG>/results/rag_results.json --out <thư mục kết quả RAG>/btc-report.json
```

| Tham số | Ý nghĩa | Mặc định |
|---|---|---|
| `--qa` | File câu hỏi có nhãn | `rag/qa_labeled.json` (60 câu của BTC) |
| `--out` | Thư mục kết quả, chứa `results/rag_results.json` | `outputs/rag/eval/<model>-<mode>-<thời gian>` |
| `--model`, `--mode` | Encoder và cách xếp hạng | `jina-v3`, `hybrid` |
| `--call-date` | Ngày nghiệp vụ để lọc phiên bản chính sách | `2026-10-15` |
| `--audit-evidence` | Xuất thứ hạng ID metadata cho phép chấm cả câu restricted/abstain; không đưa nội dung restricted vào câu trả lời | Tắt (public ranking) |

Lệnh scorer RAG độc lập không cần trace agent. Scorer đọc labels BTC chuẩn tại `rag/qa_labeled.json`,
nên `--qa` phải là chính file này để manifest, nhãn và phép chấm cùng một bộ. Runner lưu metric tại
`scores.json`; scorer tạo báo cáo kiểm tra tại đường dẫn `--out`.

**Ví dụ** với bộ câu hỏi của BTC:

```powershell
python scripts/run_rag_eval.py --qa rag/qa_labeled.json --audit-evidence --call-date 2026-10-15 --model jina-v3 --mode hybrid --out runs/rag-btc
python evals/reference_eval.py --rag runs/rag-btc/results/rag_results.json --out runs/rag-btc/btc-report.json
```

### 3.2. ASR — WER, CER, Entity Accuracy

**Lệnh mẫu:**

```powershell
python scripts/run_asr_eval.py --ground-truth <file ground_truth.json> --audio-dir <thư mục audio> --out <thư mục kết quả ASR>
python evals/reference_eval.py --asr <thư mục kết quả ASR> --out <file báo cáo BTC>
```

Audio đặt phẳng trong một thư mục, **tên file trùng ID trong ground truth** (`D01.wav`, `S001-1.wav`…),
mỗi ID một file.

| Tham số | Ý nghĩa |
|---|---|
| `--ground-truth` | File transcript chuẩn + entity, định dạng `dataset/btc/asr/ground_truth.json` |
| `--audio-dir` | Thư mục chứa file audio (`.wav`, `.mp3`…) |
| `--out` | Thư mục kết quả **chưa tồn tại**; chứa `hypotheses.json`, `ground_truth.json`, `report.json` |
| `--sample-size N` | Chọn ngẫu nhiên N file (tùy chọn) |
| `--ids ID1 ID2` | Chỉ chạy các ID này (tùy chọn) |

**Ví dụ:**

```powershell
# Audio BTC
python scripts/run_asr_eval.py --ground-truth dataset/btc/asr/ground_truth.json --audio-dir dataset/btc/asr/synthetic_audio --out runs/asr-btc
python evals/reference_eval.py --asr runs/asr-btc --out runs/asr-btc/btc-report.json

# 20 file ngẫu nhiên của Team set (audio tải và giải nén theo dataset/generated/README.md)
python scripts/run_asr_eval.py --ground-truth dataset/generated/asr/ground_truth.json --audio-dir dataset/generated/asr/audio/clean --sample-size 20 --out runs/asr-team
```

### 3.3. Chấm gộp Agent + RAG + ASR vào một report

```powershell
python evals/reference_eval.py --scenarios <thư mục kịch bản> --trace <trace full.jsonl> --baseline <trace baseline.jsonl> --rag <thư mục kết quả RAG>/results/rag_results.json --asr <thư mục kết quả ASR> --out <file report.json>
```

Tùy chọn khác và cách đọc kết quả: [docs/run-eval.md](docs/run-eval.md).

## 4. Chạy demo

Hai biến `API_CHAT_DB` và `API_MEMORY_DB` trong `.env.example` bật hội thoại và bộ nhớ. Nếu đang dùng
`.env` từ phiên bản cũ, chép hai dòng này vào file hiện tại khi chúng còn thiếu.

Một lệnh, một cổng — FastAPI phục vụ cả API và giao diện Customer Operations trong `frontend/`:

```powershell
uv run --no-sync python -m ecommerce_callcenter_agent.main      # http://127.0.0.1:8000
```

| Địa chỉ | Dùng cho |
|---|---|
| http://127.0.0.1:8000/workspace | Giao diện nhân viên (hội thoại, hàng đợi, audio, cải tiến) |
| http://127.0.0.1:8000/chat | Giao diện khách |
| http://127.0.0.1:8000/docs | OpenAPI |

Giao diện gọi API cùng origin nên không cần `API_CORS_ORIGINS` và không cần server tĩnh riêng.
Chi tiết trong [frontend/README.md](frontend/README.md).

Giao diện Streamlit cũ vẫn chạy được, ở terminal thứ hai:

```powershell
uv run streamlit run apps/streamlit_app.py            # giao diện Streamlit, http://localhost:8501
```

| Trang | Dùng cho |
|---|---|
| `/` | Workspace telesale: hội thoại, Call Brief, hồ sơ, dòng thời gian bộ nhớ, hàng chờ bàn giao |
| `/khach-hang` | Đóng vai khách nhắn tin theo kênh |
| `/ghi-am` | Tải file ghi âm → ASR → transcript và thông tin trích xuất |
| `/hieu-qua` | Báo cáo đánh giá và ước lượng tác động |

Kịch bản demo (mục C.6 của đề):

1. **Cuộc 1:** khách hỏi lần đầu, được tư vấn, báo giá + khuyến mãi, hẹn "để hỏi người nhà".
2. **Cuộc 2** (cùng SĐT): hệ thống nhận diện khách, hiện Call Brief, mở đầu bằng xác nhận tiếp
   nối, không hỏi lại thông tin đã có, và chốt đơn.
3. **Cuộc 3:** khách gọi lại đổi size / hỏi vận đơn — hệ thống biết đơn nào và cập nhật bộ nhớ.

Không cần giao diện: `uv run python scripts/chat_memory.py --db runs/demo/memory.sqlite3`
(thêm `--baseline` để chạy không bộ nhớ).

### Gọi hotline bằng giọng (voice realtime, M2)

Cài thư viện voice (`uv sync --extra tts --extra voice`) rồi chạy `uv run --no-sync python scripts/setup.py` như mục 1: bước `voice` tải STT
Zipformer (~100 MB) và giọng nói ZeroTTS (~1 GB) một lần rồi nạp thử cả hai (server không tự tải model). Chỉ muốn làm riêng phần voice:

```powershell
.\.venv\Scripts\python.exe scripts/voice/setup_models.py        # tải và kiểm; --check chỉ kiểm
```

Chạy như trên (`python -m ecommerce_callcenter_agent.main`). Model STT/TTS nạp ngầm lúc khởi động, rồi vài phút
tổng hợp sẵn các câu đệm; cuộc gọi đầu tiên chờ đến lúc đó. Mở **http://127.0.0.1:8000/chat**, chọn kênh Hotline,
bấm **Gọi hotline**:

- **Micro** nói trực tiếp, hoặc **File kịch bản** phát một file audio vào cuộc gọi; hoặc "Nói bằng chữ".
- Giọng bot phát lại qua WebRTC; chen lời được; bot tự nói "dạ" khi bạn nói dài.
- Nhân viên mở **/workspace/calls/<mã cuộc gọi>** (một tab khác): Call Brief, transcript, độ trễ từng lượt; khi bot
  chuyển máy thì **Nhận cuộc gọi**, gõ hoặc nói bằng micro; copilot cảnh báo giá sai kèm giá đúng.

Một máy: hai tab trình duyệt trên localhost (tai nghe để khỏi vọng). Hai máy trong cùng mạng: máy thứ hai phải truy cập
qua HTTPS hoặc `localhost` để trình duyệt cho dùng micro. Khác mạng: đặt `calls.ice_servers` trong `configs/voice.yaml`
(STUN/TURN). Không có model giọng nói, các endpoint âm thanh trả 503 `voice_unavailable`; cuộc gọi bằng chữ vẫn chạy.

Đo độ trễ (TTFA) bằng khách ảo qua WebRTC thật, ghi `runs/voice/<tên>/turns.jsonl`, rồi báo cáo:

```powershell
.\.venv\Scripts\python.exe -m ecommerce_callcenter_agent.voice.loopback --scenarios-dir dataset/generated/test_set/public --total-turns 110 --concurrency 2 --noise-ratio 0.25 --env-file .env --out runs/voice/ten-lan-chay
.\.venv\Scripts\python.exe scripts/voice/latency_report.py runs/voice/ten-lan-chay
```

Chi tiết thiết kế và số đo: [VOICE_REALTIME_DESIGN.md](docs/VOICE_REALTIME_DESIGN.md), benchmark hiện hành ở [BENCHMARK_VOICE.md](docs/BENCHMARK_VOICE.md).

## 5. Cải tiến theo thời gian (C.5) — Exemplar Bank

Tính năng tùy chọn, **mặc định tắt**. Cuộc gọi chốt đơn thành công (có `order_id` thật) và đạt bộ
chấm được LLM rút thành ví dụ hội thoại (đã che PII); người duyệt approve/reject; ví dụ được duyệt gom
thành release bất biến; agent chỉ dùng ví dụ của release được ghim lúc khởi động. Dùng SQLite riêng
(`C5_DB_PATH` hoặc `API_IMPROVEMENT_DB`), tách khỏi bộ nhớ khách và hội thoại.

```powershell
python -m ecommerce_callcenter_agent.improvement.cli --db <file .sqlite3> proposal list
python -m ecommerce_callcenter_agent.improvement.cli --db <file .sqlite3> proposal approve <id> --reason "<lý do>"
python -m ecommerce_callcenter_agent.improvement.cli --db <file .sqlite3> release create <tên> --approved-proposals <id>
python -m ecommerce_callcenter_agent.improvement.cli --db <file .sqlite3> release rollback --to baseline --reason "<lý do>"
```

Quy trình đầy đủ (chạy cảnh dev, sinh đề xuất, đo vòng 0 / vòng 1):
[docs/C5_IMPROVEMENT.md](docs/C5_IMPROVEMENT.md) · thí nghiệm 65 kịch bản:
[docs/C5_EXPANDED_EXPERIMENT.md](docs/C5_EXPANDED_EXPERIMENT.md) · kết quả và giới hạn:
[docs/ISSUE_23_HANDOFF.md](docs/ISSUE_23_HANDOFF.md). Đây là thí nghiệm riêng, khác phép so sánh
`full` / `baseline_no_memory` ở mục 2.

## 6. Kiến trúc tóm tắt

```mermaid
flowchart LR
    K["Khách<br/>hotline · Fanpage · Zalo"] --> P["Perceive<br/>chuẩn hóa · ITN · trích xuất"]
    P --> I["Nhận diện<br/>SĐT · FB ID · Zalo ID"]
    I --> R["Truy hồi<br/>bộ nhớ + chính sách → Call Brief"]
    R --> O["Lập kế hoạch<br/>LLM + guardrail"]
    O --> T["Tool MCP<br/>CRM · catalog · giá · đơn"]
    T --> O
    O --> A["Trả lời"] --> M["Ghi nhớ có chọn lọc"]
```

| Thành phần | Công nghệ |
|---|---|
| Harness | LangGraph, routing bằng code + một LLM trung tâm (qua LiteLLM) |
| Tích hợp nghiệp vụ | MCP (FastMCP): `mcp-memory`, `mcp-commerce`, `mcp-rag` |
| Bộ nhớ | SQLite — Profile, Episodic, Journey, giá đã báo |
| RAG chính sách | BM25 mỗi lượt + Jina v3 Hybrid cho tool `policy.search` |
| ASR | faster-whisper `small`, chạy local |
| Ứng dụng | FastAPI + Streamlit |

Chi tiết: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## 7. Cấu trúc thư mục

```text
.
├── run_eval.py              # Xuất trace full / baseline theo định dạng BTC
├── src/ecommerce_callcenter_agent/
│   ├── agent/               # Harness: runtime, graph, Call Brief, guard nội dung
│   ├── perception/ audio/   # Chuẩn hóa tiếng Việt, ITN, trích xuất; ASR, tách người nói
│   ├── identity/ memory/    # Nhận diện khách; bộ nhớ dài hạn
│   ├── rag/                 # Index và truy hồi chính sách
│   ├── guardrails/          # Input / Action / Result / Output guard, PII
│   ├── improvement/         # C.5 Exemplar Bank: feedback, đề xuất, duyệt, release
│   ├── mcp_servers/ tools/  # MCP servers và client
│   ├── evaluation/          # Runner, trích questions/claims cho trace
│   ├── llm/ prompts/        # LiteLLM client; system prompt
│   └── api/ chat/           # FastAPI, hội thoại và bàn giao
├── apps/                    # Giao diện Streamlit
├── configs/                 # model.yaml, mcp.json, từ điển ASR
├── dataset/
│   ├── btc/                 # Dữ liệu BTC (giữ nguyên, để tham khảo)
│   ├── genaration/          # Pipeline sinh dữ liệu
│   └── generated/           # Hội thoại, ground truth ASR, bộ test của team
├── evals/                   # Bộ chấm dùng cho dự án (reference_eval), rubric, audit kịch bản
├── rag/                     # Nhãn câu hỏi RAG mà evals/reference_eval.py đọc
├── scripts/                 # setup, đánh giá RAG/ASR, chat terminal
│   ├── dataset/             # Sinh và kiểm định dataset
│   └── dev/                 # Công cụ phân tích khi phát triển
├── tests/
└── docs/
```

## 8. Kiểm thử

```powershell
uv run python -m unittest discover -s tests -t .
```

Test chạy offline, không gọi API.

Process con (MCP server, helper của test) tự tắt theo process đã tạo ra nó, kể cả khi
dừng bằng Ctrl+C, đóng terminal hay bị kill. Để dọn process còn sót từ trước:

```powershell
uv run python scripts/dev/cleanup.py --dry-run   # chỉ liệt kê
uv run python scripts/dev/cleanup.py             # tắt hết process của dự án
```

## 9. Ràng buộc

- **Không fine-tune model.** Cải tiến đến từ dữ liệu, bộ nhớ, prompt và cách điều phối.
- **Không dùng ghi âm khách hàng thật.** Hội thoại và audio sinh bằng LLM + TTS; danh tính khách
  lấy từ CRM seed giả lập của BTC.
- **PII** được token hóa trước khi gửi ra model ngoài; log và trace đã che.
- **Agent không giả là người thật** khi khách hỏi trực tiếp.
- **Giá và khuyến mãi chỉ lấy từ tool**; câu trả lời có con số không có nguồn bị chặn.

## 10. Tài liệu

| | |
|---|---|
| [SETUP.md](docs/SETUP.md) | Cài đặt chi tiết, model, offline, biến môi trường, xử lý lỗi |
| [run-eval.md](docs/run-eval.md) | Đánh giá Agent / RAG / ASR chi tiết |
| [MEMORY.md](docs/MEMORY.md) · [RAG.md](docs/RAG.md) · [tool_contract.md](docs/tool_contract.md) | Bộ nhớ, RAG, schema tool |
| [ASR_AND_EVAL_ARCHITECTURE.md](docs/ASR_AND_EVAL_ARCHITECTURE.md) · [evaluation-trace-flow.md](docs/evaluation-trace-flow.md) | ASR, cách chấm, trace |
| [BENCHMARK.md](docs/BENCHMARK.md) / [ASR_BENCHMARK.md](docs/ASR_BENCHMARK.md) / [BENCHMARK_VOICE.md](docs/BENCHMARK_VOICE.md) | Kết quả đo agent, ASR, voice |
| [BTC_REACHABILITY_AUDIT.md](docs/BTC_REACHABILITY_AUDIT.md) | Kịch bản mẫu nào đạt được về mặt dữ liệu |
| [dataset_generation.md](docs/dataset_generation.md) | Sinh dataset chi tiết |
| [dataset/btc/README.md](dataset/btc/README.md) | Dữ liệu và quy trình chấm của BTC |
| [C5_IMPROVEMENT.md](docs/C5_IMPROVEMENT.md) · [ISSUE_23_HANDOFF.md](docs/ISSUE_23_HANDOFF.md) | Cơ chế cải tiến C.5: vận hành, kết quả |
| [CONTRIBUTING.md](docs/CONTRIBUTING.md) | Quy tắc đóng góp |

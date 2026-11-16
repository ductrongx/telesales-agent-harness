# E-commerce Call Center Agent

Harness Agent hỗ trợ Call Center bán hàng online (Telesale) bằng tiếng Việt. Agent **nhớ khách
xuyên phiên và xuyên kênh** (hotline, Fanpage, Zalo OA): khách gọi lại được nhận diện, Call Brief
được nạp trước khi trả lời, agent mở đầu bằng xác nhận tiếp nối thay vì hỏi lại từ đầu. Giá và
khuyến mãi luôn lấy từ tool. Hệ thống tự đo mình so với baseline không có bộ nhớ.

Dự án cuối kỳ SUDO CODE 2026 — Vòng 1.

| Tài liệu nộp BTC | |
|---|---|
| [Tài liệu kiến trúc](docs/ARCHITECTURE.md) | Sơ đồ hệ thống, vòng lặp harness, thiết kế bộ nhớ, danh sách tool, quyết định thiết kế |
| [Mô tả dataset](docs/DATASET.md) | Cách sinh, phân bố, hạn chế, xử lý thông tin cá nhân |
| [Báo cáo đánh giá](docs/EVALUATION_REPORT.md) | Bảng chỉ số, so sánh baseline, trước/sau cải tiến, phân tích lỗi |
| Video demo | _(link điền sau)_ |
| Slide | _(link điền sau)_ |

---

## 1. Tổng quan

```mermaid
flowchart LR
    K["Khách<br/>hotline · Fanpage · Zalo"] --> P["Perceive<br/>chuẩn hóa · ITN · trích xuất"]
    P --> I["Nhận diện khách<br/>SĐT · FB ID · Zalo ID"]
    I --> R["Truy hồi<br/>bộ nhớ + chính sách → Call Brief"]
    R --> O["Lập kế hoạch<br/>LLM + guardrail"]
    O --> T["Gọi tool MCP<br/>CRM · catalog · giá · đơn"]
    T --> O
    O --> A["Trả lời khách"]
    A --> M["Ghi nhớ có chọn lọc"]
```

| Thành phần | Công nghệ |
|---|---|
| Harness agent | LangGraph (Python), routing bằng code + một LLM trung tâm |
| LLM | Qua LiteLLM, cấu hình ở `configs/model.yaml` |
| Tích hợp nghiệp vụ | MCP (FastMCP): `mcp-memory`, `mcp-commerce`, `mcp-rag` |
| Bộ nhớ | SQLite (Profile, Episodic, Journey, giá đã báo) + Mem0 tùy chọn |
| RAG chính sách | BM25 có liên kết (tự động mỗi lượt) + Jina v3 Hybrid trên CPU (tool `policy.search`) |
| ASR | faster-whisper `small` chạy local |
| Ứng dụng | FastAPI + Streamlit |
| Đánh giá | `run_eval.py` xuất trace, chấm bằng `reference_eval.py` của BTC |

---

## 2. Cài đặt

**Yêu cầu:** Windows/Linux/macOS, Python 3.12, [uv](https://docs.astral.sh/uv/), API key của
một LLM provider (mặc định OpenAI).

```powershell
git clone <repo-url>
cd ecommerce-callcenter-agent

# Cài thư viện (rag-e5: model RAG chính sách; audio: ASR local)
uv sync --extra rag-e5 --extra audio

# Cấu hình API key
Copy-Item .env.example .env      # Linux/macOS: cp .env.example .env
# Mở .env, điền OPENAI_API_KEY (và key của model dự phòng nếu dùng)
```

| Extra tùy chọn | Dùng cho |
|---|---|
| `rag-e5` | Model embedding cho RAG chính sách (**cần cho agent**) |
| `audio` | ASR local bằng faster-whisper |
| `audio-diarization` / `audio-pyannote` | Tách người nói |
| `mem0` | Tầng recall ngữ nghĩa Mem0 |
| `tts` | Sinh audio dataset (chỉ khi tái tạo dữ liệu) |

## 3. Khởi tạo dữ liệu và tải model

### 3.1. Dựng index chính sách (bắt buộc)

Dữ liệu BTC (catalog, khuyến mãi, chính sách, CRM seed) và dataset của team đã có sẵn trong repo.
Chỉ cần dựng index chính sách một lần:

```powershell
uv run python -X utf8 scripts/ingest_policy.py
```

Lệnh này đọc `dataset/btc/policy/` và ghi `outputs/rag/index.json`. Không cần model.

### 3.2. Tải model

Repo **không chứa model** (bị gitignore vì dung lượng). LLM gọi qua API nên không cần tải; các
model chạy local như sau:

| Model | Dùng cho | Dung lượng | Cần khi | Cách tải |
|---|---|---|---|---|
| **Jina Embeddings v3** (`jinaai/jina-embeddings-v3`, revision cố định) | Tool `policy.search` — tìm chính sách theo ngữ nghĩa | ~1,1 GB + PyTorch | **Chạy agent (eval, demo)** | `download_models.py` hoặc ZIP offline |
| **faster-whisper `small`** (`Systran/faster-whisper-small`) | ASR tiếng Việt | ~0,5 GB | Xử lý file ghi âm, đánh giá WER/CER | `download_models.py` |
| sherpa-onnx (pyannote-segmentation-3.0 + titanet-small) | Tách người nói (mặc định) | ~45 MB | Chỉ khi bật diarization | `download_models.py --all` |
| pyannote speaker-diarization-3.1 | Tách người nói (thay thế) | — | Chỉ khi chọn backend pyannote | `scripts/download_diarization_models.py --backend pyannote` (cần `HF_TOKEN` đã chấp nhận điều khoản) |
| BGE-M3 (`BAAI/bge-m3`) | Encoder RAG thay thế, để so sánh | ~4,3 GB | Không bắt buộc | ZIP offline (`-BgeZip`) |
| ZeroTTS + 5 voice pack clone | Sinh audio dataset | ~1 GB | Chỉ khi tái tạo dataset | Xem [docs/dataset_generation.md §8](docs/dataset_generation.md) |

Truy hồi chính sách **tự động** mỗi lượt dùng BM25 (`SUDO_POLICY_MODE=linked`), không cần model.

**Tóm tắt cho người chấm:** chạy eval chỉ cần **API key + Jina v3**. Không tải được Jina thì dùng
Cách 3 bên dưới. Whisper chỉ cần khi chấm ASR.

**Cách 1 — tải tự động (cần mạng, khuyên dùng):**

```powershell
uv run python -X utf8 scripts/download_models.py          # Jina v3 + Whisper small
uv run python -X utf8 scripts/download_models.py --all    # thêm model tách người nói
uv run python -X utf8 scripts/download_models.py --check  # kiểm tra model đã có, không tải
```

Script nạp model bằng đúng code runtime dùng, nên model tải xong nằm đúng chỗ runtime tìm. Jina lưu
ở `data/rag/models/`, Whisper ở cache Hugging Face của máy. Nếu bỏ qua bước này, model sẽ tự tải ở
lần dùng đầu tiên (lượt đó chậm vài phút).

**Cách 2 — cài offline từ gói ZIP** (máy không vào được Hugging Face):

1. Tải `sudo-jina-v3-cpu.zip` từ _(link Drive điền sau)_, đặt ở thư mục gốc repo, không giải nén.
2. Chạy:
   ```powershell
   .\scripts\setup_offline_rag_models.ps1 -JinaZip .\sudo-jina-v3-cpu.zip
   ```
3. Whisper offline: chép thư mục model faster-whisper vào máy rồi trỏ `API_ASR_MODEL` (hoặc
   `--asr-model` của `run_asr_eval.py`) tới thư mục đó.

Chi tiết: [docs/RAG.md](docs/RAG.md).

**Cách 3 — chạy không cần model nào** (chỉ cần API key LLM): thêm vào `.env`

```dotenv
SUDO_RAG_MCP_MODEL=linked
```

Tool `policy.search` chuyển sang BM25, không cần PyTorch. Hệ thống vẫn chạy đủ chức năng nhưng tìm
chính sách kém hơn Jina (xem [docs/RAG.md](docs/RAG.md)), nên **số đánh giá có thể khác** cấu hình
mặc định. Khi so sánh baseline với full, hai bên phải cùng một cấu hình.

### 3.3. Dữ liệu không nằm trong git

| Dữ liệu | Vị trí khi giải nén | Tải ở |
|---|---|---|
| 100 file audio của team (WAV, ~450 MB) | `dataset/generated/audio_zerotts/cloned/` | [Google Drive](https://drive.google.com/drive/folders/1rox2A3FAajEIlRGcWF7OzLOwRe2MW5Rd?usp=sharing) |
| Gói model offline Jina v3 | thư mục gốc repo (`sudo-jina-v3-cpu.zip`) | _(link Drive điền sau)_ |

Transcript, ground truth ASR và bộ test đều đã có trong git; audio chỉ cần khi chạy ASR trên dữ
liệu của team.

### 3.4. Tái tạo dataset (không bắt buộc)

Cần API key; xem [docs/DATASET.md §6](docs/DATASET.md#6-tái-tạo-dữ-liệu).

---

## 4. Chạy đánh giá

Ba phần đánh giá độc lập, cùng chấm bằng bộ chấm của BTC (`dataset/btc/eval/reference_eval.py`):

| Phần | Script xuất kết quả | Chỉ số | Cần |
|---|---|---|---|
| [4.1 Agent](#41-agent-lệnh-chấm-chéo-của-btc) | `run_eval.py` | RQR, CCR, TSR, Hallucination, so baseline | API key + Jina v3 |
| [4.2 RAG](#42-rag-chính-sách) | `scripts/run_rag_eval.py` | Recall@k, multi-hop, từ chối đúng | Jina v3 (không cần API key) |
| [4.3 ASR](#43-asr-wer--cer--entity-accuracy) | `scripts/run_asr_eval.py` | WER, CER, Entity Accuracy | Whisper + audio + API key (trích entity) |

Lệnh chấm gộp cả ba vào một report: [4.4](#44-chấm-gộp-một-report).

### 4.1. Agent (lệnh chấm chéo của BTC)

**Bước 1 — xuất trace cho hai cấu hình** trên cùng bộ test:

```powershell
python run_eval.py --scenarios <dir> --config full --out full.jsonl
python run_eval.py --scenarios <dir> --config baseline_no_memory --out baseline.jsonl
```

- `<dir>`: thư mục kịch bản theo định dạng `dataset/btc/test_set/public_sample/`.
- `full`: có bộ nhớ xuyên phiên. `baseline_no_memory`: mỗi cuộc gọi độc lập. Hai cấu hình dùng
  cùng runtime, model, prompt và tool — **chỉ khác ở việc nạp bộ nhớ phiên trước**.
- Trace ghi đúng file `--out`. Manifest, DB bộ nhớ và bằng chứng gán nhãn nằm ở thư mục cạnh đó
  (`full.run/`, `baseline.run/`). Mỗi lần chạy cần một tên file mới.
- Chạy từ thư mục gốc repo, trong môi trường đã `uv sync` (hoặc thêm `uv run` trước `python`).

**Bước 2 — chấm điểm** bằng bộ chấm của BTC (in bảng A.6):

```powershell
python dataset/btc/eval/reference_eval.py --scenarios <dir> --trace full.jsonl --baseline baseline.jsonl
```

Ví dụ trên 7 kịch bản mẫu của BTC:

```powershell
python run_eval.py --scenarios dataset/btc/test_set/public_sample --config full --out runs/sample/full.jsonl
python run_eval.py --scenarios dataset/btc/test_set/public_sample --config baseline_no_memory --out runs/sample/baseline.jsonl
python dataset/btc/eval/reference_eval.py --scenarios dataset/btc/test_set/public_sample --trace runs/sample/full.jsonl --baseline runs/sample/baseline.jsonl
```

| Tùy chọn khác của `run_eval.py` | Ý nghĩa |
|---|---|
| `--configs full baseline_no_memory --out <thư mục>` | Chạy cả hai cấu hình một lần, trace ghi vào thư mục |
| `--workers N` | Chạy N kịch bản song song mỗi cấu hình (mỗi kịch bản một commerce server riêng) |
| `--model <alias>` | Alias model trong `configs/model.yaml` (mặc định `fast`) |

Bộ test của team: `dataset/generated/test_set/public/` (51 kịch bản) và `.../private/` (12 kịch bản).

### 4.2. RAG chính sách

Chạy 60 câu hỏi có nhãn của BTC (`dataset/btc/rag/qa_labeled.json`) qua đúng pipeline tìm kiếm của
agent. Runner tự dựng lại index, nạp model một lần, in điểm ra terminal và ghi
`results/rag_results.json` theo định dạng bộ chấm BTC.

```powershell
python -X utf8 scripts/run_rag_eval.py --model jina-v3 --mode hybrid --out runs/rag
python dataset/btc/eval/reference_eval.py --scenarios dataset/btc/test_set/public_sample --trace runs/sample/full.jsonl --rag runs/rag/results/rag_results.json
```

- Bộ chấm BTC bắt buộc có `--scenarios` và `--trace`, nên lệnh chấm RAG dùng kèm trace của 4.1.
- So sánh encoder khác: `--model bge-m3`; `--mode dense|hybrid`.
- Mặc định ngày nghiệp vụ `--call-date 2026-10-15`, top 5. Chi tiết và kết quả đã đo:
  [docs/RAG.md](docs/RAG.md).

### 4.3. ASR (WER / CER / Entity Accuracy)

**Chuẩn bị** (một lần):

```powershell
uv sync --extra rag-e5 --extra audio --extra audio-diarization
uv run python -X utf8 scripts/download_models.py --all   # Whisper small + model tách người nói
```

Audio đặt phẳng trong một thư mục, **tên file trùng ID trong ground truth** (`D01.wav`,
`S001-1.wav`…), mỗi ID một file.

**Chạy trên audio của BTC** (BTC phát audio ngày chấm):

```powershell
python -X utf8 scripts/run_asr_eval.py --ground-truth dataset/btc/asr/ground_truth.json --audio-dir dataset/btc/asr/audio --out runs/asr-btc
```

**Chạy trên audio của team** (100 file, tải ở [3.3](#33-dữ-liệu-không-nằm-trong-git)):

```powershell
# Toàn bộ 100 file
python -X utf8 scripts/run_asr_eval.py --ground-truth dataset/generated/asr/ground_truth.json --audio-dir dataset/generated/audio_zerotts/cloned --out runs/asr-team
# Ngẫu nhiên 20 file (đề yêu cầu báo cáo trên ≥ 20 file)
python -X utf8 scripts/run_asr_eval.py --ground-truth dataset/generated/asr/ground_truth.json --audio-dir dataset/generated/audio_zerotts/cloned --sample-size 20 --out runs/asr-team-20
```

Runner dùng **cùng pipeline với tính năng tải file ghi âm** của ứng dụng: Whisper → tách người nói →
sửa tên sản phẩm → ITN → trích entity. Kết quả trong `--out`:

| File | Nội dung |
|---|---|
| `report.json` | WER/CER chính, WER/CER của ASR thô (baseline), Entity Accuracy, độ phủ |
| `hypotheses.json`, `ground_truth.json` | Cặp file cho bộ chấm BTC (`--asr`) |
| `baseline/` | Cặp chấm ASR thô, chưa sửa tên sản phẩm |
| `perception.json` | Transcript đã ITN và entity đã trích (đã che PII) |
| `run.json` | Cấu hình, số file hoàn tất / lỗi |

`--out` phải là thư mục **chưa tồn tại**. Tùy chọn: `--ids S001-1 S002-3` (chọn file), `--asr-model <tên hoặc thư mục local>`,
`--device cuda`, `--workers N`, `--diarization-backend sherpa-onnx|pyannote`.
WER/CER chấm trên transcript **trước ITN**; quy tắc chuẩn hóa:
[docs/ASR_AND_EVAL_ARCHITECTURE.md §6](docs/ASR_AND_EVAL_ARCHITECTURE.md).

### 4.4. Chấm gộp một report

```powershell
python dataset/btc/eval/reference_eval.py `
  --scenarios <dir> `
  --trace full.jsonl --baseline baseline.jsonl `
  --rag runs/rag/results/rag_results.json `
  --asr runs/asr-btc `
  --out report.json
```

Hướng dẫn chi tiết từng phần: [docs/run-eval.md](docs/run-eval.md).

---

## 5. Chạy ứng dụng (demo)

Hai terminal, từ thư mục gốc repo. Bật bộ nhớ và chat bằng cách thêm vào `.env`:

```dotenv
API_MEMORY_DB=data/memory.sqlite3
API_CHAT_DB=data/chat.sqlite3
```

```powershell
# Terminal 1 — backend (http://127.0.0.1:8000, Swagger tại /docs)
uv run python -m ecommerce_callcenter_agent.main

# Terminal 2 — giao diện
uv run streamlit run apps/streamlit_app.py
```

| Trang | Dùng cho |
|---|---|
| `http://localhost:8501/` | Workspace telesale: hội thoại, Call Brief, hồ sơ, dòng thời gian bộ nhớ, hàng chờ bàn giao |
| `http://localhost:8501/khach-hang` | Đóng vai khách nhắn tin theo kênh |
| `http://localhost:8501/ghi-am` | Tải file ghi âm → ASR local → transcript và thông tin trích xuất |
| `http://localhost:8501/hieu-qua` | Báo cáo đánh giá và ước lượng tác động |

**Kịch bản demo** (mục C.6 của đề):

1. **Cuộc 1:** khách liên hệ lần đầu, được tư vấn, báo giá + khuyến mãi, hẹn "để hỏi người nhà".
2. **Cuộc 2** (cùng SĐT, vài ngày sau): hệ thống nhận diện khách, hiện Call Brief, mở đầu bằng xác
   nhận tiếp nối, không hỏi lại thông tin đã có, và chốt đơn.
3. **Cuộc 3** (M2): khách gọi lại đổi size / hỏi vận đơn — hệ thống biết đơn nào và cập nhật bộ nhớ.

Chat trong terminal, không cần giao diện:

```powershell
uv run python -X utf8 scripts/chat_memory.py --db runs/demo/memory.sqlite3            # có bộ nhớ
uv run python -X utf8 scripts/chat_memory.py --db runs/demo/memory.sqlite3 --baseline # không bộ nhớ
```

### Biến môi trường chính

| Biến | Mặc định | Ý nghĩa |
|---|---|---|
| `OPENAI_API_KEY` | — | Key cho model trong `configs/model.yaml` |
| `API_MODEL` | `fast` | Alias model runtime |
| `API_MEMORY_DB` | tắt | File SQLite bộ nhớ dài hạn; bỏ trống = chạy như baseline |
| `API_CHAT_DB` | tắt | File SQLite hội thoại/bàn giao (khác file bộ nhớ) |
| `API_AGENT_TIMEOUT` | `120` | Ngân sách thời gian mỗi lượt (giây) |
| `API_ASR_MODEL` | `small` | Model Whisper hoặc thư mục weights local |
| `SUDO_MEM0_RUNTIME` | `0` | `1` để bật tầng semantic Mem0 |

Danh sách đầy đủ: `.env.example`.

---

## 6. Cấu trúc thư mục

```text
.
├── run_eval.py                 # Xuất trace full / baseline theo định dạng BTC
├── src/ecommerce_callcenter_agent/
│   ├── agent/                  # Harness: runtime, graph, nodes, Call Brief, guard nội dung
│   ├── perception/             # Chuẩn hóa tiếng Việt, ITN, trích xuất intent/entity
│   ├── audio/                  # ASR local, diarization, sửa tên sản phẩm
│   ├── identity/               # Nhận diện khách qua CRM
│   ├── memory/                 # Bộ nhớ dài hạn: ghi L1–L5, recall, TTL, xóa
│   ├── rag/                    # Index và truy hồi chính sách
│   ├── guardrails/             # Input / Action / Result / Output guard, PII
│   ├── mcp_servers/            # mcp-memory, mcp-commerce, mcp-rag
│   ├── tools/                  # MCP client
│   ├── evaluation/             # Runner, trích questions/claims cho trace
│   ├── llm/                    # LiteLLM client và router
│   ├── api/ · chat/            # FastAPI và dịch vụ chat/bàn giao
│   └── prompts/                # System prompt
├── apps/                       # Giao diện Streamlit
├── configs/                    # model.yaml, mcp.json, từ điển ASR
├── dataset/
│   ├── btc/                    # Dữ liệu và bộ chấm BTC (giữ nguyên)
│   ├── genaration/             # Pipeline sinh dữ liệu
│   └── generated/              # Hội thoại, ground truth ASR, bộ test của team
├── evals/                      # Bộ chấm tham chiếu và rubric
├── scripts/                    # Khởi tạo dữ liệu, sinh dataset, eval ASR/RAG, chat terminal
├── tests/                      # Test offline
└── docs/                       # Tài liệu
```

## 7. Kiểm thử

```powershell
uv run python -X utf8 -m unittest discover -s tests -t .
```

Test chạy offline, không gọi API. Một số test cần extra tương ứng (`audio`, `mem0`).

---

## 8. Ràng buộc và an toàn

- **Không fine-tune model.** Mọi cải tiến đến từ dữ liệu, bộ nhớ, prompt và cách điều phối.
- **Không dùng ghi âm khách hàng thật.** Toàn bộ hội thoại và audio được sinh bằng LLM + TTS;
  danh tính khách lấy từ CRM seed giả lập của BTC.
- **PII:** SĐT, CCCD, địa chỉ được token hóa trước khi gửi ra model ngoài; log và trace đã che.
- **Agent không giả là người thật** khi khách hỏi trực tiếp.
- **Giá và khuyến mãi chỉ lấy từ tool**; câu trả lời có con số không có nguồn bị chặn.

## 9. Tài liệu

| Tài liệu | Nội dung |
|---|---|
| [ARCHITECTURE.md](docs/ARCHITECTURE.md) | Kiến trúc tổng thể (nộp BTC) |
| [DATASET.md](docs/DATASET.md) | Dataset (nộp BTC) |
| [EVALUATION_REPORT.md](docs/EVALUATION_REPORT.md) | Báo cáo đánh giá (nộp BTC) |
| [MEMORY.md](docs/MEMORY.md) | Bộ nhớ ba tầng chi tiết, Mem0 |
| [RAG.md](docs/RAG.md) | RAG chính sách: cài đặt, kết quả |
| [tool_contract.md](docs/tool_contract.md) | Schema tool commerce |
| [ASR_AND_EVAL_ARCHITECTURE.md](docs/ASR_AND_EVAL_ARCHITECTURE.md) | ASR, chuẩn hóa, cách tính WER/CER |
| [evaluation-trace-flow.md](docs/evaluation-trace-flow.md) | Từ kịch bản đến trace và metric |
| [run-eval.md](docs/run-eval.md) | Hướng dẫn chạy eval chi tiết |
| [dataset_generation.md](docs/dataset_generation.md) | Hướng dẫn sinh dataset chi tiết |
| [dataset/btc/README.md](dataset/btc/README.md) | Dữ liệu và quy trình chấm của BTC |
| [docs/archive/](docs/archive/) | Ghi chú phát triển, README và thiết kế cũ |
| [CONTRIBUTING.md](CONTRIBUTING.md) | Quy tắc branch, commit, PR |

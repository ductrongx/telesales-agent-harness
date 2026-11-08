# Chạy eval Agent + RAG

Chạy các lệnh PowerShell dưới đây **tại thư mục gốc repo**. Mỗi lần chạy dùng một thư mục output mới; cả hai eval và report tổng nằm trong thư mục đó.

## 1. Chuẩn bị

Cài thư viện và kích hoạt môi trường **một lần** trước khi chạy eval (không cài chung extra `tts`):
```powershell
uv sync --extra rag-e5
.\.venv\Scripts\Activate.ps1
```
Các lệnh bên dưới dùng `python` trong môi trường đã kích hoạt, không cần lặp lại `uv run` hay `--extra`.
- Cấu hình `.env` theo `.env.example`; Agent cần API key tương ứng với model trong `configs/model.yaml` (mặc định `fast` dùng `OPENAI_API_KEY`).
- RAG không cần API key; cần model Jina v3 đã cài/cache hoặc Internet để tải lần đầu. Xem [cài model RAG](RAG.md#bắt-đầu-tải-zip-và-chạy-trên-windows-cpu) nếu dùng gói offline.

```powershell
$out = "outputs/eval/$(Get-Date -Format 'yyyyMMdd-HHmmss')"
$scenarios = "dataset/btc/test_set/public_sample"
```

## 2. Eval Agent: xuất trace full và baseline

```powershell
python -X utf8 run_eval.py `
  --scenarios $scenarios `
  --out "$out/agent"
if ($LASTEXITCODE -ne 0) { throw "Eval Agent lỗi; xem $out/agent/run.json" }
```

`full` có memory; `baseline_no_memory` không có memory. Runner chỉ xuất trace, chưa chấm điểm. Muốn dùng bộ scenario khác, đổi `$scenarios` và giữ nguyên giá trị đó ở bước chấm.

## 3. Eval RAG: xuất kết quả retrieval

```powershell
python -X utf8 scripts/run_rag_eval.py `
  --qa rag/qa_labeled.json `
  --model jina-v3 --mode hybrid `
  --out "$out/rag"
if ($LASTEXITCODE -ne 0) { throw "Eval RAG lỗi; xem $out/rag/run.json" }
```

Runner tự ingest policy, chạy QA và in điểm RAG ra terminal; chưa lưu report điểm. Chỉ chấm tiếp khi **cả hai** file `agent/run.json` và `rag/run.json` có `status: completed`.

## 4. Chạy reference: lưu report tổng

```powershell
python -X utf8 evals/reference_eval.py `
  --scenarios $scenarios `
  --trace "$out/agent/full.jsonl" `
  --baseline "$out/agent/baseline_no_memory.jsonl" `
  --rag "$out/rag/results/rag_results.json" `
  --out "$out/report.json"
if ($LASTEXITCODE -ne 0) { throw "Chấm reference lỗi" }
```

Kết quả chính:

| Đường dẫn trong `$out` | Nội dung |
|---|---|
| `agent/` | Trace full/baseline, bằng chứng trích nhãn, memory DB và manifest |
| `rag/` | `labels/qa_labeled.json`, `results/rag_results.json` và manifest |
| **`report.json`** | Điểm Agent (`system`, `baseline`, `comparison`) và RAG (`rag`) |

Reference chỉ chấm artifact, không chạy lại Agent/model. Nó đọc labels cố định tại `rag/qa_labeled.json`, nên phải giữ cùng bộ QA với bước 3. Report này không gồm ASR/TTS hay LLM-judge chất lượng câu trả lời; RAG chỉ chấm retrieval và abstain.

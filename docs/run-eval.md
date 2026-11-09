# Chạy eval Agent, RAG và ASR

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

## 5. Eval ASR offline: audio → hypotheses → điểm

Cài thêm dependency audio vào môi trường dự án:

```powershell
uv sync --extra rag-e5 --extra audio
```

Runner dùng **cùng `AudioPipeline` với ứng dụng**: Whisper local → chuẩn hóa hệ thống/ITN và token hóa PII → model extract → giải token số điện thoại bằng vault local. Cần API key cho model extraction trong `.env`; model Whisper có thể tải lần đầu hoặc truyền đường dẫn local bằng `--asr-model`.

Chuẩn bị audio theo tên ID ground truth, ví dụ `D01.wav`, `D02.mp3`, trong một thư mục phẳng. Mỗi ID chỉ được có một file audio. Chạy bộ BTC:

```powershell
$asrOut = "outputs/asr/$(Get-Date -Format 'yyyyMMdd-HHmmss')"
python -X utf8 scripts/run_asr_eval.py `
  --ground-truth dataset/btc/asr/ground_truth.json `
  --audio-dir dataset/btc/asr/audio `
  --out $asrOut
if ($LASTEXITCODE -ne 0) { throw "Eval ASR lỗi; xem $asrOut/run.json nếu đã được tạo" }
```

Chạy một subset được chỉ định rõ trên bộ audio nhóm đã sinh:

```powershell
python -X utf8 scripts/run_asr_eval.py `
  --ground-truth dataset/generated/asr/ground_truth.json `
  --audio-dir dataset/generated/audio `
  --ids S032-3 `
  --call-date 2026-10-15 `
  --out "outputs/asr/team-S032-3-$(Get-Date -Format 'yyyyMMdd-HHmmss')"
```

`--call-date` mặc định lấy `reference_date` trong ground truth; phải truyền rõ nếu reference không có trường này. Ngày này dùng cho ITN ngày tương đối, không tự lấy ngày chạy máy. Có thể override `--asr-model`, `--device`, `--compute-type`, `--model`, `--model-config`; mặc định dùng cấu hình `API_*` của ứng dụng.

### Artifact và normalization

| File trong `--out` | Nội dung |
|---|---|
| `raw/hypotheses.json` | Transcript ASR chưa che/chưa normalize để chấm; entity từ pipeline sau ITN |
| `raw/ground_truth.json` | Bản sao reference, chỉ giữ subset nếu có `--ids` |
| `hypotheses.json` | Mapping ID → `{text, entities, turns: []}`; text đã normalize cho phép đo |
| `ground_truth.json` | Bản sao reference được normalize **cùng hàm** với hypothesis |
| `report.json` | WER/CER, entity accuracy, coverage và trạng thái; in cả ra terminal |
| `run.json` | ID được chọn, cấu hình, số completed/failed và mã lỗi an toàn |

Normalization chấm nằm riêng trong `evaluation/asr_normalize.py`: NFC, lowercase, **đưa chữ số độc lập về chữ tiếng Việt**, bỏ dấu câu và gộp khoảng trắng. Ví dụ `25` → `hai mươi lăm`, `4.890.000` → `bốn triệu tám trăm chín mươi nghìn`; chuỗi bắt đầu bằng 0 được đọc từng chữ số. Áp dụng cùng policy cho cả reference và hypothesis; không dùng ground truth để sửa transcript. Dạng thập phân được đọc với `phẩy`; không tự diễn giải ngày, thêm đơn vị tiền, hay đồng nhất mọi biến thể đọc số (`linh/lẻ`, `nghìn/ngàn`, cách đọc tiền rút gọn). Vì vậy đây không phải ITN phục vụ extraction.

Ground truth gốc không bị ghi đè, output phải là thư mục mới. Transcript đem chấm không đi qua redact PII; model extraction vẫn chỉ nhận bản token hóa. Các file output có thể chứa **PII thật**, chỉ lưu/chia sẻ trong phạm vi được phép; không đưa lên Git.

Chưa có diarization nên `turns` luôn là `[]`; metric per-turn và diarization là `null`, không giả speaker hoặc turn alignment. ID thiếu audio/xử lý lỗi vẫn có prediction rỗng để không bị scorer bỏ qua; run trả exit code 1 và report mang trạng thái failed. Subset chỉ được chọn qua `--ids`, không tự thu hẹp theo file có sẵn.

WER/CER dùng `evals/reference_eval.py::wer_cer()` trên cặp artifact đã normalize. Runner tính lại entity accuracy theo exact-match sau ITN, so mọi occurrence dự đoán với mọi giá trị reference; một giá trị khớp là đúng. Điều này tránh hạn chế của scorer hiện tại khi so predicted list như một chuỗi. Chạy scorer riêng với `--asr "$asrOut"` vẫn chấm được WER/CER, nhưng entity accuracy của scorer riêng có thể khác khi prediction chứa nhiều giá trị.


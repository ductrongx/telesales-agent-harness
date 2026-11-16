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

BTC 11/2026: mỗi call có thêm một lượt agent sau lượt khách cuối, với
`customer_text: ""`. Đây là continuation nội bộ, không phải lời khách giả hay xác
nhận mua mới. Validator/progress tính cả lượt này. Trace giữ kết quả tool thật,
kể cả `result.error` của lần tạo đơn bị từ chối; timeout chưa nhận kết quả không
được biến thành thành công/thất bại giả.

Đơn nhiều máy dùng `pricing.quote_order(lines)` và `order.create(lines=...)`.
Kiểm tra mock gốc bằng `python -X utf8 dataset/btc/eval/mock_tools.py --selftest`.
Không chỉnh file trong `dataset/btc/` hoặc `evals/` để làm điểm chấm tăng.

Kiểm chứng BTC 11/2026:
- Full regression: `python -X utf8 -m unittest discover -s tests -q` chạy 1.093
  tests, `OK (skipped=4)`. Lần kiểm chứng dùng model Hugging Face đã cache
  (`HF_HUB_OFFLINE=1`, `TRANSFORMERS_OFFLINE=1`) và giới hạn OMP/MKL một thread.
  Regression checkout ép host call ID chứa dãy số dài để bắt lỗi PII che nhầm
  liên kết nguồn báo giá, không dựa vào UUID ngẫu nhiên để tình cờ pass.
- Smoke MCP stdio thật: hai AirPure Pro được quote riêng 7.690.000 và 3.995.000
  đồng; COD bị từ chối có `result.error`, tạo lại bằng bank thành công với tổng
  11.685.000 đồng; scorer chỉ cộng đơn thành công.
- `tests/test_btc_order_integration.py` kiểm tra khách chọn bằng tên sản phẩm,
  catalog → quote_order → xác nhận thật → lượt agent cuối tạo một đơn, replay
  không tạo trùng; kiểm cả từ chối đặt hàng và memory giữ hai giá cùng SKU.
- Run provider hiện tại: `outputs/eval/btc-update-final-provider-20261110/`,
  đủ 52 dòng/config, 13 lượt agent cuối/config. Full không có lượt lỗi; baseline
  lỗi extraction ở SAMPLE-06/call_2/turn 2 do model trả entity null trái schema.
  Manifest vẫn `failed`; `report-btc.json` là điểm diagnostic của toàn bộ trace,
  không phải run nghiệm thu thành công. Không bỏ lượt lỗi hoặc lấy đáp án sửa trace.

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
uv sync --locked --extra rag-e5 --extra audio --extra audio-diarization
uv run --no-sync python scripts/download_diarization_models.py --backend sherpa-onnx
```

Runner dùng **cùng `AudioPipeline` với upload**: decode/resample/VAD → Whisper có word timestamps → diarization local → căn chỉnh thành turn → correction → bảo vệ PII/ITN → batch extraction/final guardrail. Backend mặc định sherpa-onnx CPU, model tải riêng vào `models/diarization/sherpa-onnx`; server không tự tải. Pyannote là backend tùy chọn cần extra `audio-pyannote` và setup có quyền Hugging Face. WER/CER lấy transcript sau correction, trước ITN nghiệp vụ; raw ASR là baseline riêng. Entity lấy trực tiếp từ cùng pipeline vận hành/upload, không còn extractor fuzzy riêng chỉ cho benchmark. Cần API key extraction trong `.env`; Whisper có thể tải lần đầu hoặc dùng `--asr-model` local.
Đây là đánh giá **batch recording**, có thể đọc các lượt sau trong cùng batch;
không lấy điểm đó đại diện cho causal realtime per-run. Muốn đo luồng agent,
đánh giá theo prefix đã xảy ra, không truyền tương lai vào context.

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

Bỏ cả `--ids` và `--sample-size` để chạy toàn bộ ground truth nhóm (hiện 81 ID/audio, vượt yêu cầu ≥20):

```powershell
python -X utf8 scripts/run_asr_eval.py `
  --ground-truth dataset/generated/asr/ground_truth.json `
  --audio-dir dataset/generated/audio `
  --call-date 2026-10-15 `
  --out "outputs/asr/team-full-$(Get-Date -Format 'yyyyMMdd-HHmmss')"
```

Chọn ngẫu nhiên N audio bằng `--sample-size N`, ví dụ:

```powershell
python -X utf8 scripts/run_asr_eval.py `
  --ground-truth dataset/generated/asr/ground_truth.json `
  --audio-dir dataset/generated/audio `
  --sample-size 10 `
  --call-date 2026-10-15 `
  --out "outputs/asr/team-random-$(Get-Date -Format 'yyyyMMdd-HHmmss')"
```

Chọn không lặp từ audio có ID trong ground truth, chỉ chấm reference tương ứng.
N phải lớn hơn 0 và không vượt số audio hợp lệ; không dùng cùng `--ids`.

`--call-date` ưu tiên ngày truyền rõ, sau đó `reference_date` trong ground truth; nếu không có cả hai thì mặc định ngày quy ước BTC **2026-10-15**. Ngày này chỉ dùng cho ITN nghiệp vụ/extraction, không dùng để đổi ngày tương đối trong text chấm WER/CER. Có thể override `--asr-model`, `--device`, `--compute-type`, `--model`, `--model-config`; mặc định dùng cấu hình `API_*` của ứng dụng.
`--diarization-backend`, `--diarization-model-dir`, `--diarization-device`,
`--diarization-num-speakers` và `--extraction-batch-size` override cấu hình
`API_DIARIZATION_*` / `API_EXTRACTION_BATCH_SIZE` tương ứng. Chỉ ép số người nói
khi có thông tin đáng tin; không lấy số turn/speaker từ ground truth để dựng prediction.

`API_ASR_CORRECTIONS_PATH` chọn file pattern JSON; mặc định là
`configs/asr_product_patterns.json`. API và eval dùng cùng file patterns,
nạp khi khởi tạo ứng dụng hoặc runner. Mỗi giá trị là một regex thô, không có
word-boundaries ngoài; corrector tự áp dụng ranh giới từ và so khớp transcript
gốc. Không dùng catalog hoặc fuzzy matching. Không đưa giá, stock, reference
hay lỗi riêng theo ID vào patterns.

### Artifact và normalization

| File trong `--out` | Nội dung |
|---|---|
| `raw/hypotheses.json` | Raw ASR chưa che, chỉ baseline/debug; không có extraction độc lập (`entities: {}`) |
| `raw/ground_truth.json` | Bản sao reference, chỉ giữ subset nếu có `--ids` |
| `postprocessed/hypotheses.json` | Text sau bước 1 sửa tên/mã, **trước ITN nghiệp vụ** và trước verbalization chấm; entities từ perception sau ITN |
| `perception.json` | Response PII-safe của các case perception thành công: text nguồn từng turn, `normalized_text` sau ITN, entity được giữ và `uncertainties` gồm lý do validator loại entity; không lưu raw output LLM |
| `baseline/ground_truth.json`, `baseline/hypotheses.json` | Cặp chấm raw-ASR baseline, cùng ID và normalization với bản chính |
| `baseline/report.json` | WER/CER baseline, không chấm entity riêng |
| `hypotheses.json` | Mapping ID → `{text, entities, turns}`; text/turn text verbalize để chấm, entities canonical; turn timing và speaker ID là dự đoán thật |
| `ground_truth.json` | Bản sao reference được normalize **cùng hàm** với hypothesis |
| `report.json` | WER/CER chính, raw baseline, delta điểm, entity accuracy, coverage và trạng thái |
| `run.json` | ID/config/policy, đường dẫn pattern correction, completed, asr_completed, failed và mã lỗi + stage an toàn |

**Hai nhánh độc lập sau bước 1:** `ProductNameCorrector` áp dụng các regex
tên canonical từ file patterns dùng chung. Chuỗi chữ số tường minh phải khớp
target canonical nếu source có số; model lạ hoặc không khớp được giữ nguyên.
`prepare_audio_text()` mới chạy ITN và bảo vệ PII cho hệ thống.
`evaluation/asr_normalize.py` không gọi ITN: giữ “ngày mai”, “hôm nay”; chuyển
số/ngày/giờ/range/đơn vị và mã có cấu trúc rõ về dạng đọc, rồi NFC/lowercase,
bỏ dấu câu và gộp khoảng trắng. Không áp sửa sản phẩm lên reference; cùng
verbalizer áp dụng cho reference và hypothesis. Rules chỉ xử lý cách phát âm
được biểu diễn trong regex, không khôi phục mọi lỗi ASR hay thông tin bị mất.

Turn diarization được ghép theo khoảng trắng gốc của word timestamps trước khi
sửa lexical và ITN; không chèn dấu cách vào số tiền/mã vốn liền nhau. Adapter
trả word không kèm khoảng trắng dùng cách ghép từng từ bằng một dấu cách.
Nguồn evidence được gộp khoảng trắng trước extraction, không nới kiểm tra
substring của validator. Bản ITN chỉ nằm trong `perception.json`, không thay
text dùng chấm WER/CER.

Các nhóm nghìn dùng `.`/`,` (kể cả xen kẽ như `6,490.000`, khi từng nhóm đuôi
đủ ba chữ số) được đọc như số nguyên; dấu thập phân còn lại đọc với “phẩy”.
Không suy ra cách nói gốc duy nhất từ chữ số: Whisper `25` không cho biết người
nói dùng “hai lăm” hay “hai mươi lăm”; nhóm chọn cách đọc chuẩn cố định.

Chữ cái dùng một bảng tên chữ tiếng Việt cố định: ví dụ `AX40`, `A X 40`,
`ax bốn mươi` đều về `a ích bốn mươi`; `H13` về `hát mười ba`; `SKU-AP-X`
về `ét ca u a pê ích`. Biến thể cách đọc như `bi/bê`, `ích xì/ích`, `eo/e lờ`
chỉ đồng nhất trong trường mã/size rõ ngữ cảnh. Chuỗi mã lạ vẫn đọc được từ cú pháp,
không cần nằm trong catalog. Tên thường như Xiaomi/AirPure, “y tế”, “a lô” và
số đo/giờ không bị đánh vần thành code. Chuỗi chỉ gồm chữ mơ hồ, không có dấu hiệu
identifier, không tự bị coi là mã; không thể khôi phục duy nhất cách phát âm từ text.

Ground truth gốc không bị ghi đè, output phải là thư mục mới. Transcript đem chấm không đi qua redact PII; model extraction vẫn chỉ nhận bản token hóa. Các file output có thể chứa **PII thật**, chỉ lưu/chia sẻ trong phạm vi được phép; không đưa lên Git.

`turns` chứa các lượt diarization/căn chỉnh dự đoán, không được dựng từ reference.
Speaker ID không tự tương đương A/C, và turn dự đoán không tự khớp `idx` reference.
Runner vì vậy không báo điểm per-turn/role từ phép so idx của scorer gốc; muốn chấm
cần alignment reference độc lập hoặc metric diarization có hoán vị speaker.
ID thiếu audio/ASR lỗi vẫn có prediction rỗng để không bị bỏ qua. Nếu diarization
hoặc perception lỗi sau ASR, runner giữ transcript để WER không thành lỗi xóa toàn bộ;
run vẫn failed, mã lỗi/stage được ghi an toàn. Subset chỉ qua lựa chọn rõ ràng.

WER/CER dùng `evals/reference_eval.py::wer_cer()` trên cặp artifact đã normalize. Runner tính lại entity accuracy theo exact-match sau ITN, so mọi occurrence dự đoán với mọi giá trị reference; một giá trị khớp là đúng. Điều này tránh hạn chế của scorer hiện tại khi so predicted list như một chuỗi. Chạy scorer riêng với `--asr "$asrOut"` vẫn chấm được WER/CER, nhưng entity accuracy của scorer riêng có thể khác khi prediction chứa nhiều giá trị.

### Kiểm chứng regex correction và dạng đọc mã

60 tests trong 7 module ASR/perception/settings đã pass. Regression kiểm tra
regex phonetic/khoảng trắng, ranh giới từ, ưu tiên span dài, bảo vệ tên canonical,
model mismatch tường minh, PII/amount/date và idempotence. Smoke tạo 48 tổ hợp
âm/chữ/khoảng trắng từ pattern Xiaomi đều quy về cùng tên; không lưu các tổ hợp
này thành alias. Nhánh hệ thống vẫn ITN tiền/ngày, nhánh WER/CER giữ ngày tương đối.
Những benchmark/đếm smoke của policy trước đây không đại diện iteration hiện tại.

Whisper + perception thật hoàn tất trên S029-1 với policy regex hiện tại:
`outputs/asr/product-pattern-verified-20261110/`. Đây là smoke pipeline một
recording, không phải benchmark tổng quát hay bằng chứng sửa được mọi lỗi ASR.

### Kết quả lịch sử — policy ITN cũ

Các số đo dưới đây có trước khi tách bước 1/ITN khỏi text chấm; **không đại diện
cho policy hiện tại**, không dùng để kết luận mức cải thiện của mapping mới.

61 regression tests đã pass cho ITN, từ điển, normalization chấm, tách lỗi
ASR/perception, privacy upload và frontend state. Upload S032-3 qua API và
Streamlit thật xác nhận `RonLight` → `RunLite`, ngày nói → ISO, và model nhận
bản hậu xử lý; raw transcript chỉ còn là view debug đã bảo vệ PII.

Chạy lại **20 audio thật** qua Whisper small CPU/int8 + VAD và perception:

| Cùng 20 ID, cùng normalization chấm | WER | CER |
|---|---:|---:|
| Raw ASR baseline | 10,0% | 7,0% |
| Output hệ thống sau hậu xử lý | 9,9% | 7,0% |

Artifact local: `outputs/asr/system-team20-20261109/report.json`, `run.json`,
`raw/`, `postprocessed/`, `baseline/` và cặp hypothesis/reference chính.
ASR thành công 20/20, perception 19/20; `S003-1` lỗi schema `ValidationError`
nên run **failed**, không được báo all-pass. Transcript của ID đó vẫn được chấm
(WER 5,9%, thay vì bị xóa thành toàn bộ deletion); entities của nó rỗng.
Entity accuracy của run là 12,2%, không phải kiểm chứng đã giải quyết chất lượng
entity. Toàn bộ subset là clean audio, chưa có số đo WER nhiễu.

Replay độc lập 81 ID của run ASR cũ (80 transcript, giữ nguyên 1 lỗi cũ) nằm tại
`outputs/asr/postprocessing-replay-20261109-214026/report.json`: raw WER 10,9%,
hậu xử lý 10,8%, CER cùng 7,5%. Đây chỉ là replay text, không chạy lại ASR/model
và không đánh giá lại entities. Không trộn số liệu replay với run live 20 audio.

Kết luận đo được: cutover đúng pipeline, nhưng dictionary hiện tại chỉ giảm
0,1 điểm WER trên các bộ đã đo, chưa cải thiện CER ở độ làm tròn báo cáo.
Không khôi phục giá hoặc SKU bị ASR làm mất chữ bằng cách nhìn đáp án/catalog price.


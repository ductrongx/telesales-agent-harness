# PhoWhisper-small và ASR tiếng Việt

Repo giữ `small` (faster-whisper) và profile `legacy` làm mặc định. PhoWhisper là
checkpoint Transformers của VinAI; chuẩn bị một lần thành CTranslate2 int8,
sau đó chọn alias `phowhisper-small` trên CLI hoặc qua `.env`.

## Chuẩn bị model trên PowerShell

Chạy tại gốc repo. Dùng Python của `.venv` để tránh cảnh báo khi đang kích hoạt
`.venv-rag-cpu` nhưng `uv run` tự chọn `.venv`.

```powershell
.\.venv\Scripts\python.exe scripts/audio/prepare_phowhisper.py
```

Checkpoint công khai `vinai/PhoWhisper-small` sẽ được tải vào
`data/huggingface-cache/` và chuyển thành `models/asr/phowhisper-small-ct2/`.
Lệnh từ chối ghi đè model đã có. Nếu mạng không tải được, có thể tải checkpoint
Transformers vào máy bằng cách khác rồi truyền `--model <thư mục checkpoint>`.
Model chuyển đổi vẫn phải đặt ở đường dẫn trên để dùng alias; đường dẫn khác có
thể truyền trực tiếp bằng `--asr-model` hoặc `API_ASR_MODEL`.

## Xem transcript một file, không cần API key

```powershell
.\.venv\Scripts\python.exe scripts/audio/transcribe.py `
  --file dataset/generated/audio_zerotts/cloned/S001-1.wav `
  --asr-model phowhisper-small --rules-profile v2 --call-date 2026-10-15
```

Kết quả gồm `raw_asr_transcript`, `lexical_transcript`, `normalized_transcript`
và thời gian ASR. Transcript gốc giữ nguyên. Rule v2 chỉ sửa các trường hợp có
ngữ cảnh rõ: số điện thoại đủ 10 chữ số sau nhãn, mã đơn hàng, ngày có nhãn và
tên tháng tiếng Anh. ITN tiền, điện thoại và lịch đang có tiếp tục chạy; cách
hiển thị tiền ở profile v2 dùng dấu chấm và `đ` (`250.000đ`). Không dùng nhãn
benchmark trong các rule.

## Benchmark ba cấu hình trên cùng audio

Lệnh này còn chạy diarization và trích xuất entity bằng LLM, nên cần key LLM
trong `.env` (`DEEPSEEK_API_KEY` cho alias `fast` hiện tại). Mỗi `--out` phải là
thư mục **chưa tồn tại**, vì runner không ghi đè kết quả cũ.

```powershell
$gtIds = @((Get-Content dataset/generated/asr/ground_truth.json -Raw | ConvertFrom-Json).dialogues.id)
$ids = @(Get-ChildItem dataset/generated/audio_zerotts/cloned -File -Filter '*.wav' | ForEach-Object BaseName | Where-Object { $_ -in $gtIds } | Sort-Object)
$tag = Get-Date -Format 'yyyyMMdd-HHmmss'
$whisper = "runs/asr-$tag-whisper"
$phoLegacy = "runs/asr-$tag-pho-legacy"
$phoV2 = "runs/asr-$tag-pho-v2"

.\.venv\Scripts\python.exe scripts/run_asr_eval.py --ground-truth dataset/generated/asr/ground_truth.json --audio-dir dataset/generated/audio_zerotts/cloned --ids $ids --asr-model small --rules-profile legacy --asr-temperature 0 --out $whisper
.\.venv\Scripts\python.exe scripts/run_asr_eval.py --ground-truth dataset/generated/asr/ground_truth.json --audio-dir dataset/generated/audio_zerotts/cloned --ids $ids --asr-model phowhisper-small --rules-profile legacy --asr-temperature 0 --out $phoLegacy
.\.venv\Scripts\python.exe scripts/run_asr_eval.py --ground-truth dataset/generated/asr/ground_truth.json --audio-dir dataset/generated/audio_zerotts/cloned --ids $ids --asr-model phowhisper-small --rules-profile v2 --asr-temperature 0 --out $phoV2
.\.venv\Scripts\python.exe scripts/audio/compare_asr_runs.py --whisper $whisper --pho-legacy $phoLegacy --pho-v2 $phoV2 --out "runs/asr-$tag-comparison.md"
```

Runner ghi `raw/hypotheses.json`, `postprocessed/hypotheses.json` (sửa từ vựng),
`normalized/hypotheses.json` (ITN sau trích xuất), `hypotheses.json` để scorer BTC
chấm WER/CER và entity, `report.json` gồm latency theo file và lỗi theo loại entity.
Các đường xuất chứa transcript tin cậy nội bộ, không nên đưa công khai.

Nếu chỉ cần WER/CER và không có key LLM hoặc diarization, thêm `--asr-only` vào
mỗi lệnh eval. `entity_accuracy` sẽ là `null`; không diễn giải là 0%.

Để chọn PhoWhisper và rule v2 cho giao diện upload, thêm vào `.env` rồi khởi
động lại backend:

```dotenv
API_ASR_MODEL=phowhisper-small
API_ASR_RULES_PROFILE=v2
```

Chỉ đổi mặc định sau khi ba lượt benchmark cùng ID hoàn tất và kết quả cho thấy
PhoWhisper cải thiện chất lượng trên audio của dự án.

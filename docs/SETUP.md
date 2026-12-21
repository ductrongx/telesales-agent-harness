# Cài đặt Memio

Để xem giao diện mẫu, dùng [demo UI](../ui/README.md) với Python 3.12. Các bước bên dưới dành cho agent có kết nối LLM. Chạy mọi lệnh từ thư mục gốc. Dùng dữ liệu mẫu trên localhost vì Workspace chưa có đăng nhập.

Lần chạy đầu cần mạng để tải thư viện và trọng số. Khi sử dụng agent, câu trả lời từ LLM có thể phát sinh phí.

## 1. Yêu cầu

| Thành phần | Ghi chú |
|---|---|
| Python 3.12 | `uv` tự cài nếu máy chưa có |
| [uv](https://docs.astral.sh/uv/) | Quản lý môi trường và dependency |
| API key LLM | Mặc định `DEEPSEEK_API_KEY` (model alias `fast` trong `configs/model.yaml`) |
| Phần cứng | Đề xuất CPU x86-64 4 nhân, RAM 16 GB, ổ trống 15 GB cho chat hoặc 20 GB cho hotline. Dùng micro và tai nghe khi thử WebRTC. |
| Mạng | Lần đầu để tải thư viện và model; sau đó chạy offline được (trừ LLM API) |

Các model cục bộ có cấu hình chạy trên CPU. Xem [cách chọn CPU, CUDA và kiểu tính toán cho Whisper Turbo](#chọn-thiết-bị-và-kiểu-tính-toán-cho-whisper-turbo).

## 2. Các bước

```powershell
uv sync --locked
if (!(Test-Path .env)) { Copy-Item .env.example .env }
# mở .env, điền DEEPSEEK_API_KEY
uv run --no-sync python scripts/setup.py
uv run --no-sync python -m ecommerce_callcenter_agent.main
```

Để gọi hotline, chạy `uv sync --locked --extra tts --extra voice` rồi chạy lại setup trước khi mở server.

Trên Linux/macOS, dùng `test -e .env || cp .env.example .env` để tạo file lần đầu. File mẫu đã bật hai
DB SQLite riêng cho hội thoại và bộ nhớ.
Mở [trang khách](http://127.0.0.1:8000/chat), [Workspace](http://127.0.0.1:8000/workspace) và
[OpenAPI](http://127.0.0.1:8000/docs) sau khi server báo đã khởi động.

`scripts/setup.py` in `[ok]` / `[FAIL]` cho từng bước và nói cách sửa khi lỗi:

| Bước | Làm gì |
|---|---|
| `config` | Kiểm tra alias trong cấu hình model và xem biến key đã có giá trị. Nếu thiếu `.env`, tạo từ `.env.example` và dừng để điền key. |
| `index` | Dựng index chính sách `outputs/rag/index.json` từ `dataset/btc/policy/` |
| `rag` | Chuẩn bị Jina v3 mặc định (revision cố định) và mã hóa sẵn các đoạn chính sách. Chế độ `linked` dùng truy hồi từ vựng. |
| `asr` | Tải và chạy thử Zipformer cho Audio upload và benchmark ASR của BTC. |
| `diarization` | Chuẩn bị model tách người nói ở `models/diarization/` theo backend được cấu hình. |
| `voice` | Khi có cả extra `tts` và `voice`, chuẩn bị STT hotline theo `configs/voice.yaml`, tải ZeroTTS và kiểm tra các giọng đã cấu hình. |

`--check` kiểm tra cấu hình và các file model local, không tải. `--skip-models` chỉ chuẩn bị cấu hình và index.
`--all` vẫn được chấp nhận để tương thích lệnh cũ. Setup đầy đủ hiện là mặc định.

Index chính sách cũng **tự dựng** khi agent chạy lần đầu nếu chưa có, nên quên bước này không làm
hỏng eval.

## 3. Model

| Model | Dùng cho | Dung lượng | Cần khi |
|---|---|---|---|
| Jina Embeddings v3 (`jinaai/jina-embeddings-v3`) | Tool `policy.search` — tìm chính sách theo ngữ nghĩa | ~2,3 GB | Chạy agent (eval, demo) |
| Zipformer 30M RNN-T | ASR tiếng Việt | ~100 MB | Audio upload, đánh giá ASR |
| sherpa-onnx (segmentation + embedding) | Tách người nói | ~45 MB | Đánh giá ASR, tải file ghi âm trên UI |
| pyannote speaker-diarization-3.1 | Tách người nói (thay thế) | — | Chỉ khi chọn backend pyannote; cần `HF_TOKEN` |
| BGE-M3 (`BAAI/bge-m3`) | Encoder RAG để so sánh | ~4,3 GB | Không bắt buộc |
| ZeroTTS | Giọng bot, nhân viên và sinh audio | ~1 GB | Hotline realtime hoặc sinh audio |

Truy hồi chính sách **tự động mỗi lượt** dùng BM25 (`SUDO_POLICY_MODE=linked`), không cần model.

### Không vào được Hugging Face

**Cài offline từ gói ZIP:** đặt `sudo-jina-v3-cpu.zip` ở thư mục gốc repo (không giải nén) rồi chạy

```powershell
.\scripts\setup_offline_rag_models.ps1 -JinaZip .\sudo-jina-v3-cpu.zip
```

**ASR:** Audio API và `scripts/eval/run_asr_eval.py` dùng Zipformer từ `configs/voice.yaml`. Để cài riêng ASR, chạy
`uv run --no-sync python scripts/voice/setup_models.py --stt-only --backend zipformer`. Chuẩn bị thêm diarization bằng
`uv run --no-sync python scripts/download_diarization_models.py` nếu chạy upload hoặc benchmark đầy đủ.

**Chạy Agent khi chưa có encoder RAG:** đặt `SUDO_RAG_MCP_MODEL=linked` trong `.env` để dùng BM25.
Điểm truy hồi có thể khác cấu hình Jina. Dùng cùng cấu hình cho baseline và full.
[Thiết kế Policy RAG](specs/policy-rag.md)

## 4. Dữ liệu không nằm trong git

| Dữ liệu | Đặt vào | Tải |
|---|---|---|
| Audio Team set (220 WAV sạch + 55 WAV nhiễu) | `dataset/generated/asr/audio/clean/` và `dataset/generated/asr/audio/noisy/` | [Hướng dẫn tải và kiểm SHA-256](../dataset/generated/README.md) |

Chỉ cần khi đánh giá ASR trên audio của team. Transcript, ground truth và bộ test công khai có trong repo.

## 5. Biến môi trường

| Biến | Mặc định | Ý nghĩa |
|---|---|---|
| `DEEPSEEK_API_KEY` | — | Key cho model chính DeepSeek, bao gồm trích xuất entity audio khi `API_AUDIO_EXTRACTOR=llm` |
| `GEMINI_API_KEY` | — | Key cho các tuyến dự phòng Gemini của `fast`, `summary` và `reasoning` |
| `OPENAI_API_KEY` | — | Dùng cho các deployment OpenAI như `handover` |
| `DEEPSEEK_BASE_URL` | Endpoint mặc định của DeepSeek | Đặt khi BTC cấp endpoint riêng |
| `API_MODEL` | `fast` | Alias model runtime trong `configs/model.yaml` |
| `API_AUDIO_EXTRACTOR` | `llm` | Trích xuất entity audio bằng LLM; đặt `local-rules` để dùng bộ quy tắc cục bộ |
| `API_MEMORY_DB` | tắt | File SQLite bộ nhớ dài hạn cho backend; bỏ trống = không có bộ nhớ |
| `API_CHAT_DB` | tắt | File SQLite hội thoại/bàn giao (khác file bộ nhớ) |
| `API_CALLBACK_SIMULATION_NOW` | giờ hiện tại của tổng đài | Tuỳ chọn cho demo trên database thử, ví dụ `2026-10-15T09:00`. Agent và Workspace cùng dùng mốc này để kiểm tra lịch đã qua. Chọn ngày phiên trùng ngày mô phỏng khi thử câu có “mai”, “ngày kia”. |
| `API_AGENT_TIMEOUT` | `120` | Ngân sách thời gian mỗi lượt (giây) |
| `SUDO_RAG_MCP_MODEL` | `jina-v3` | `linked` để chạy không cần model |
| `SUDO_POLICY_MODE` | `linked` | Truy hồi tự động mỗi lượt: `linked`, `hybrid`, `dense`, `off` |

Kiến trúc v6 không có cờ bật/tắt: stream theo câu, perception song song, stage, prefetch và skill
quy trình luôn chạy. Các biến `SUDO_STREAM`, `SUDO_PERCEIVE`, `SUDO_STAGE`, `SUDO_PREFETCH`,
`SUDO_SKILL_RUNTIME` đã bị bỏ và không còn tác dụng.

Các biến tùy chọn cho nhà cung cấp dự phòng, tracing, ASR, simulator và judge được nhóm ở phần dưới
của [.env.example](../.env.example). Chỉnh các mục cần dùng trong `.env`.

## 6. Extra tùy chọn

| Extra | Dùng cho |
|---|---|
| `audio-pyannote` | Backend tách người nói pyannote |
| `tts` | Sinh audio dataset bằng ZeroTTS; cũng là giọng của voice realtime |
| `voice` | Voice realtime: Pipecat + SmallWebRTC (aiortc), Silero VAD, Smart Turn v3, RNNoise. CUDA là tùy chọn cho STT. |

Cài bằng `uv sync --extra <tên>`. Lưu ý: `uv sync` không kèm extra (và `uv run` không kèm `--no-sync`) sẽ **gỡ** các extra đã cài
trước đó; cần giữ thì liệt kê lại (ví dụ `uv sync --extra audio-pyannote --extra tts`) hoặc dùng `uv run --no-sync` / `.\.venv\Scripts\python.exe`.

### Voice realtime

Cần mạng để chuẩn bị model lần đầu. Cài thư viện với `uv sync --locked --extra tts --extra voice`, rồi chạy
`uv run --no-sync python scripts/setup.py` như ở trên. Nếu chỉ cần chuẩn bị hotline, chạy lệnh dưới đây.

```powershell
uv run --no-sync python scripts/voice/setup_models.py
```

Cả `scripts/setup.py` và `scripts/voice/setup_models.py` đều chuẩn bị model STT theo `configs/voice.yaml` và tạo checkpoint ZeroTTS INT8 từ bản FP32 đã tải. Checkpoint nằm ở `models/zerotts/voice-int8` và được tái sử dụng từ lần setup tiếp theo. Máy đã có bản FP32 trong cache có thể tạo INT8 từ cache.

`scripts/voice/setup_models.py --check` chạy thử STT và ZeroTTS. Nếu thiếu checkpoint được cấu hình, lệnh báo lỗi. Hãy chạy lại setup rồi khởi động lại backend để các cuộc gọi dùng checkpoint mới.

| Thành phần | Nguồn | Chỗ đặt | Cách có |
|---|---|---|---|
| STT mặc định: Whisper Large-v3 Turbo qua faster-whisper | Hugging Face | Cache Hugging Face | `setup_models.py` với `stt.backend: whisper` |
| STT tùy chọn: Zipformer-30M RNN-T | Hugging Face | `models/asr/zipformer-30m-rnnt-6000h` (~100 MB) | `setup_models.py --stt-only --backend zipformer` |
| TTS: ZeroTTS (`zeroweight-ai/ZeroTTS`) kèm các giọng có sẵn của model. Bot dùng Bảo Trang (`baotrang`), nhân viên dùng Quang Minh (`quangminh`). | Hugging Face | `models/zerotts/` (~1 GB) | `setup_models.py` |
| Silero VAD, Smart Turn v3 (ONNX), RNNoise | đi kèm gói `pipecat-ai`, `pyrnnoise` | trong `.venv` | có sẵn sau `uv sync`, không tải riêng |

Các gói giọng riêng của nhóm (5 file zip, `models/zerotts/custom_voices`) là **tùy chọn**: chỉ phần đo loopback (khách giả các vùng miền) dùng,
thiếu thì loopback bỏ qua. Cách nhập gói: [dataset_generation.md](archive/legacy-specs/dataset_generation.md).

Nên chuẩn bị model trước để lượt gọi đầu tiên lấy trọng số từ cache. Cần thêm như khi chạy agent: khóa LLM trong `.env` (model chính `deepseek/deepseek-flash`: `DEEPSEEK_API_KEY`), `API_CHAT_DB`
(cuộc gọi được lưu như hội thoại hotline), `API_MEMORY_DB`, và encoder Jina cho `policy.search` (hoặc `SUDO_RAG_MCP_MODEL=linked`).
Hotline realtime không cần bộ model tách người nói của Audio upload.

Trên máy yếu hoặc đang bận, giọng bot có thể chậm hoặc đứt. Lần bật server đầu tiên mất vài phút để tạo sẵn các câu đệm bằng giọng nói.
Gọi sớm hơn thì vài lượt đầu có thể chậm. Trên Windows chạy Python ở chế độ UTF-8 (`PYTHONUTF8=1`) khi chạy bộ test đầy đủ. Trình duyệt chỉ cho dùng
micro qua HTTPS hoặc `localhost`.

#### Chọn thiết bị và kiểu tính toán cho Whisper Turbo

Các lệnh setup mặc định chuẩn bị Whisper Large-v3 Turbo và dựng checkpoint ZeroTTS INT8. Whisper dùng beam 2. Trên CUDA, Whisper bắt đầu giải mã lượt cuối trong khoảng lặng kiểm tra chốt lượt, rồi dùng kết quả đó nếu khách đã nói xong. ZeroTTS INT8 dùng hai luồng CPU, một tác vụ tạo audio đồng thời và đệm phát tối thiểu 300 ms. [Cấu hình hotline](../configs/voice.yaml)

Trên Windows x64 có GPU NVIDIA và driver tương thích CUDA 12.6, setup tải các gói CUDA còn thiếu vào môi trường dự án (khoảng 1 GB). Khi chạy lại `uv sync --locked --extra tts --extra voice`, chạy tiếp `scripts/setup.py` để chuẩn bị lại CUDA nếu cần.

Để thử cấu hình khác, sửa `provider` hoặc `compute_type` trong phần `stt`.

| Chế độ | `stt.provider` | `stt.compute_type` |
| --- | --- | --- |
| Mặc định tự chọn thiết bị | `auto` | `int8_float16` trên CUDA, dự phòng INT8 trên CPU |
| CUDA INT8 | `cuda` | `int8_float16` |
| CUDA FP16 | `cuda` | `float16` |
| CUDA FP32 | `cuda` | `float32` |
| Ép chạy CPU INT8 | `cpu` | Giữ giá trị hiện tại, loader tự dùng `int8` |

Whisper dùng CPU INT8 khi không phát hiện GPU hoặc khi CUDA lỗi lúc khởi tạo hay giải mã thử, kể cả với `provider: cuda`. Trên Windows, có thể thấy lỗi `cublas64_12.dll is not found or cannot be loaded` dù máy nhận GPU NVIDIA. Extra `voice` cài các gói Python cho hotline, còn chạy Whisper trên GPU cần cuBLAS 12 và cuDNN 9. Nếu đã cài các thư viện này, có thể khai báo thư mục chứa DLL bằng `VOICE_CUDA_DLL_DIRS` (phân cách bằng dấu `;` trên Windows).

Kết quả `[OK] STT whisper (cuda:int8_float16)` trong log setup xác nhận giải mã trên GPU với cấu hình mặc định.

Để chọn CPU ngay từ đầu, đặt `provider: cpu` trong YAML hoặc chạy `$env:VOICE_STT_PROVIDER = "cpu"` trong PowerShell trước khi chạy setup và khởi động app. Sau khi khởi động lại backend, xem dòng `Loaded Whisper STT` để xác nhận thiết bị và kiểu tính toán thực tế, ví dụ `on cuda (float32)` hoặc `on cpu (int8)`.

Các tùy chọn trên áp dụng cho Whisper của hotline. ASR upload và `scripts/eval/run_asr_eval.py` dùng các file ONNX FP32 của Zipformer.

#### Kiểm tra ONNX Runtime trên Windows

Dùng Python của `.venv` cho app và hotline. Script `setup_offline_rag_models.ps1` dùng `.venv-rag-cpu` riêng cho RAG và khôi phục biến môi trường sau khi chạy.

```powershell
.\.venv\Scripts\python.exe -c "import sys, onnxruntime as ort; print(sys.executable, ort.__file__, getattr(ort, '__version__', None), hasattr(ort, 'SessionOptions')); ort.SessionOptions()"
uv sync --locked --extra tts --extra voice --reinstall-package onnxruntime
.\.venv\Scripts\python.exe scripts/voice/setup_models.py --check
```

Chạy lệnh `uv sync` ở trên khi bước kiểm tra ONNX Runtime lỗi, từ thư mục repo với `UV_PROJECT_ENVIRONMENT` để trống. Pipecat và ZeroTTS dùng gói `onnxruntime` trong `.venv`. Tránh cài thêm `onnxruntime-gpu` hoặc `onnxruntime-directml` vào cùng môi trường vì chúng dùng chung tên module Python. Sherpa nạp DLL đi kèm khi chạy Zipformer hoặc tách người nói.

#### Đo độ trễ hotline

Sau khi cài model thoại và có `.env`, chạy từ thư mục gốc. Dùng một đường dẫn `--out` mới cho mỗi lần đo.

```powershell
uv run --no-sync python -m ecommerce_callcenter_agent.voice.loopback --scenarios-dir dataset/generated/test_set/public --total-turns 110 --concurrency 2 --noise-ratio 0.25 --env-file .env --out runs/voice/btc-submit
uv run --no-sync python scripts/voice/latency_report.py runs/voice/btc-submit
```

Ghi cấu hình máy, STT thực tế và số lượt hợp lệ. Báo cả thời điểm có audio đầu tiên và thời điểm khách nghe được câu trả lời có nội dung. [Phép đo đã lưu](EVALUATION_REPORT.md#5-hotline-webrtc-m2)

Thêm `--record-stereo` vào lệnh loopback để ghi WAV vào `audio/` trong thư mục kết quả. Kênh trái là tiếng khách gửi, kênh phải là tiếng bot peer WebRTC nhận. Dùng `call_id` để nối file WAV với `turns.jsonl` và log trong `events/`. Trường `capture_speech_end_ms` là mốc kết thúc clip trên trục WAV. Kênh bot đo tại peer thử nghiệm, trước bước phát ra loa.

## 7. Xử lý lỗi thường gặp

| Triệu chứng | Nguyên nhân | Cách sửa |
|---|---|---|
| `setup.py` báo `[FAIL] config` | Chưa điền key | Điền `DEEPSEEK_API_KEY` trong `.env` |
| `KeyError: No model has an API key` | Không có key nào trong môi trường | Như trên; chạy lệnh từ thư mục gốc repo để `.env` được đọc |
| `[FAIL] rag` khi tải Jina | Không vào được Hugging Face | Cài offline từ ZIP, hoặc `SUDO_RAG_MCP_MODEL=linked` |
| `MemoryError` hoặc OpenBLAS không cấp phát được bộ nhớ | Nhiều tiến trình cùng nạp encoder | Dừng app đang chạy, rồi chạy setup và từng benchmark lần lượt |
| `IndexFormatError: Unsupported artifact version` | Index cũ từ phiên bản khác | Xóa `outputs/rag/index.json` rồi chạy lại (index tự dựng) |
| Lượt đầu tiên của agent rất chậm | Jina nạp vào RAM lần đầu | Bình thường; chạy `setup.py` trước để mã hóa sẵn |
| `run_eval.py`: `Output already contains run.json` | Trùng tên output | Đổi tên file `--out` |
| `run_asr_eval.py` báo thư mục `--out` đã tồn tại | Runner không ghi đè | Dùng thư mục mới |
| Hotline báo `voice_unavailable` | Model STT/TTS chưa sẵn sàng | `uv run --no-sync python scripts/voice/setup_models.py` |
| Hotline báo `voice_dependencies` | Thiếu thư viện hoặc lỗi import/native binding | Kiểm tra [ONNX Runtime và `.venv`](#kiểm-tra-onnx-runtime-trên-windows) |
| Hotline báo `voice_engine_failed` | Audio Engine lỗi khi khởi tạo | Xem log backend để xác định bước lỗi, rồi chạy `\.\.venv\Scripts\python.exe scripts/voice/setup_models.py --check` |
| Cuộc gọi voice không có tiếng, rồi tự đóng sau ~15 s | WebRTC không kết nối được (mạng, chặn UDP) | Cùng máy/LAN thì được; khác mạng đặt `calls.ice_servers` |
| Micro không bật trên máy thứ hai | Trình duyệt chỉ cho micro ở HTTPS hoặc localhost | Truy cập qua HTTPS hoặc đường hầm tới localhost |

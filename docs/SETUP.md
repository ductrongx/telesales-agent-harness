# Cài đặt chi tiết

README có phần chạy nhanh. Tài liệu này giải thích từng bước, các model, cách cài offline và xử lý lỗi.

## 1. Yêu cầu

| Thành phần | Ghi chú |
|---|---|
| Python 3.12 | `uv` tự cài nếu máy chưa có |
| [uv](https://docs.astral.sh/uv/) | Quản lý môi trường và dependency |
| API key LLM | Mặc định `DEEPSEEK_API_KEY` (model alias `fast` trong `configs/model.yaml`) |
| Dung lượng đĩa | ~3 GB: thư viện (gồm PyTorch CPU) + Jina v3 (~1,1 GB) + Whisper small (~0,5 GB) |
| Mạng | Lần đầu để tải thư viện và model; sau đó chạy offline được (trừ LLM API) |

Không cần GPU. Toàn bộ model local chạy trên CPU.

## 2. Các bước

```powershell
uv sync --extra tts --extra voice         # thư viện, gồm PyTorch CPU, Whisper, sherpa-onnx và voice; bỏ hai extra nếu không cần hotline giọng nói
if (!(Test-Path .env)) { Copy-Item .env.example .env }
# mở .env, điền DEEPSEEK_API_KEY
uv run --no-sync python scripts/setup.py  # kiểm tra key, dựng index, tải model (cả voice nếu đã cài extra)
```

Trên Linux/macOS, dùng `test -e .env || cp .env.example .env` để tạo file lần đầu. File mẫu đã bật hai
DB SQLite riêng cho hội thoại và bộ nhớ.

`scripts/setup.py` in `[ok]` / `[FAIL]` cho từng bước và nói cách sửa khi lỗi:

| Bước | Làm gì |
|---|---|
| `config` | Kiểm tra `.env` có key cho model runtime. Thiếu `.env` thì tạo từ `.env.example` |
| `index` | Dựng index chính sách `outputs/rag/index.json` từ `dataset/btc/policy/` |
| `rag` | Tải Jina v3 (revision cố định) vào `data/rag/models/`, mã hóa sẵn các đoạn chính sách |
| `asr` | Tải faster-whisper `small` vào cache Hugging Face |
| `voice` | Chỉ khi đã cài extra `voice`: tải STT Zipformer và giọng nói ZeroTTS (~1,1 GB), nạp thử từng model và hai giọng. Chưa cài extra thì tự bỏ qua |
| `diarization` | Chỉ khi `--all`: model tách người nói vào `models/diarization/` |

Tùy chọn: `--all` (thêm model tách người nói), `--check` (chỉ kiểm tra, không tải), `--skip-models`.

Index chính sách cũng **tự dựng** khi agent chạy lần đầu nếu chưa có, nên quên bước này không làm
hỏng eval.

## 3. Model

| Model | Dùng cho | Dung lượng | Cần khi |
|---|---|---|---|
| Jina Embeddings v3 (`jinaai/jina-embeddings-v3`) | Tool `policy.search` — tìm chính sách theo ngữ nghĩa | ~1,1 GB | Chạy agent (eval, demo) |
| faster-whisper `small` (`Systran/faster-whisper-small`) | ASR tiếng Việt | ~0,5 GB | Xử lý file ghi âm, đánh giá ASR |
| sherpa-onnx (segmentation + embedding) | Tách người nói | ~45 MB | Đánh giá ASR, tải file ghi âm trên UI |
| pyannote speaker-diarization-3.1 | Tách người nói (thay thế) | — | Chỉ khi chọn backend pyannote; cần `HF_TOKEN` |
| BGE-M3 (`BAAI/bge-m3`) | Encoder RAG để so sánh | ~4,3 GB | Không bắt buộc |
| ZeroTTS + 5 voice pack | Sinh audio dataset | ~1 GB | Chỉ khi tái tạo dataset |

Truy hồi chính sách **tự động mỗi lượt** dùng BM25 (`SUDO_POLICY_MODE=linked`), không cần model.

### Không vào được Hugging Face

**Cài offline từ gói ZIP:** đặt `sudo-jina-v3-cpu.zip` ở thư mục gốc repo (không giải nén) rồi chạy

```powershell
.\scripts\setup_offline_rag_models.ps1 -JinaZip .\sudo-jina-v3-cpu.zip
```

**ASR benchmark:** `scripts/run_asr_eval.py` dùng Zipformer local từ `configs/voice.yaml`; cài/check bằng
`python scripts/voice/setup_models.py --stt-only` và không có cờ `--asr-model`. Biến `API_ASR_MODEL`
chỉ cấu hình backend Whisper của API audio, không đổi model của benchmark runner.

**Chạy không cần model nào:** thêm `SUDO_RAG_MCP_MODEL=linked` vào `.env`. Tool `policy.search`
chuyển sang BM25. Hệ thống vẫn chạy đủ, nhưng tìm chính sách kém Jina (Recall@5 88,1% so với 93,2%,
[specs/policy-rag.md](specs/policy-rag.md)), nên số đánh giá có thể khác cấu hình mặc định. Baseline và full phải cùng cấu hình.

## 4. Dữ liệu không nằm trong git

| Dữ liệu | Đặt vào | Tải |
|---|---|---|
| Audio Team set (220 WAV sạch + 55 WAV nhiễu) | `dataset/generated/asr/audio/clean/` và `dataset/generated/asr/audio/noisy/` | [Hướng dẫn tải và kiểm SHA-256](../dataset/generated/README.md) |

Chỉ cần khi đánh giá ASR trên audio của team. Transcript, ground truth và bộ test đã có trong git.

## 5. Biến môi trường

| Biến | Mặc định | Ý nghĩa |
|---|---|---|
| `DEEPSEEK_API_KEY` | — | Key cho model chính DeepSeek, bao gồm trích xuất entity audio khi `API_AUDIO_EXTRACTOR=llm` |
| `GEMINI_API_KEY` | — | Key cho các tuyến dự phòng Gemini của `fast`, `summary` và `reasoning` |
| `OPENAI_API_KEY` | — | Chỉ cần nếu dùng deployment OpenAI như `handover` |
| `API_MODEL` | `fast` | Alias model runtime trong `configs/model.yaml` |
| `API_AUDIO_EXTRACTOR` | `llm` | Trích xuất entity audio bằng LLM; đặt `local-rules` để dùng bộ quy tắc cục bộ |
| `API_MEMORY_DB` | tắt | File SQLite bộ nhớ dài hạn cho backend; bỏ trống = không có bộ nhớ |
| `API_CHAT_DB` | tắt | File SQLite hội thoại/bàn giao (khác file bộ nhớ) |
| `API_CALLBACK_SIMULATION_NOW` | giờ hiện tại của tổng đài | Tuỳ chọn cho demo trên database thử, ví dụ `2026-10-15T09:00`. Agent và Workspace cùng dùng mốc này để kiểm tra lịch đã qua. Chọn ngày phiên trùng ngày mô phỏng khi thử câu có “mai”, “ngày kia”. |
| `API_AGENT_TIMEOUT` | `120` | Ngân sách thời gian mỗi lượt (giây) |
| `API_ASR_MODEL` | `small` | Model Whisper của API audio; không áp dụng cho `scripts/run_asr_eval.py` |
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
| `voice` | Voice realtime: Pipecat + SmallWebRTC (aiortc), Silero VAD, Smart Turn v3, RNNoise (STT và TTS chạy trên CPU, không cần CUDA) |

Cài bằng `uv sync --extra <tên>`. Lưu ý: `uv sync` không kèm extra (và `uv run` không kèm `--no-sync`) sẽ **gỡ** các extra đã cài
trước đó; cần giữ thì liệt kê lại (ví dụ `uv sync --extra audio-pyannote --extra tts`) hoặc dùng `uv run --no-sync` / `.\.venv\Scripts\python.exe`.

### Voice realtime

Cần mạng ở lần đầu (tải tổng ~1,2 GB, không nằm trong git). Cài thư viện với `uv sync --extra tts --extra voice`, rồi chạy
`uv run --no-sync python scripts/setup.py` như ở trên: bước `voice` của nó gọi `scripts/voice/setup_models.py`. Chỉ cần riêng phần voice thì chạy thẳng:

```powershell
.\.venv\Scripts\python.exe scripts/voice/setup_models.py     # tải model còn thiếu rồi kiểm: STT, model giọng, hai giọng bot/nhân viên
```

`setup_models.py` làm đủ mọi việc của voice: tải STT và giọng nói nếu chưa có, rồi nạp thử từng model và đọc 1 giây âm thanh để chắc chắn chạy được
(`--check` chỉ kiểm, không tải). Chạy lại bao nhiêu lần cũng được; thứ gì có rồi thì bỏ qua.

| Thành phần | Nguồn | Chỗ đặt | Cách có |
|---|---|---|---|
| STT: Zipformer-30M RNN-T 6000 h (`hynt/Zipformer-30M-RNNT-6000h`, ONNX float32; giấy phép CC-BY-NC-ND 4.0, chỉ dùng phi thương mại) | Hugging Face | `models/asr/zipformer-30m-rnnt-6000h` (~100 MB) | `setup_models.py` |
| TTS: ZeroTTS (`zeroweight-ai/ZeroTTS`) kèm các giọng có sẵn của model; dự án dùng bot Kim Oanh (`kimoanh`) và nhân viên Quang Minh (`quangminh`) | Hugging Face | `models/zerotts/` (~1 GB) | `setup_models.py` |
| Silero VAD, Smart Turn v3 (ONNX), RNNoise | đi kèm gói `pipecat-ai`, `pyrnnoise` | trong `.venv` | có sẵn sau `uv sync`, không tải riêng |

Các gói giọng riêng của nhóm (5 file zip, `models/zerotts/custom_voices`) là **tùy chọn**: chỉ phần đo loopback (khách giả các vùng miền) dùng,
thiếu thì loopback bỏ qua. Cách nhập gói: [dataset_generation.md](archive/legacy-specs/dataset_generation.md).

Server không tự tải model (cùng quy tắc với diarization): chưa có model thì các endpoint âm thanh trả 503 `voice_unavailable`, còn cuộc gọi bằng
chữ vẫn chạy. Cần thêm như khi chạy agent: khóa LLM trong `.env` (model chính `deepseek/deepseek-flash`: `DEEPSEEK_API_KEY`), `API_CHAT_DB`
(cuộc gọi được lưu như hội thoại hotline), `API_MEMORY_DB`, và encoder Jina cho `policy.search` (hoặc `SUDO_RAG_MCP_MODEL=linked`).
Không cần cho voice: faster-whisper `small` và sherpa-onnx diarization (chỉ dùng khi xử lý file ghi âm).

Phần cứng: **không cần GPU**, mọi model voice chạy trên CPU (STT 2 luồng, giọng nói 2 luồng; cả server khoảng 2 GB RAM). Máy yếu hoặc đang bận
(đang chép model, mở nhiều ứng dụng) thì giọng bot dễ chậm hoặc đứt. Lần bật server đầu tiên mất vài phút để tạo sẵn các câu đệm bằng giọng nói;
gọi sớm hơn thì vài lượt đầu có thể chậm. Trên Windows chạy Python ở chế độ UTF-8 (`PYTHONUTF8=1`) khi chạy bộ test đầy đủ. Trình duyệt chỉ cho dùng
micro qua HTTPS hoặc `localhost`. Cấu hình ở `configs/voice.yaml`.

## 7. Xử lý lỗi thường gặp

| Triệu chứng | Nguyên nhân | Cách sửa |
|---|---|---|
| `setup.py` báo `[FAIL] config` | Chưa điền key | Điền `DEEPSEEK_API_KEY` trong `.env` |
| `KeyError: No model has an API key` | Không có key nào trong môi trường | Như trên; chạy lệnh từ thư mục gốc repo để `.env` được đọc |
| `[FAIL] rag` khi tải Jina | Không vào được Hugging Face | Cài offline từ ZIP, hoặc `SUDO_RAG_MCP_MODEL=linked` |
| `IndexFormatError: Unsupported artifact version` | Index cũ từ phiên bản khác | Xóa `outputs/rag/index.json` rồi chạy lại (index tự dựng) |
| Lượt đầu tiên của agent rất chậm | Jina nạp vào RAM lần đầu | Bình thường; chạy `setup.py` trước để mã hóa sẵn |
| `run_eval.py`: `Output already contains run.json` | Trùng tên output | Đổi tên file `--out` |
| `run_asr_eval.py` báo thư mục `--out` đã tồn tại | Runner không ghi đè | Dùng thư mục mới |
| `/voice/calls/.../offer` trả 503 `voice_unavailable` | Chưa có model STT/TTS hoặc nạp lỗi | `scripts/voice/setup_models.py`; xem log lúc khởi động |
| Cuộc gọi voice không có tiếng, rồi tự đóng sau ~15 s | WebRTC không kết nối được (mạng, chặn UDP) | Cùng máy/LAN thì được; khác mạng đặt `calls.ice_servers` |
| Micro không bật trên máy thứ hai | Trình duyệt chỉ cho micro ở HTTPS hoặc localhost | Truy cập qua HTTPS hoặc đường hầm tới localhost |

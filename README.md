# E-commerce Call Center Agent

**SUDO CODE 2026 · Dự án cuối kỳ · Vòng 1**

Trợ lý telesale tiếng Việt tiếp nối hội thoại qua Hotline, Fanpage và Zalo OA. Khi nhận diện được khách, hệ thống nạp Call Brief từ các phiên trước, dùng lại dữ kiện liên quan và kiểm tra giá, khuyến mãi, tồn kho theo ngày gọi trước khi báo giá hoặc tạo đơn. Nhân viên có thể nhận bàn giao và tiếp tục phiên trong Workspace.

## 1. Hồ sơ nộp bài

| Hạng mục theo đề | Tài liệu và cách mở |
| --- | --- |
| Mã nguồn, cài đặt và khởi tạo dữ liệu | [Chạy nhanh](#2-cài-đặt-và-chạy-website), [cài đặt chi tiết](docs/SETUP.md) và [tái tạo dữ liệu của team](docs/DATASET.md#6-tái-tạo-dữ-liệu) |
| Dataset · C.1 | [Cách sinh, phân bố, hạn chế và xử lý PII](docs/DATASET.md) · [Dữ liệu và hợp đồng BTC](dataset/btc/README.md) |
| Kiến trúc và MCP · C.2–C.3 | [Sơ đồ hệ thống, vòng lặp harness, bộ nhớ và lý do thiết kế](docs/ARCHITECTURE.md) · [Danh sách tool và hợp đồng](docs/specs/mcp-tools.md) |
| Đánh giá · C.4 | [Kết quả Full/Baseline và phân tích lỗi](docs/EVALUATION_REPORT.md) · [Tệp đối chiếu](docs/evidence/README.md) |
| Cải tiến từ feedback · C.5 | [Quy trình](docs/specs/self-improvement.md) · [Kết quả R0–R2](docs/EVALUATION_REPORT.md#72-đánh-giá-ba-vòng-trên-tập-đóng-băng-28112026) · [ZIP đối chiếu](docs/evidence/c5/C5-M1-M2-DOI-CHIEU.zip) |
| Demo · C.6 | [Kịch bản thao tác](#4-kịch-bản-demo-c6) |

Xem [trạng thái bằng chứng M2](docs/EVALUATION_REPORT.md#8-các-phép-đo-m2-bổ-sung-và-trạng-thái-chứng-cứ).

[Đề bài](<docs/SUDO CODE 2026 - Đề Bài Dự Án Cuối Kì.pdf>) · [Giải đáp và đính chính của BTC](dataset/btc/BTC-tra-loi-thac-mac-11-2026.docx) · [Điều chỉnh đề](dataset/btc/DIEU-CHINH-DE.md)

## 2. Cài đặt và chạy website

### Cấu hình phần cứng tối thiểu đề xuất

| Hạng mục | M1 · Chat, chấm hội thoại, RAG và ASR file | M2 · Thử hotline WebRTC |
| --- | --- | --- |
| CPU | x86-64, 4 nhân | x86-64, 4 nhân |
| RAM | 16 GB | 16 GB |
| Ổ đĩa trống trước khi cài | 15 GB | 20 GB |
| GPU | Tùy chọn. Jina v3, Zipformer và diarization có đường chạy CPU. | Tùy chọn để thử chức năng. [Cách chọn CPU, CUDA, INT8 hoặc FP32](docs/SETUP.md#chọn-thiết-bị-và-kiểu-tính-toán-cho-whisper-turbo) |
| Thiết bị âm thanh | Dùng file WAV để thử ASR | Micro và tai nghe để thử cuộc gọi trực tiếp |

Đây là cấu hình tối thiểu đề xuất để cài và thử từng luồng. Bản cài Windows đã được kiểm tra trên máy Intel Core i5-12500H, 16 luồng, 16 GB RAM. Mức 4 nhân và hiệu năng hai cuộc gọi đồng thời trên cấu hình đề xuất còn cần đo riêng. [Kết quả đo độ trễ M2](docs/EVALUATION_REPORT.md#5-hotline-webrtc-m2)

Cần Git, [uv](https://docs.astral.sh/uv/), Python 3.12 (uv có thể cài) và mạng để tải dependencies, trọng số và gọi LLM. Bảng [model và cách tải trọng số](#model-và-cách-tải-trọng-số) ghi rõ cấu hình từng thành phần.

```powershell
git clone https://github.com/ductrongx/ecommerce-callcenter-agent.git
cd ecommerce-callcenter-agent
uv sync --locked
if (!(Test-Path .env)) { Copy-Item .env.example .env }
# Mở .env và điền DEEPSEEK_API_KEY do BTC cấp
uv run --no-sync python scripts/setup.py
uv run --no-sync python -m ecommerce_callcenter_agent.main
```

Trên Linux/macOS, dùng `test -e .env || cp .env.example .env` để tạo file lần đầu. Chạy mọi lệnh từ thư mục gốc repo. Nếu BTC cấp endpoint riêng, đặt `DEEPSEEK_BASE_URL` trong môi trường hoặc `.env`. [`.env.example`](.env.example) liệt kê key và các tùy chọn, với hai đường dẫn SQLite tách riêng hội thoại và bộ nhớ. Giữ file `.env` và key ngoài Git.

Khi setup báo `Ready.`, mở [trang khách](http://127.0.0.1:8000/chat), [Workspace](http://127.0.0.1:8000/workspace) hoặc [OpenAPI](http://127.0.0.1:8000/docs). FastAPI phục vụ giao diện và API trên cổng 8000. Setup dựng index từ chính sách BTC và tải các model local. Runner tự nạp catalog, khuyến mãi, tồn kho và CRM seed BTC, rồi khởi tạo trạng thái riêng cho từng kịch bản.

### Model và cách tải trọng số

| Thành phần | Model và cấu hình | Chuẩn bị |
| --- | --- | --- |
| LLM mặc định | DeepSeek `deepseek-flash` qua LiteLLM, alias `fast` | `DEEPSEEK_API_KEY` · [cấu hình model và tuyến dự phòng](configs/model.yaml) |
| Embedding cho `policy.search` | `jinaai/jina-embeddings-v3`, hybrid với lexical, chạy local | `scripts/setup.py` tải trọng số và cache passage (~2,3 GB) |
| ASR file M1 và bộ chấm BTC | `hynt/Zipformer-30M-RNNT-6000h` qua Sherpa-ONNX, chạy local | `scripts/setup.py` (~100 MB) |
| Tách người nói | Sherpa-ONNX, segmentation Pyannote 3.0 và NeMo TitaNet Small | `scripts/setup.py` (~45 MB) |
| STT hotline M2 | Whisper Large-v3 Turbo qua faster-whisper, `mobiuslabsgmbh/faster-whisper-large-v3-turbo` | Setup với hai extra ở dưới |
| TTS hotline M2 | `zeroweight-ai/ZeroTTS`, chạy local | Cài hai extra rồi chạy lại setup (~1 GB) |

Để thử hotline realtime, chạy các lệnh sau trước khi khởi động server. Nếu server đang chạy, khởi động lại sau khi tải.

```powershell
uv sync --locked --extra tts --extra voice
uv run --no-sync python scripts/setup.py
uv run --no-sync python -m ecommerce_callcenter_agent.main
```

Dùng `uv run --no-sync python scripts/setup.py --check` để kiểm tra file local. Xem cách cài offline và xử lý lỗi tải model trong [hướng dẫn setup](docs/SETUP.md).

## 3. Chạy chấm chéo

### Hội thoại và trace JSONL

Chạy headless từ thư mục gốc repo. Mỗi lệnh runner sinh một trace theo [schema BTC](dataset/btc/schemas/trace_log.schema.json). Dùng đúng thư mục kịch bản cho cả hai cấu hình và bộ chấm.

```powershell
uv run --no-sync python run_eval.py --scenarios dataset/btc/test_set/public_sample --config full --out runs/btc-submit/full.jsonl
uv run --no-sync python run_eval.py --scenarios dataset/btc/test_set/public_sample --config baseline_no_memory --out runs/btc-submit/baseline.jsonl
uv run --no-sync python -X utf8 dataset/btc/eval/reference_eval.py --scenarios dataset/btc/test_set/public_sample --trace runs/btc-submit/full.jsonl --baseline runs/btc-submit/baseline.jsonl --out runs/btc-submit/report.json
```

- **Bộ test ẩn** dùng thư mục BTC cung cấp thay cho `dataset/btc/test_set/public_sample`. **Public team** dùng `dataset/generated/test_set/public` và một thư mục kết quả mới.
- **Full** nạp bộ nhớ xuyên phiên. **Baseline** chạy mỗi cuộc với bộ nhớ khách trống. Dùng cùng model, catalog, công cụ và số worker để đối chiếu.
- Lệnh chấm in các chỉ số A.6. `questions` và `claims` lấy từ lời agent bằng bộ trích tất định. `facts_used` và tham số tool là bằng chứng cho CCR. [Cách trích và tính điểm](docs/EVALUATION_REPORT.md#13-định-nghĩa-chỉ-số-và-đơn-vị-chấm)
- Trace chấm chứa giá trị tool đã thực thi theo hợp đồng BTC. Chỉ chia sẻ trace có dữ liệu riêng qua kênh chấm được cấp quyền. Log vận hành và dữ liệu gửi ra LLM có bước che PII. [Xử lý thông tin cá nhân](docs/DATASET.md#4-xử-lý-thông-tin-cá-nhân)

Để đo độ trễ M1 từ lượt khách, giữ một worker, thu ít nhất 100 lượt sau khi bỏ ba lượt warm-up và lưu cấu hình bằng `--keep-run-artifacts`. Chạy `uv run --no-sync python scripts/eval/latency_report.py runs/btc-submit/full.jsonl` với trace đủ mẫu. [Quy tắc đo của BTC](dataset/btc/eval/huong-dan-do-latency.md)

### ASR file và RAG

D01–D04 là WAV tổng hợp của team theo kịch bản và ground truth công khai. Ngày chấm, thay `--ground-truth` và `--audio-dir` bằng dữ liệu riêng BTC cấp. Đặt tên file trùng ID trong ground truth và để `<id>.segments.json` bên cạnh audio nếu có nhãn người nói. [Audio của team và cách tải](dataset/generated/README.md)

```powershell
uv run --no-sync python scripts/run_asr_eval.py --ground-truth dataset/btc/asr/ground_truth.json --audio-dir dataset/btc/asr/synthetic_audio --out runs/asr-submit
uv run --no-sync python evals/reference_eval.py --asr runs/asr-submit --out runs/asr-submit/btc-report.json
uv run --no-sync python scripts/run_rag_eval.py --qa rag/qa_labeled.json --audit-evidence --call-date 2026-10-15 --model jina-v3 --mode hybrid --out runs/rag-submit
uv run --no-sync python evals/reference_eval.py --rag runs/rag-submit/results/rag_results.json --out runs/rag-submit/btc-report.json
```

Chọn thư mục `--out` mới khi chạy lại. Báo cáo ASR có WER, CER, Entity Accuracy và kết quả tách người nói khi có nhãn. Báo cáo RAG có Recall@3/@5, multi-hop và tỷ lệ từ chối. `--audit-evidence` giữ ID các đoạn được truy xuất, kể cả lượt từ chối, để bộ chấm đối chiếu. Khi dùng scorer gốc cho RAG, giữ `eval/` và `rag/` cùng cấp trong gói BTC để script tìm được `qa_labeled.json`. [Giao thức ASR](docs/EVALUATION_REPORT.md#33-giao-thức-tái-chạy-asr) · [Thiết kế RAG](docs/specs/policy-rag.md)

## 4. Kịch bản demo C.6

1. **Cuộc 1.** Mở trang khách, chọn một định danh thử nghiệm. Hỏi máy lọc không khí cho phòng 25 m², nhà có trẻ nhỏ và ngân sách khoảng 5 triệu. Xem agent tư vấn, tra giá và ưu đãi. Kết thúc bằng “Để chị hỏi người nhà rồi gọi lại.”
2. **Cuộc 2.** Mở phiên mới dùng cùng định danh. Nói “Hôm trước chị có hỏi máy lọc không khí, giờ chồng chị đồng ý rồi. Giá vẫn như hôm trước đúng không?” So Call Brief và dòng thời gian trong Workspace với cuộc 1. Khi khách đồng ý rõ ràng, kiểm tra agent chốt đúng sản phẩm, giá và trạng thái đơn.
3. **Cuộc 3 · M2.** Dùng cùng định danh để hỏi tiến độ giao hàng hoặc dùng một ca đơn có biến thể để thử đổi size. Xem agent tham chiếu đúng đơn, cập nhật bộ nhớ hoặc bàn giao theo chính sách.
4. **Chạy chấm trực tiếp.** Sinh trace Full và Baseline rồi mở bảng A.6 bằng lệnh ở mục 3.

Trong Workspace, tab **Audio** nhận WAV mẫu D01. Để thử bàn giao, vào **Cài đặt & Giao diện**, điền mã nhân viên thử nghiệm, bấm **Lưu & kết nối**, rồi mở **Hàng đợi bàn giao**. Copilot chat nằm ở tab **Bàn giao**. Với hotline, chọn **Gọi hotline** ở trang khách, dùng micro và mở cùng cuộc gọi trong Workspace để nhận phiên, nói bằng micro và quan sát gợi ý/cảnh báo trong luồng thoại. [Hướng dẫn giao diện](frontend/README.md) · [Voice và Copilot](docs/specs/voice-and-copilot.md)

Xem [lệnh đo độ trễ hotline](docs/SETUP.md#đo-độ-trễ-hotline) nếu cần chạy loopback hai phiên đồng thời.

## 5. Kết quả và bằng chứng

### Hội thoại A.6

| Chỉ số | Public team, bảng A.6 · Baseline → Full (50 ca) | BTC mẫu công khai, report đính kèm · Baseline → Full (7 ca) |
| --- | ---: | ---: |
| TSR | 48,0% → **86,0%** | 71,4% → **100%** |
| RQR | 16,9% → **3,0%** | 17,6% → **0%** |
| CCR | 4,2% → **69,1%** | 9,5% → **81,0%** |
| HR giá và khuyến mãi | 14,6% → **2,0%** | 18,2% → **0%** |
| Guardrail ghi nhận | 0 → **0** | 0 → **0** |

Cột Public dùng trace đã chấm lại bằng extractor 2.4.3. Cột BTC lấy trực tiếp từ report JSON đính kèm. Report này ghi TTFT p95 **3,81 giây trên 52 dòng trace**. Xem điều kiện và cỡ mẫu của phép đo latency M1 ở mục 1.4. [Báo cáo A.6](docs/EVALUATION_REPORT.md#12-kết-quả-bảng-a6-full-và-baseline) · [Phép đo latency M1](docs/EVALUATION_REPORT.md#14-độ-trễ-backend-m1) · [Report mẫu BTC](docs/evidence/btc-public/agent-reference-report.json)

ASR trên 100 file team đạt **WER 10,8%, CER 6,1%, Entity Accuracy 85,6%**. RAG trên bộ 60 câu công khai BTC đạt **Recall@3 93,2% và Recall@5 100%**. Kết quả xếp hạng ASR và hội thoại do BTC chạy trên dữ liệu riêng. [Báo cáo ASR, RAG và giới hạn các phép đo M2](docs/EVALUATION_REPORT.md)

### Cải tiến C.5

Exemplar Bank lấy feedback từ kết quả nghiệp vụ và bộ chấm tự động, tạo đề xuất, kiểm tra PII và giữ đề xuất chờ người duyệt. Agent dùng release đã ghim và người phụ trách có thể quay lui. Cơ chế này mặc định tắt. Để mở giao diện cải tiến, bỏ dấu chú thích ở dòng `API_IMPROVEMENT_DB=data/improvement.sqlite3` trong `.env` rồi khởi động lại.

Thí nghiệm trên cùng chín kịch bản giữ **TSR 8/9** qua ba vòng. Số lượt dùng exemplar tăng từ **0 lên 12 rồi 18 trên 27 lượt**. [Quy trình duyệt, phát hành và quay lui](docs/specs/self-improvement.md) · [Bằng chứng ba vòng](docs/evidence/README.md)

## 6. Kiến trúc và mã nguồn

Luồng xử lý gồm chuẩn hóa tiếng Việt, nhận diện khách, nạp bộ nhớ và policy vào Call Brief, điều phối tool, xác minh phát ngôn và ghi nhớ có chọn lọc. Dự án chọn **MCP** để tách quyền và hợp đồng đọc/ghi nghiệp vụ khỏi agent, đồng thời dùng cùng giao diện tool cho demo và bộ chấm. Ba server gồm `mcp-memory`, `mcp-commerce` và `mcp-rag`. [Sơ đồ kiến trúc và vòng lặp](docs/ARCHITECTURE.md)

| Thư mục | Nội dung |
| --- | --- |
| `src/ecommerce_callcenter_agent/` | Harness LangGraph, API FastAPI, memory SQLite, MCP, guardrails, ASR/voice và C.5 |
| `frontend/` | Trang khách, Workspace, hotline và kiểm thử giao diện |
| `dataset/btc/`, `dataset/generated/` | Fixture dùng chung, schema BTC và dữ liệu team |
| `run_eval.py`, `scripts/`, `evals/` | Runner, setup, đánh giá, sinh dữ liệu và công cụ kiểm tra |
| `configs/`, `tests/`, `docs/` | Cấu hình model, MCP, voice, bộ kiểm thử và tài liệu |

Để chạy thêm kiểm thử giao diện, cài Node.js.

```powershell
uv run --no-sync python -X utf8 -m unittest discover -s tests -t .
node frontend/tests/run.cjs
```

Cải tiến dùng dữ liệu, bộ nhớ, prompt và điều phối. Dữ liệu demo của team là dữ liệu tổng hợp. Agent nói rõ vai trò trợ lý tự động khi khách hỏi và đối chiếu giá, tồn kho, khuyến mãi với tool nghiệp vụ.

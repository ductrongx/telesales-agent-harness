# Kho Lưu Trữ Đối Chiếu — Nhật Ký Benchmark & Tài Liệu Kỹ Thuật Gốc

> Thư mục này lưu giữ **nguyên bản 100%** toàn bộ nhật ký chạy thực nghiệm, bảng phân rã số đo từng lần chạy và các bản đặc tả chi tiết ban đầu để nhóm đối chiếu số liệu khi biên soạn báo cáo, slide thuyết trình và kịch bản demo.
>
> Bộ tài liệu chính thức đã được biên tập gọn, sạch và chuẩn hóa theo đúng yêu cầu nộp BTC nằm ở thư mục cha (`../ARCHITECTURE.md`, `../DATASET.md`, `../EVALUATION_REPORT.md`, `../SETUP.md`) và `../specs/`.

---

## 1. Nhật ký Benchmark & Bằng chứng Số đo (`benchmarks/`)

| Tài liệu gốc lưu trữ | Nội dung số liệu chi tiết bên trong | Đã tổng hợp vào tài liệu nộp chính |
| :--- | :--- | :--- |
| [benchmarks/BENCHMARK.md](benchmarks/BENCHMARK.md) | Toàn bộ lịch sử đo Agent qua các vòng tối ưu, bảng chính thức `2026-11-28` (`full` vs `baseline_no_memory` trên BTC & Public), chi phí KV-cache và phân tích từng cờ lỗi | [../EVALUATION_REPORT.md](../EVALUATION_REPORT.md) (Mục 2, 5, 7, 8) |
| [benchmarks/ASR_BENCHMARK.md](benchmarks/ASR_BENCHMARK.md) | Bảng đo `WER`, `CER`, `Entity Accuracy`, `Diarization` trên `D01–D04` của BTC, tập 220 WAV sạch và 55 WAV nhiễu | [../EVALUATION_REPORT.md](../EVALUATION_REPORT.md) (Mục 4) & [../specs/voice-and-copilot.md](../specs/voice-and-copilot.md) |
| [benchmarks/BENCHMARK_VOICE.md](benchmarks/BENCHMARK_VOICE.md) | Nhật ký đo từng chặng (waterfall) Voice Realtime WebRTC, `TTFA p50/p95`, `Call Brief`, câu đệm và Barge-in với 2 phiên đồng thời | [../EVALUATION_REPORT.md](../EVALUATION_REPORT.md) (Mục 5) & [../specs/voice-and-copilot.md](../specs/voice-and-copilot.md) |
| [benchmarks/BTC_REACHABILITY_AUDIT.md](benchmarks/BTC_REACHABILITY_AUDIT.md) | Kiểm toán độc lập tính khả đạt của 7 kịch bản mẫu BTC trên dữ liệu seed gốc (`SAMPLE-03/call_2`) | [../EVALUATION_REPORT.md](../EVALUATION_REPORT.md) (Mục 1.1) |
| [benchmarks/C5_EXPANDED_EXPERIMENT.md](benchmarks/C5_EXPANDED_EXPERIMENT.md) | Kết quả thực nghiệm mở rộng 65 kịch bản của cơ chế C.5 và quyết định giữ cổng an toàn `Quality Gate` | [../EVALUATION_REPORT.md](../EVALUATION_REPORT.md) (Mục 6.2) & [../specs/self-improvement.md](../specs/self-improvement.md) |
| `benchmarks/evidence/` | Các tệp JSON báo cáo gốc (`baseline-v0`, `issue-23`) phục vụ tra cứu chi tiết từng ca | Tư liệu gốc đối chiếu số liệu |

---

## 2. Tài liệu Thiết kế & Quy trình Gốc trước khi Chuẩn hóa (`legacy-specs/`)

| Tài liệu gốc lưu trữ | Nội dung gốc | Tài liệu mới đã viết lại sạch & chuẩn hóa |
| :--- | :--- | :--- |
| [legacy-specs/MEMORY.md](legacy-specs/MEMORY.md) | Thiết kế chi tiết 4 tầng bộ nhớ, đường ghi `L1–L5`, TTL, dùng chung SĐT và `memory.erase` | [../specs/memory-architecture.md](../specs/memory-architecture.md) & [../ARCHITECTURE.md](../ARCHITECTURE.md) |
| [legacy-specs/RAG.md](legacy-specs/RAG.md) | Chi tiết parser chính sách, Jina v3 Hybrid RRF và bảng kiểm định 60 câu hỏi BTC | [../specs/policy-rag.md](../specs/policy-rag.md) & [../EVALUATION_REPORT.md](../EVALUATION_REPORT.md) |
| [legacy-specs/VOICE_REALTIME_DESIGN.md](legacy-specs/VOICE_REALTIME_DESIGN.md) | Thiết kế chi tiết WebRTC, RNNoise VAD, SmartTurn, STT, ZeroTTS, Barge-in & Copilot | [../specs/voice-and-copilot.md](../specs/voice-and-copilot.md) |
| [legacy-specs/ASR_AND_EVAL_ARCHITECTURE.md](legacy-specs/ASR_AND_EVAL_ARCHITECTURE.md) | Kiến trúc xử lý ghi âm offline, tách người nói và bộ quy tắc trích xuất đánh giá `speech_rules.py` | [../specs/voice-and-copilot.md](../specs/voice-and-copilot.md) & [../EVALUATION_REPORT.md](../EVALUATION_REPORT.md) |
| [legacy-specs/C5_IMPROVEMENT.md](legacy-specs/C5_IMPROVEMENT.md) | Thiết kế vòng lặp cải tiến C.5 (Knowledge Gap Loop, Exemplar Bank, thực nghiệm Vòng 0 → Vòng 1) | [../specs/self-improvement.md](../specs/self-improvement.md) |
| [legacy-specs/tool_contract.md](legacy-specs/tool_contract.md) | Hợp đồng lược đồ JSON và phân quyền của 3 máy chủ MCP | [../specs/mcp-tools.md](../specs/mcp-tools.md) |
| [legacy-specs/dataset_generation.md](legacy-specs/dataset_generation.md) | Quy trình chi tiết sinh hội thoại 2 vai, hậu kiểm, trộn nhiễu TTS và tách public/private | [../DATASET.md](../DATASET.md) |
| [legacy-specs/run-eval.md](legacy-specs/run-eval.md) | Sổ tay các lệnh CLI chạy đánh giá Agent, RAG, ASR và Voice | [../SETUP.md](../SETUP.md) & [../../README.md](../../README.md) |
| [legacy-specs/evaluation-trace-flow.md](legacy-specs/evaluation-trace-flow.md) | Luồng sinh trace `.jsonl` và ánh xạ trường chấm điểm với `reference_eval.py` | [../EVALUATION_REPORT.md](../EVALUATION_REPORT.md) (Mục 1.3) |
| [legacy-specs/PROPOSAL_CONTEXT_CACHE.md](legacy-specs/PROPOSAL_CONTEXT_CACHE.md) | Thiết kế cố định tiền tố prompt để đạt tỷ lệ trúng KV-cache ~89–90% | [../ARCHITECTURE.md](../ARCHITECTURE.md) (Mục 3.3 & 8) |

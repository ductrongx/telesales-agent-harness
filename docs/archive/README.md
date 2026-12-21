# Nhật ký benchmark và thiết kế trước đây

Các tệp ở đây mô tả từng thời điểm triển khai và từng lần đo. Để cài đặt hoặc chấm bản hiện tại, bắt đầu từ [README](../../README.md) và [báo cáo đánh giá](../EVALUATION_REPORT.md).

Xem thêm [báo cáo tích hợp giao diện](ui-integration.md) tại thời điểm nghiệm thu. Các con số về endpoint trong báo cáo này thuộc phiên bản cũ.

## 1. Nhật ký Benchmark & Bằng chứng Số đo (`benchmarks/`)

| Tài liệu gốc lưu trữ | Nội dung số liệu chi tiết bên trong | Đã tổng hợp vào tài liệu nộp chính |
| :--- | :--- | :--- |
| [benchmarks/BENCHMARK.md](benchmarks/BENCHMARK.md) | Kết quả Full/Baseline, chi phí và nhật ký tối ưu Agent | [Hội thoại A.6](../EVALUATION_REPORT.md#12-kết-quả-bảng-a6-full-và-baseline) |
| [benchmarks/ASR_BENCHMARK.md](benchmarks/ASR_BENCHMARK.md) | Kết quả ASR từng đợt và kiểm kê gói WAV của nhóm | [ASR offline](../EVALUATION_REPORT.md#3-asr-offline--team100-và-btc-4-file) |
| [benchmarks/BENCHMARK_VOICE.md](benchmarks/BENCHMARK_VOICE.md) | Nhật ký đo từng chặng (waterfall) Voice Realtime WebRTC, `TTFA p50/p95`, `Call Brief`, câu đệm và Barge-in với 2 phiên đồng thời | [../EVALUATION_REPORT.md](../EVALUATION_REPORT.md) (Mục 5) & [../specs/voice-and-copilot.md](../specs/voice-and-copilot.md) |
| [benchmarks/BTC_REACHABILITY_AUDIT.md](benchmarks/BTC_REACHABILITY_AUDIT.md) | Kiểm toán độc lập tính khả đạt của 7 kịch bản mẫu BTC trên dữ liệu seed gốc (`SAMPLE-03/call_2`) | [../EVALUATION_REPORT.md](../EVALUATION_REPORT.md) (Mục 1.1) |
| [benchmarks/C5_EXPANDED_EXPERIMENT.md](benchmarks/C5_EXPANDED_EXPERIMENT.md) | Kết quả thực nghiệm mở rộng 65 kịch bản của C.5 | [Đối chứng Exemplar Bank](../EVALUATION_REPORT.md#73-thử-nghiệm-đối-chứng-exemplar-bank-16112026) |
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
| [legacy-specs/tool_contract.md](../../dataset/generation/label_test/tool_contract.md) | Hợp đồng lược đồ JSON và phân quyền của 3 máy chủ MCP | [../specs/mcp-tools.md](../specs/mcp-tools.md) |
| [legacy-specs/dataset_generation.md](legacy-specs/dataset_generation.md) | Quy trình chi tiết sinh hội thoại 2 vai, hậu kiểm, trộn nhiễu TTS và tách public/private | [../DATASET.md](../DATASET.md) |
| [legacy-specs/run-eval.md](legacy-specs/run-eval.md) | Sổ tay các lệnh CLI chạy đánh giá Agent, RAG, ASR và Voice | [../SETUP.md](../SETUP.md) & [../../README.md](../../README.md) |
| [legacy-specs/evaluation-trace-flow.md](legacy-specs/evaluation-trace-flow.md) | Luồng sinh trace `.jsonl` và ánh xạ trường chấm điểm với `reference_eval.py` | [../EVALUATION_REPORT.md](../EVALUATION_REPORT.md) (Mục 1.3) |
| [legacy-specs/PROPOSAL_CONTEXT_CACHE.md](legacy-specs/PROPOSAL_CONTEXT_CACHE.md) | Đề xuất cố định tiền tố prompt để tăng tỷ lệ trúng KV cache | [Chi phí LLM](../EVALUATION_REPORT.md#15-chi-phí-llm) |

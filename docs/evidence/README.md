# Tệp đối chiếu đánh giá

| Phép đo | Tệp |
| --- | --- |
| Agent A.6 với 7 kịch bản mẫu BTC | [Báo cáo của bộ chấm gốc](btc-public/agent-reference-report.json) |
| Tool-Call Accuracy trên mẫu BTC | [Điểm Full/Baseline và mã băm trace](btc-public/tool-call-accuracy.json) |
| Tool-Call Accuracy trên Public 50 của nhóm | [Điểm Full/Baseline, ca trượt và mã băm trace](team-public/tool-call-accuracy.json) |
| Tool-Call Accuracy, bộ BTC và bộ nhóm công khai | [Báo cáo theo cấu hình và script chấm](tool-accuracy/) |
| Simulator, 3 seed | [Báo cáo](simulator-m2/simulator_report.json), [log 30 cuộc](simulator-m2/simulator_log_complete.jsonl) và trace ở [mục 8.1](../EVALUATION_REPORT.md#81-customer-simulator-m2) |
| LLM Judge công khai BTC | [Tổng hợp](human-judge/judge_summary.json), [phiếu chấm người](human-judge/human_samples.csv) và [trạng thái đối chiếu](human-judge/human_alignment_status.json) |
| Hotline Whisper trên Windows | [Hai lượt smoke WebRTC đồng thời](voice-m2/whisper-windows-smoke.json) |
| RAG, 60 câu BTC | [Điểm truy hồi](btc-public/rag-scores.json) |
| ASR, WAV tự tạo theo D01–D04 | [Kết quả đã đối chiếu scorer BTC](btc-public/asr-scorer-parity.json) |
| C.5, 3 vòng Exemplar Bank | [Kết quả và mã băm](c5/three-round-report.json) |

Mỗi tệp dùng mẫu số của lần chạy ghi trong đó. README trình bày kết quả trên 50 kịch bản công khai của nhóm. Bảng A.6 và các phân tích ca lỗi dùng các lượt đo được liệt kê trong báo cáo. [Phạm vi và nguồn số liệu](../EVALUATION_REPORT.md#21-phạm-vi-và-nguồn-bằng-chứng)

Kịch bản nội bộ, trace C.5 và nhật ký chấm từng cặp được lưu riêng. Các trace simulator trong thư mục bằng chứng đã che định danh CRM. Báo cáo điểm ghi kết quả của lần chạy gốc.

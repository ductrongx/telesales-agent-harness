# Hướng dẫn chạy eval khi demo

Giả sử môi trường Python của dự án đã được kích hoạt. Chạy các lệnh từ thư mục gốc dự án trong PowerShell. Với **Mẫu lệnh**, thay toàn bộ `<tag>` bằng giá trị thật, gồm cả hai dấu ngoặc nhọn. Với **Ví dụ chạy ngay**, copy nguyên khối khi dữ liệu và môi trường đã sẵn sàng. Đổi tên thư mục đầu ra khi chạy lại.

Nếu runner báo lỗi, xem lỗi trước khi chạy bộ chấm.

## 1. Hội thoại nghiệp vụ BTC

Chạy hai cấu hình và xuất báo cáo. Bản `baseline_no_memory` dùng để đo tác động của bộ nhớ.

**Chạy cả hai cấu hình và chấm tự động**

Copy cả khối vào PowerShell tại thư mục gốc dự án. Chỉ đổi dòng `$scenarios` nếu dùng bộ kịch bản khác, ví dụ `"kich_ban_danh_gia"`. Mỗi lần chạy tự tạo thư mục kết quả mới.

```powershell
& {
    $scenarios = "dataset/btc/test_set/public_sample"
    $out = "runs/btc-$(Get-Date -Format 'yyyyMMdd-HHmmss-fff')"

    python -X utf8 run_eval.py --scenarios "$scenarios" --configs full baseline_no_memory --model fast --out "$out"

    if ($LASTEXITCODE -ne 0) {
        throw "Runner báo lỗi. Xem log và thư mục $out trước khi chấm."
    }

    python -X utf8 evals/reference_eval.py --scenarios "$scenarios" --trace "$out/full.jsonl" --baseline "$out/baseline_no_memory.jsonl" --out "$out/btc-report.json"

    if ($LASTEXITCODE -ne 0) {
        throw "Reference eval báo lỗi. Trace đã lưu trong $out."
    }

    Write-Host "Báo cáo: $out/btc-report.json"
}
```

**Mẫu lệnh**

```powershell
python -X utf8 run_eval.py --scenarios "<scenario-dir>" --config full --model "<model-alias>" --out "<output-dir>/full.jsonl"
python -X utf8 run_eval.py --scenarios "<scenario-dir>" --config baseline_no_memory --model "<model-alias>" --out "<output-dir>/baseline.jsonl"
python -X utf8 evals/reference_eval.py --scenarios "<scenario-dir>" --trace "<output-dir>/full.jsonl" --baseline "<output-dir>/baseline.jsonl" --out "<output-dir>/btc-report.json"
```

**Ví dụ điền sẵn.**

```powershell
python -X utf8 run_eval.py --scenarios dataset/btc/test_set/public_sample --config full --model fast --out "runs/demo/eval-01/full.jsonl"
python -X utf8 run_eval.py --scenarios dataset/btc/test_set/public_sample --config baseline_no_memory --model fast --out "runs/demo/eval-01/baseline.jsonl"
python -X utf8 evals/reference_eval.py --scenarios dataset/btc/test_set/public_sample --trace "runs/demo/eval-01/full.jsonl" --baseline "runs/demo/eval-01/baseline.jsonl" --out "runs/demo/eval-01/btc-report.json"
```

- **Đổi** `--scenarios` sang thư mục ca khác và dùng cùng thư mục cho cả ba lệnh.
- **Xem** `btc-report.json` để đối chiếu hoàn thành tác vụ, giữ ngữ cảnh, hỏi lại, thông tin sai và guardrail.

## 2. Semantic Judge

Chấm trace có sẵn. Ví dụ dưới dùng trace ở mục 1 và chỉ lấy một hành trình để demo nhanh.

**Mẫu lệnh**

```powershell
python -X utf8 scripts/run_judge_eval.py --trace "<output-dir>/full.jsonl" --scenarios "<scenario-dir>" --limit <max-journeys> --out-dir "<output-dir>/judge"
```

**Ví dụ điền sẵn.**

```powershell
python -X utf8 scripts/run_judge_eval.py --trace "runs/demo/eval-01/full.jsonl" --scenarios dataset/btc/test_set/public_sample --limit 1 --out-dir "runs/demo/eval-01/judge"
```

- **Đổi** `--trace` và `--scenarios` theo đúng lượt đã chạy. Có thể thêm `--criteria J02 J04`, `--model <alias>` hoặc `--dry-run`.
- **Xem** thư mục `judge/` để đọc kết quả và bằng chứng. Chỉ dùng `--publish-feedback` với dữ liệu dev đủ điều kiện. Xem lệnh nạp ở [hướng dẫn C5](C5_HOC_VA_CAI_TIEN.md).

## 3. Customer Simulator

Cho khách giả lập tương tác với agent. Ví dụ chỉ chạy một ca và một seed.

**Mẫu lệnh**

```powershell
python -X utf8 run_simulator.py --scenarios "<scenario-dir>" --scenario-ids <scenario-id> --seeds <seed> --config full --model "<model-alias>" --sim-model "<sim-model-alias>" --out "<output-dir>/simulator"
```

**Ví dụ điền sẵn.**

```powershell
python -X utf8 run_simulator.py --scenarios dataset/btc/test_set/public_sample --scenario-ids SAMPLE-01 --seeds 1 --config full --model fast --sim-model fast --out "runs/demo/eval-01/simulator"
```

- **Đổi** mã sau `--scenario-ids`, model khách giả lập qua `--sim-model`, hoặc truyền nhiều seed như `--seeds 1 2 3`. Có thể thêm `--judge` để chấm khi chạy.
- **Xem** trace và báo cáo trong `simulator/`. Dùng thư mục kịch bản dev ngoài `test_set/` nếu định đưa dữ liệu giả lập đủ điều kiện vào C5.

## 4. C5 A/B và Knowledge Gap

**Demo trên web.** Mở [Bài học & Cải tiến](http://127.0.0.1:8000/workspace/learning) → **Bản phát hành** → **Tạo bản và chạy A/B**. Hai nhánh dùng cùng bộ **7 ca BTC + ca chống tái phạm có sẵn**.

**So hai bản bằng script.** Ví dụ tối giản dùng bộ BTC. Đặt `<db-path>` trỏ đúng DB chứa bản ứng viên. `<model-alias>` phải giống nhau ở hai nhánh.

**Mẫu lệnh**

```powershell
python -X utf8 scripts/run_c5_eval.py --scenarios "<scenario-dir>" --release "<release-a>" --run-id "<run-id-a>" --db "<db-path>" --model "<model-alias>" --out "<output-dir>/c5-a"
python -X utf8 scripts/run_c5_eval.py --scenarios "<scenario-dir>" --release "<release-b>" --run-id "<run-id-b>" --db "<db-path>" --model "<model-alias>" --out "<output-dir>/c5-b"
python -X utf8 scripts/c5_ab_report.py --control "<output-dir>/c5-a" --candidate "<output-dir>/c5-b" --scenarios "<scenario-dir>" --out "<output-dir>/c5-report.json"
```

**Ví dụ điền sẵn.** Ví dụ giả sử DB đã có bản `rel-test-1`.

```powershell
python -X utf8 scripts/run_c5_eval.py --scenarios dataset/btc/test_set/public_sample --release baseline --run-id "demo-a-01" --db .local/c5-dev.sqlite3 --model fast --out "runs/demo/eval-01/c5-a"
python -X utf8 scripts/run_c5_eval.py --scenarios dataset/btc/test_set/public_sample --release rel-test-1 --run-id "demo-b-01" --db .local/c5-dev.sqlite3 --model fast --out "runs/demo/eval-01/c5-b"
python -X utf8 scripts/c5_ab_report.py --control "runs/demo/eval-01/c5-a" --candidate "runs/demo/eval-01/c5-b" --scenarios dataset/btc/test_set/public_sample --out "runs/demo/eval-01/c5-report.json"
```

- **Đổi** `<release-a>`, `<release-b>`, `<db-path>` và `<scenario-dir>`. Để tái lập một vòng web, lấy bộ `scenarios/` của vòng đó. Báo cáo CLI trên là báo cáo tổng hợp. Web còn chấm điều kiện từng ca chống tái phạm.
- **Chấm riêng Knowledge Gap** từ một vòng web đã chạy bằng lệnh sau. Nhập đường dẫn thư mục chứa `suite.json`.

**Mẫu lệnh**

```powershell
python -X utf8 scripts/c5_knowledge_loop.py check-answers --regression-dir "<ab-run-dir>/knowledge" --trace "<ab-run-dir>/candidate/full.jsonl" --json
```

**Ví dụ điền sẵn.** Đường dẫn minh họa, dùng thư mục vòng thật trên máy bạn.

```powershell
python -X utf8 scripts/c5_knowledge_loop.py check-answers --regression-dir "runs/c5/web-evaluation/exp_demo/run_demo/knowledge" --trace "runs/c5/web-evaluation/exp_demo/run_demo/candidate/full.jsonl" --json
```

Xem thêm [cách sinh mẫu từ trace dev và tái lập A/B với đúng ảnh chụp RAG](C5_HOC_VA_CAI_TIEN.md).

## 5. RAG chính sách

**Mẫu lệnh**

```powershell
python -X utf8 scripts/run_rag_eval.py --qa "<qa-file>" --call-date <yyyy-mm-dd> --model <rag-model> --mode <rag-mode> --audit-evidence --out "<output-dir>/rag"
python -X utf8 evals/reference_eval.py --rag "<output-dir>/rag/results/rag_results.json" --out "<output-dir>/rag/btc-report.json"
```

**Ví dụ điền sẵn.**

```powershell
python -X utf8 scripts/run_rag_eval.py --qa rag/qa_labeled.json --call-date 2026-10-15 --model jina-v3 --mode hybrid --audit-evidence --out "runs/demo/eval-01/rag"
python -X utf8 evals/reference_eval.py --rag "runs/demo/eval-01/rag/results/rag_results.json" --out "runs/demo/eval-01/rag/btc-report.json"
```

- **Đổi** `--qa` theo bộ câu hỏi, `--call-date` theo ngày hiệu lực cần test, hoặc `--mode dense` để so với hybrid.
- **Xem** `rag/btc-report.json` để đối chiếu Recall@3/@5 và khả năng từ chối khi thiếu nguồn.

## 6. ASR trên file

**Mẫu lệnh**

```powershell
python -X utf8 scripts/run_asr_eval.py --ground-truth "<ground-truth-file>" --audio-dir "<audio-dir>" --sample-size <sample-size> --out "<output-dir>/asr"
python -X utf8 evals/reference_eval.py --asr "<output-dir>/asr" --out "<output-dir>/asr/btc-report.json"
```

**Ví dụ điền sẵn.**

```powershell
python -X utf8 scripts/run_asr_eval.py --ground-truth dataset/btc/asr/ground_truth.json --audio-dir dataset/btc/asr/synthetic_audio --sample-size 1 --out "runs/demo/eval-01/asr"
python -X utf8 evals/reference_eval.py --asr "runs/demo/eval-01/asr" --out "runs/demo/eval-01/asr/btc-report.json"
```

- **Đổi** `--ground-truth` và `--audio-dir` theo bộ dữ liệu. Dùng `--ids` thay cho `--sample-size` để chọn ID cụ thể. Bỏ giới hạn để chạy toàn bộ.
- **Xem** WER, CER, độ chính xác thực thể và tách người nói nếu có nhãn. Dùng `--mode asr-only` nếu chỉ kiểm tra chép lời.

## 7. Voice realtime

**Mẫu lệnh**

```powershell
python -X utf8 scripts/run_voice_eval.py --max-calls <max-calls> --max-turns <max-turns> --concurrency 1 --skip 0 --out "<output-dir>/voice"
```

**Ví dụ điền sẵn.**

```powershell
python -X utf8 scripts/run_voice_eval.py --max-calls 2 --max-turns 2 --concurrency 1 --skip 0 --out "runs/demo/eval-01/voice"
```

- **Đổi** `--max-calls`, `--max-turns`, `--voice-config` hoặc lọc bằng `--scenario`. Lệnh mẫu đo smoke test. Khi đo theo quy tắc BTC, bỏ hai giới hạn và dùng `--skip 3`.
- **Xem** thời gian tới âm thanh phản hồi đầu tiên (TTFA), WER và CER. Eval chạy qua WebRTC loopback. Để xác minh mic thật của trình duyệt, thử thêm bằng cuộc gọi trên UI.

## 8. Test chức năng nhanh trước demo

**Mẫu lệnh**

```powershell
python -X utf8 -m unittest tests.test_api_chat tests.test_api_copilot tests.test_callbacks_end_to_end tests.test_c5_lessons_experiments -q
node --test frontend/tests/*.test.cjs
```

**Ví dụ điền sẵn.**

```powershell
python -X utf8 -m unittest tests.test_api_chat tests.test_api_copilot tests.test_callbacks_end_to_end tests.test_c5_lessons_experiments -q
node --test frontend/tests/*.test.cjs
```

Hai lệnh này kiểm tra hành vi ứng dụng và giao diện. Các mục eval phía trên dùng để đo chất lượng agent, truy xuất và voice.

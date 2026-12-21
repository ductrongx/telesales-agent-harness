# Cải tiến agent từ phản hồi

Trang [Bài học & Cải tiến](http://127.0.0.1:8000/workspace/learning) dùng để ghi nhận vấn đề, duyệt cách xử lý và đánh giá bản ứng viên trước khi áp dụng cho agent. Nhân viên và người phụ trách thao tác trên web. Phần chạy script ở cuối tài liệu dành cho dev cần tạo trace, chấm hoặc tái lập kết quả.

## Kiến trúc

```mermaid
flowchart TD
    staff["Nhân viên gửi phản hồi"] --> intake["Tiếp nhận và phân loại"]
    live["Phiên chat hoặc cuộc gọi đã kết thúc"] --> signals["Ghi nhận chủ đề đã tra nhưng chưa trả lời được"]
    signals --> intake
    dev["Kịch bản dev giả lập"] --> trace["Runner tạo trace JSONL"]
    trace --> judge["Semantic Judge chấm trace"]
    judge --> publish["Đưa lỗi đủ điều kiện vào kho phản hồi"]
    publish --> intake
    trace --> outcome["Chấm kết quả nghiệp vụ và nạp tín hiệu"]
    outcome --> draft["Sinh hội thoại mẫu"]
    intake --> gap["Knowledge Gap"]
    intake --> lesson["Reflection · bài học tư vấn"]
    gap --> policy["Chọn hoặc thêm nguồn chính thức"]
    policy --> rag["Chỉ mục RAG dùng khi agent tra chính sách"]
    policy --> reg["Lưu ca chống tái phạm"]
    lesson --> skill["Đề xuất kỹ năng"]
    skill --> review["Người phụ trách duyệt"]
    draft --> review
    review --> release["Đóng gói bản ứng viên"]
    release --> suite["Chốt bộ kiểm thử của vòng A/B"]
    reg --> suite
    btc["7 ca BTC công khai"] --> suite
    suite --> a["Chạy bản A · bản đang áp dụng"]
    suite --> b["Chạy bản B · bản ứng viên"]
    a --> gate["Chấm từng ca và cổng chất lượng"]
    b --> gate
    gate -->|Đạt| activate["Người phụ trách kích hoạt"]
    gate -->|Không đạt| revise["Sửa bản ứng viên và đánh giá lại"]
    activate --> runtime["Agent dùng bản mới ở phiên tiếp theo"]
```

Backend FastAPI lưu phản hồi, bằng chứng, bài học, đề xuất, bản phát hành và kết quả A/B trong SQLite theo `API_IMPROVEMENT_DB`. Các lượt đánh giá tạo trace và báo cáo riêng trong `runs/c5/`. Chỉ mục RAG phục vụ tra chính sách, còn bản phát hành C5 chứa kỹ năng và hội thoại mẫu đã duyệt. Agent chọn nội dung phù hợp với từng lượt tư vấn.

## Các luồng nghiệp vụ

### 1. Phản hồi và Reflection

| Đầu vào | Luồng hiện tại |
| --- | --- |
| **Agent thiếu thông tin** | Tạo hoặc gộp vào **Câu hỏi thiếu tài liệu**. |
| **Khách phải nhắc lại**, **Phải chuyển nhân viên**, đánh giá **👎** | Tạo hoặc cập nhật **Bài học tư vấn**. |
| **Agent trả lời sai** | Có thể tạo cả câu hỏi thiếu tài liệu lẫn bài học, tùy dữ liệu phản hồi đủ điều kiện cho nhánh nào. |
| Đánh giá **👍** | Lưu vào lịch sử phản hồi. |
| **Luồng tự động** | Lỗi đủ điều kiện từ Semantic Judge có thể đi qua cùng bộ phân loại. Khi phiên thật kết thúc, runtime cũng có thể ghi nhận một số chủ đề chính sách đã tra mà chưa trả lời được. |

Với bài học rủi ro thông thường, lần gặp đầu tiên để theo dõi. Từ lần thứ hai, người phụ trách có thể đề xuất kỹ năng nếu qua các điều kiện kiểm tra. Kỹ năng đã duyệt được chọn khi tạo bản ứng viên. Gửi feedback trên web xử lý ngay phản hồi đó. Chấm một trace bằng Semantic Judge là thao tác riêng của dev.

### 2. Knowledge Gap

1. Vào **Cần xử lý → Câu hỏi thiếu tài liệu**, mở nhóm câu hỏi cần giải quyết.
2. Chọn tài liệu chính thức đã lập chỉ mục hoặc tải lên tệp Markdown chính sách mới. Khi thêm tệp hợp lệ, backend xây lại chỉ mục RAG.
3. Ghi lý do và bấm **Lưu kết quả**. Backend chỉ khép câu hỏi khi truy xuất được nguồn đã chọn. Giữ tùy chọn **Sinh ca kiểm thử chống tái phạm** để lưu câu hỏi và nguồn kỳ vọng.
4. Khi chạy A/B, các ca đã lưu đủ điều kiện được thêm vào bộ test và chấm trên trace của từng nhánh. Kiểm tra hồi quy đối chiếu nguồn và dấu hiệu câu trả lời thiếu căn cứ theo các quy tắc đã có.

Thêm chính sách lên kho tri thức là luồng cập nhật RAG. Vòng A/B trên web hiện dùng **cùng một ảnh chụp chỉ mục RAG** ở cả hai nhánh. Kết quả cho biết mỗi bản trả lời ra sao với kho tri thức đó. Muốn đo tác động của riêng tài liệu vừa thêm thì cần giữ và so sánh hai phiên bản chỉ mục.

### 3. Exemplar Bank

1. Bật `API_C5_DEMO_ENABLED=true` để hiện nút **Sinh hội thoại mẫu từ ca thử** ở **Cần xử lý → Duyệt đề xuất**.
2. Backend chạy kịch bản dev `C5OK-007`, chấm trace và lưu kết quả. Ca chốt đơn cần có đơn được xác nhận, ca đánh giá đạt và qua kiểm tra an toàn thì mới được xét sinh mẫu.
3. Bộ rút trích diễn đạt lại hội thoại, lọc thông tin cá nhân và kiểm chứng nội dung theo bằng chứng. Đề xuất xuất hiện trong hàng chờ duyệt.
4. Người phụ trách duyệt mẫu và chọn mẫu khi đóng gói bản ứng viên. Hiện nguồn sinh mẫu tự động của nút web là **ca dev giả lập**. Tự chọn và rút mẫu từ phiên khách thật là phần chưa triển khai.

### 4. A/B, phát hành và quay lui

1. Vào **Bản phát hành**, chọn nội dung đã duyệt và bấm **Tạo bản và chạy A/B**. Có thể mở tab **Thử nghiệm A/B** để tạo vòng mới cho hai bản đã có.
2. Backend tạo bộ kiểm thử `btc-plus-regression` cho vòng chạy. **7 ca BTC** là dữ liệu ban đầu. Các ca có thể bổ sung gồm câu hỏi Knowledge Gap đã khép có ca hồi quy, tình huống hỏi lại dựng từ bài học và kịch bản dev truy về được từ Semantic Judge hoặc bằng chứng của hội thoại mẫu. Kết quả ghi rõ nội dung chưa có ca chạy được.
3. **Bản A và bản B đều chạy lại** trên cùng bản sao bộ test, cùng model và cùng ảnh chụp chỉ mục RAG. Trace gốc cung cấp bằng chứng để xây ca, còn điểm A và B lấy từ hai lượt chạy mới.
4. Web hiện số ca BTC, số ca bổ sung, kết quả từng ca hồi quy và các chỉ số chung. Bản ứng viên trượt ca chống tái phạm sẽ bị đánh **Không đạt**, kể cả khi điểm tổng đủ tốt.
5. Khi lần đầu kích hoạt một bản trên web, API yêu cầu có vòng A/B đạt với bản đang áp dụng làm đối chứng. Người phụ trách xác nhận kích hoạt. Bản từng áp dụng có thể được chọn để quay lui. Agent giữ bản đã chọn cho các phiên đang diễn ra, phiên mới dùng bản vừa kích hoạt.

## Hướng dẫn chạy script trên PowerShell

Chạy từ thư mục gốc repo. Cài môi trường và cấu hình model theo [README](../../README.md) hoặc [hướng dẫn setup](../SETUP.md). Các ví dụ lưu vào **DB thử nghiệm** để các lượt dev không ghi nhầm vào kho đang phục vụ Workspace.

```powershell
$py = '.\.venv\Scripts\python.exe'
$db = '.local/c5-dev.sqlite3'
$dev = 'dataset/generated/dev_scenarios/c5_order_confirm_single/scenarios'
$run = "c5-dev-$(Get-Date -Format 'yyyyMMdd-HHmmss')"
$out = "runs/c5/$run"
```

Nếu muốn mở đúng DB này trên web, đặt `API_IMPROVEMENT_DB=.local/c5-dev.sqlite3` trong môi trường dành cho server dev. Có thể đặt `API_DEFAULT_REVIEWER=staff-qc-01` cho thao tác thử trên UI. Nạp lại cấu hình khi khởi động server bằng lệnh dưới đây.

```powershell
& $py -X utf8 -m ecommerce_callcenter_agent.main
```

Dùng kịch bản dev giả lập đã được cho phép ở ngoài `test_set/` khi nạp dữ liệu học. Bộ BTC công khai dành cho đánh giá.

### A. Tạo trace, chấm nghiệp vụ và sinh hội thoại mẫu

```powershell
& $py -X utf8 scripts/improvement/run_c5_eval.py --scenarios $dev --release baseline --run-id $run --out $out --db $db --model fast
if ($LASTEXITCODE -ne 0) { throw "Chạy ca dev thất bại. Xem $out/run.json" }

& $py -X utf8 evals/reference_eval.py --scenarios $dev --trace "$out/full.jsonl" --out "$out/reference-report.json"
if ($LASTEXITCODE -ne 0) { throw 'Chấm nghiệp vụ thất bại' }

& $py -X utf8 -m ecommerce_callcenter_agent.improvement.cli --db $db feedback ingest --trace "$out/full.jsonl" --scenarios $dev --eval-report "$out/reference-report.json" --run-id $run --c5-synthetic
if ($LASTEXITCODE -ne 0) { throw 'Nạp tín hiệu đánh giá thất bại' }

& $py -X utf8 -m ecommerce_callcenter_agent.improvement.cli --db $db proposal generate --trace "$out/full.jsonl" --scenarios $dev --run-id $run --model fast --c5-synthetic
if ($LASTEXITCODE -ne 0) { throw 'Sinh đề xuất thất bại' }

& $py -X utf8 -m ecommerce_callcenter_agent.improvement.cli --db $db proposal list --status pending
```

Tệp `full.jsonl` là trace. `run.json` ghi cấu hình và trạng thái lượt chạy. `reference-report.json` cung cấp kết quả để nạp tín hiệu. Nếu lệnh sinh mẫu trả `count: 0` và `usage.calls: 0`, kiểm tra đã nạp đúng `run_id` và ca có đồng thời hai tín hiệu `order_placed=confirmed` và `task_success=pass` hay chưa.

### B. Chạy Semantic Judge và đưa lỗi vào trang cải tiến

Hai lệnh dưới dùng lại trace ở mục A. Lệnh đầu xem kế hoạch chấm. Lệnh sau chấm và đưa finding đã được quy tắc xác minh vào DB dev.

```powershell
& $py -X utf8 scripts/judge/run_judge_eval.py --trace "$out/full.jsonl" --scenarios $dev --dry-run
& $py -X utf8 scripts/judge/run_judge_eval.py --trace "$out/full.jsonl" --scenarios $dev --out-dir "$out/judge" --publish-feedback --verified-only --c5-synthetic --improvement-db $db
```

Để xem những tín hiệu mà bộ luật có thể rút trực tiếp từ trace, dùng chế độ xem thử của `c5_runtime_feedback.py`.

```powershell
& $py -X utf8 scripts/improvement/c5_runtime_feedback.py --trace "$out/full.jsonl" --scenarios $dev --dry-run --json
```

### C. Chấm lại hoặc chạy lại A/B

Khi cần tạo bản ứng viên hoàn toàn trong DB dev, lấy mã đề xuất đã sinh ở mục A, duyệt mẫu và tạo bản thử. Nếu đã có kỹ năng được duyệt, lấy mã bằng `skill list --status approved` và truyền thêm `--approved-skills <skill-id>` lúc tạo bản.

```powershell
$proposalId = Read-Host 'Mã hội thoại mẫu đang chờ duyệt'
$version = "dev-$(Get-Date -Format 'yyyyMMdd-HHmmss')"
& $py -X utf8 -m ecommerce_callcenter_agent.improvement.cli --db $db proposal approve $proposalId --reviewer qa-dev --reason 'Đã kiểm tra nội dung mẫu'
if ($LASTEXITCODE -ne 0) { throw 'Duyệt hội thoại mẫu thất bại' }
& $py -X utf8 -m ecommerce_callcenter_agent.improvement.cli --db $db release create $version --approved-proposals $proposalId --approved-by qa-dev
```

Mỗi vòng chạy từ web có thư mục `runs/c5/web-evaluation/<experiment-id>/<lượt-chạy>/`. Bên trong có `suite.json`, bộ `scenarios/`, các ca tri thức trong `knowledge/`, chỉ mục `policy-index.json`, trace từng nhánh và `report.json`. Chọn đường dẫn của vòng cần tái lập và điền hai release đúng với `control/run.json` và `candidate/run.json`. Dùng `baseline` nếu nhánh đó chạy bản gốc.

```powershell
$ab = Read-Host 'Thư mục vòng A/B đã chạy'
$control = Read-Host 'Release của bản A hoặc baseline'
$candidate = Read-Host 'Release của bản B hoặc baseline'
$round = "replay-$(Get-Date -Format 'yyyyMMdd-HHmmss')"
$replay = "runs/c5/$round"
$model = 'fast' # Đặt cùng alias với model_alias trong run.json của vòng gốc

$oldIndex = $env:SUDO_RAG_INDEX
try {
    $env:SUDO_RAG_INDEX = (Resolve-Path "$ab/policy-index.json").Path
    & $py -X utf8 scripts/improvement/run_c5_eval.py --scenarios "$ab/scenarios" --release $control --run-id "$round-a" --out "$replay/control" --db $db --model $model
    if ($LASTEXITCODE -ne 0) { throw 'Nhánh A thất bại' }
    & $py -X utf8 scripts/improvement/run_c5_eval.py --scenarios "$ab/scenarios" --release $candidate --run-id "$round-b" --out "$replay/candidate" --db $db --model $model
    if ($LASTEXITCODE -ne 0) { throw 'Nhánh B thất bại' }
} finally {
    $env:SUDO_RAG_INDEX = $oldIndex
}

& $py -X utf8 scripts/improvement/c5_ab_report.py --scenarios "$ab/scenarios" --control "$replay/control" --candidate "$replay/candidate" --out "$replay/report.json"
```

`$db` phải chứa đúng hai release. Nếu vòng gốc dùng config khác mặc định, truyền cùng `--model-config`, `--mcp-config` và `--turn-timeout` vào cả hai lượt. `c5_ab_report.py` tạo báo cáo chỉ số chung. Backend web còn chấm riêng từng ca chống tái phạm và dùng kết quả đó khi quyết định cổng chất lượng. Muốn kiểm tra riêng ca chính sách của vòng gốc trên trace vừa chạy lại, dùng:

```powershell
& $py -X utf8 scripts/improvement/c5_knowledge_loop.py check-answers --regression-dir "$ab/knowledge" --trace "$replay/control/full.jsonl" --json
& $py -X utf8 scripts/improvement/c5_knowledge_loop.py check-answers --regression-dir "$ab/knowledge" --trace "$replay/candidate/full.jsonl" --json
```

Lệnh CLI `release activate` dành cho DB dev và có thể đổi bản áp dụng trực tiếp. Dùng màn hình **Bản phát hành** để kích hoạt theo cổng A/B trên môi trường vận hành.

## Điểm vào trong source code

| Phần | File |
| --- | --- |
| Giao diện | [ui/assets/app.js](../../ui/assets/app.js) |
| API và tác vụ nền | [api/improvement.py](../../src/ecommerce_callcenter_agent/api/improvement.py) |
| Phân luồng phản hồi | [improvement/feedback.py](../../src/ecommerce_callcenter_agent/improvement/feedback.py) |
| Gom bài học và đề xuất kỹ năng | [improvement/lessons.py](../../src/ecommerce_callcenter_agent/improvement/lessons.py) |
| Sinh hội thoại mẫu | [improvement/candidates.py](../../src/ecommerce_callcenter_agent/improvement/candidates.py) |
| Chốt bộ test và chấm ca bổ sung | [improvement/evaluation_suite.py](../../src/ecommerce_callcenter_agent/improvement/evaluation_suite.py) |
| Kiểm tra nguồn và cập nhật chỉ mục | [api/policy.py](../../src/ecommerce_callcenter_agent/api/policy.py) |
| Chọn bản phát hành theo phiên | [agent/runtime.py](../../src/ecommerce_callcenter_agent/agent/runtime.py) |

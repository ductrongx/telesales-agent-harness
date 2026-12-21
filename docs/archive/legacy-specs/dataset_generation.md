# Hướng dẫn sinh dataset

Chạy các lệnh dưới đây trong PowerShell, từ thư mục gốc repository. Đây là pipeline sinh hội thoại để phát triển, không phải chạy agent hay đo chất lượng agent.

## 1. Chuẩn bị

```powershell
uv sync
```

Nếu chưa có `.env`, sao chép `.env.example` rồi điền cấu hình:

- `CUSTOMER_LLM_PROVIDER`, `CUSTOMER_LLM_MODEL`: model đóng vai khách.
- `SALES_LLM_PROVIDER`, `SALES_LLM_MODEL`: model đóng vai nhân viên tư vấn.
- `JUDGE_LLM_PROVIDER`, `JUDGE_LLM_MODEL`: model review hội thoại; exporter ground truth riêng cũng dùng cấu hình này để chuyển spoken text, trích entity và kiểm tra giữ nguyên nội dung. `.env.example` chọn OpenAI `gpt-6.1-sol` cho judge, `gpt-6-luna` cho customer/sales. Nếu không khai báo judge riêng, loader vẫn dùng cấu hình sales. Judge JSON không gọi tool; runtime tool-calling Sol dùng Responses API riêng trong `configs/model.yaml`.
- `OPENAI_API_KEY` / `DEEPSEEK_API_KEY`: key cho provider được chọn. Pipeline hiện hỗ trợ `openai` và `deepseek`.
- Agent cố định nữ miền Nam (`agent_gender: f`, `agent_region: nam`) cả metadata và hướng dẫn lời thoại, không cấu hình bằng `.env`. Customer dùng `voice_region` của phiên nếu có, nếu không dùng vùng trong CRM (`bac`, `trung`, `nam`). TTS hỗ trợ mapping voice pack theo vùng; preset mặc định chưa được xác nhận accent Bắc/Trung/Nam.
- Đã cập nhật metadata agent trong 5 conversation và 6 call ground truth của pilot, giữ nguyên customer/lời thoại/entity; hai test policy và cả hai validator output đã qua. Không gọi lại LLM hoặc sinh audio khi đổi metadata.

Không commit `.env` hoặc API key. Chọn model thực tế có quyền truy cập; giá trị trong `.env.example` không bảo đảm model khả dụng với tài khoản của bạn.

**Pipeline generation hiện đọc `.env` qua `dataset/generation/llm.py`, chưa dùng LiteLLM hay `configs/model.yaml` của stack agent mục tiêu.** Sinh/chấm thật sẽ gọi API và có thể phát sinh chi phí.

## 2. Chuẩn bị seed

Seed nằm trong `dataset/generation/input_data/`. Generation đọc JSONL, không đọc Excel trực tiếp. Nếu đã có JSONL phù hợp thì bỏ qua bước chuyển đổi; chỉ chạy lại khi Excel thay đổi:

```powershell
uv run python dataset/generation/convert_excel_to_jsonl.py
```

Converter đọc `dataset_seed.xlsx` và xuất các sheet thành JSONL trong thư mục input. Các nguồn gồm CRM, sản phẩm, tồn kho, khuyến mãi, chính sách, persona, đơn hàng và hành trình/phiên của khách. Giữ nguyên dữ liệu gốc trong `dataset/btc/`.

Generation creates raw conversation for hotline, Facebook and Zalo at `<dataset>/conversation/conversations.jsonl`. Each line is a scenario keyed by `(customer_id, journey_id)`; the same customer may have multiple lines, and a journey ID under another customer is distinct. Root identity fields and sessions follow the BTC schema; sessions carry channel/date/persona/scenario/voice metadata, stop reason and turns. Missing data remains null. Do not embed full seed/CRM plans or evaluation labels.

Pilot raw data lives in `dataset/generated/conversation/conversations.jsonl` (5 scenario lines, 12 sessions/144 turns); no LLM regeneration occurred. Other artifacts remain at `dataset/generated/` root. CLI `--dataset` and `--output-dir` continue to name the dataset root. ASR and audio paths are unchanged.

Raw conversation is not entity-labeled, has no ground truth/transcript/audio_path, and does not generate audio. ASR export/TTS are separate steps; see section 7.

43 test storage/generation/export/entity contract qua; validator đọc đúng 5 khách, 5 scenario, 12 phiên. Ground truth hiện có vẫn hợp lệ, chỉ cập nhật `scenario_ref` để chứa cả customer/journey.

```text
JSONL seed → raw customer/sales conversation (mọi channel) → judge quality review → lưu output
```

Generator conversation không trích entity, không ghi ground truth, transcript ASR hay `audio_path`, và không tạo audio. Export ASR/TTS là bước riêng bằng `scripts/dataset/generate_ground_truth.py` (mục 7); không ghép labeling vào lúc sinh conversation.

Các khách có thể chạy song song; các phiên của cùng khách chạy tuần tự và dùng lịch sử đã sinh.

Đã kiểm chứng thay đổi roleplay bằng các test generation/privacy/storage/export:
48 test qua ở lượt đầu; một assertion nhầm link tên tài liệu với nội dung tài
liệu bị hạn chế đã được sửa và test đó chạy lại qua. Smoke API thật với seed
khách Bắc/Nam dùng đúng profile; yêu cầu chuyển người thật của S033 trả
`handoff: true`, `done: true`. Không sinh lại corpus hiện có. Hướng dẫn vùng
miền và judge không phải bảo đảm tuyệt đối về dialect của mọi câu LLM sinh.

### Ranh giới thông tin giữa hai vai

- **Customer:** chỉ nhận danh tính/thông tin đơn hàng khách được biết, persona,
  kế hoạch riêng và lời đã nói ở các phiên. Không nhận catalog, tồn kho, chính
  sách chưa được nói, ghi chú nội bộ hoặc hướng dẫn của nhân viên.
- **Agent:** nhận CRM phục vụ nhận diện, đơn nguồn, dữ liệu sản phẩm/chính sách,
  lời thoại đã nói và hướng dẫn vận hành riêng (`staff_instructions`).
  Playbook được dùng để hành động, không đọc ra cho khách; giá nhập/biên lợi
  nhuận và nội quy hành chính vẫn bị loại. Agent không nhận kế hoạch, ngân sách,
  rào cản hay sở thích thanh toán riêng của khách trước khi khách nói ra.
- Mỗi request chỉ có profile của vai đang nói. Agent dùng cách nói miền Nam
  dù khách miền Bắc/Trung; khách dùng vùng từ seed cùng phong cách của phiên.
  Không ép chèn từ địa phương mỗi câu hoặc viết sai chính tả để giả accent.
- Judge nhận cả hai profile để kiểm tra vùng lời thoại, tiến triển và lặp ý;
  không ép hội thoại phải mua hàng hoặc đạt kết quả lý tưởng của kế hoạch.

### Kết thúc khi chuyển người thật

Trong mô phỏng, agent được tiếp nhận chuyển người thật khi khách yêu cầu hoặc
cần hỗ trợ ngoài khả năng. Câu như “Dạ, em chuyển chị sang nhân viên phụ trách
hỗ trợ tiếp nha” trả `handoff: true`, `done: true`; generator dừng ngay sau câu
agent, ghi `stop_reason: handoff`. Không cần sinh lời người nhận máy, giả log
tool, hay khẳng định người thật đã trả lời.

Nếu agent mới hỏi khách có muốn chuyển không, trả `handoff: false` và tiếp tục
chờ khách. `done: true` thông thường của agent chỉ đề xuất kết thúc, không cắt
mất câu hỏi tiếp theo của khách. Các lý do dừng khác là `customer_done` và
`max_pairs`. Chuyển máy không đồng nghĩa đã tạo đơn, nhận tiền hoặc giải quyết
xong yêu cầu nghiệp vụ; không bịa tài khoản thanh toán.

Thay đổi này chỉ áp dụng khi sinh mới. Hội thoại/ground truth/WAV đã có không
tự đổi; dùng output mới hoặc `--overwrite` có chủ đích rồi export và gen audio lại.


## 3. Lệnh chạy

### Kiểm tra lựa chọn seed, không gọi API hoặc ghi dữ liệu

```powershell
uv run python scripts/dataset/generate_dataset.py --dry-run --sample 3
uv run python scripts/dataset/generate_dataset.py --dry-run --sample-sessions 20 --shuffle-seed 42
```

### Sinh thử một nhóm nhỏ

```powershell
uv run python scripts/dataset/generate_dataset.py --sample 3 --workers 2 --output-dir dataset/generated_v2 --tag v2
```

### Pilot ngẫu nhiên 10 kịch bản đã chạy

Pilot `dataset/generated/pilot_random10_20261112` đã sinh bằng API thật:
10 khách/10 journey, giữ đủ 30 phiên và 208 lượt. Hội thoại ở
`conversation/conversations.jsonl` bên trong thư mục pilot. `selection.json`
ghi seed 20261112 và pool 24 khách có một journey độc lập; `provenance.json`
ghi model, prompt hashes và lệnh chạy. Seed tái lập lựa chọn, không tái lập
nguyên văn phản hồi LLM.

`dataset/generated/pilot_random10_20261112/evaluation_report.md` (không nằm trong git)
đối chiếu yêu cầu hai vai/vùng miền/chuyển máy và nguồn BTC. Judge cho trung bình
4,5/5 nhưng vẫn có chuyển máy lặp qua nhiều phiên; chưa duyệt toàn bộ pilot
làm dữ liệu chuẩn, chưa chạy full. Không nhầm schema nội bộ đã validate với
schema nộp BTC, và không coi metadata vùng miền là bằng chứng accent audio.


### Sinh theo ngân sách số phiên, giữ trọn hành trình khách

```powershell
uv run python scripts/dataset/generate_dataset.py --sample-sessions 20 --shuffle-seed 42 --workers 4 --output-dir dataset/generated_v5 --tag v5-random20
```

`--sample-sessions` là số phiên tối đa, không bảo đảm luôn đủ đúng số yêu cầu: khách không vừa ngân sách còn lại sẽ bị bỏ qua, không cắt mất lịch sử của khách.

### Chọn khách cụ thể

```powershell
uv run python scripts/dataset/generate_dataset.py --customer C001 --workers 1 --output-dir dataset/generated_c001 --tag c001-v1
```

Có thể lặp `--customer` để chọn nhiều khách. Dùng ID tồn tại trong seed.

### Sinh toàn bộ seed

Chỉ thực hiện full run sau khi người dùng duyệt pilot 5 khách; không chạy full trước khi được duyệt.

Validator output kiểm tra cấu trúc conversation và review; không gọi API, không ghi dữ liệu. Có thể kiểm tra riêng schema ground truth BTC độc lập bằng `uv run python scripts/dataset/validate_dataset.py --ground-truth dataset/btc/asr/ground_truth.json`.

### Chấm lại dữ liệu đã có, không sinh lại hội thoại

```powershell
uv run python scripts/dataset/generate_dataset.py --customer C001 --review-existing --output-dir dataset/generated_c001 --tag judge-v2
```

Lệnh vẫn gọi judge API, thêm nhận xét vào log và cập nhật judge summary; không sửa conversation đã lưu.
### Xem toàn bộ tùy chọn

```powershell
uv run python scripts/dataset/generate_dataset.py --help
```

### Chạy cả ba bước bằng PowerShell

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\dataset\generate_all.ps1
```

Script chạy tuần tự full dataset → ground truth hotline → audio, mặc định
`dataset/generated`, 8 workers và **100 cuộc audio** (`-AudioCount 100`).
Giới hạn được áp dụng trước resume/retry: chọn N cuộc hotline đầu tiên theo thứ
tự conversation đã lưu, rồi chỉ chuyển ground truth và TTS cho tập đó; chạy lại
không chọn thêm N cuộc mới. Thiếu N cuộc hotline thì báo lỗi, không âm thầm gen ít hơn.
Script dừng ngay khi một bước lỗi. Cần cấu hình API key trong `.env` và có `uv`
trên PATH. Dataset tiếp tục/bỏ qua hội thoại đã có; ground truth tiếp tục phần
thiếu/lỗi hoặc conversation đã đổi; audio sinh lại với `--overwrite`.
Dùng `-OverwriteGroundTruth` để chuyển lại tập đã chọn nhưng giữ review cũ;
`-ResetGroundTruth` xóa đúng ba file `asr/ground_truth.json`,
`asr/judge_reviews.jsonl`, `asr/judge_summary.json` trước khi sinh mới.
Nếu GT cũ chứa cuộc ngoài tập giới hạn, phải reset trước (không tự cắt dữ liệu).
Không xóa conversation, audio hoặc dữ liệu BTC.

```powershell
# Xóa ground truth/review cũ, gen lại đúng tập 100 cuộc rồi tạo WAV
.\scripts\dataset\generate_all.ps1 -AudioCount 100 -ResetGroundTruth

# Tiếp tục cùng tập 100 cuộc sau khi gián đoạn
.\scripts\dataset\generate_all.ps1 -AudioCount 100

# Chỉ xuất ground truth, không chạy conversation/TTS
uv run python scripts/dataset/generate_ground_truth.py --dataset dataset/generated --max-dialogues 100
```

CLI exporter không truyền `--max-dialogues` vẫn chọn toàn bộ hotline.
Đổi thư mục/số workers bằng `-Dataset dataset/generated_full -Workers 4`.
100 file chưa bảo đảm đủ M2: vẫn phải đo tổng thời lượng ≥ 3 giờ và ≥ 20% có nhiễu.

Lượt reset và sinh thực tế: 100/100 ground truth qua review, đúng 100 WAV khớp
ID ground truth tại `dataset/generated/audio_zerotts/cloned/`, tổng **81,70 phút**
(1,362 giờ). Đủ số file M2 nhưng **chưa đủ 3 giờ**; không tự kéo dài hay gen thêm
ngoài ngân sách 100 cuộc. 17 test exporter/resume qua; dry-run PowerShell chọn 100.

Kiểm tra mà không gọi API/sinh audio:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\dataset\generate_all.ps1 -DryRun
```

Dry-run không tạo đầu vào cho bước kế tiếp: bước ground truth cần conversation
đã có, bước audio cần ground truth đã có trong dataset được chọn.

## 4. Tùy chọn cần nhớ

| Tùy chọn | Ý nghĩa |
| --- | --- |
| `--sample N` | Chọn N khách đầu; mặc định 1 khách. |
| `--sample-sessions N` | Chọn tối đa N phiên, giữ trọn các phiên của từng khách được chọn. |
| `--customer ID` | Chọn khách cụ thể; có thể lặp lại. |
| `--full` | Chọn toàn bộ khách. Bốn cách chọn trên không dùng cùng nhau. |
| `--shuffle-seed 42` | Trộn khách có thể tái lập trước khi chọn mẫu. |
| `--offset N` | Bỏ qua N khách trước khi chọn. |
| `--workers N` | Số khách sinh đồng thời, mặc định 8; dùng 1 để chạy tuần tự. |
| `--max-pairs N` | Giới hạn số cặp khách–sales trong một phiên, mặc định 8. |
| `--output-dir PATH` | Dataset root; raw conversations are placed under `conversation/`, while summaries/reviews/references remain at the root. Default `dataset/generated/`. |
| `--tag LABEL` | Nhãn lần chạy trong review log, không tự tạo thư mục riêng. |
| `--min-score N` | Ngưỡng phân loại judge 1–5, mặc định 4; không tự sinh lại phiên điểm thấp. |
| `--dry-run` | Chỉ đọc seed và in lựa chọn, không gọi API/ghi output. |
| `--review-existing` | Chấm lại output đã có. |
| `--overwrite` | Sinh lại các phiên của khách được chọn, thay kết quả tương ứng; không dùng cùng `--review-existing`. |
| `--retry-failed` | Chỉ sinh lại phiên đã lưu có review mới nhất dưới `--min-score`; mặc định xét mọi khách. Không dùng cùng `--overwrite`/`--review-existing`. |
| `--session-id ID` | Lọc `--retry-failed` theo một hoặc nhiều ID; có thể lặp. Không dùng độc lập. |

## 5. Output và cách đọc

```text
<dataset-root>/
├── conversation/
│   └── conversations.jsonl
├── dataset_summary.json
├── judge_reviews.jsonl
├── judge_summary.json
├── testset.json
├── private_test.json
├── asr/
└── audio/
```

- **`dataset_summary.json`:** statistics from `conversation/conversations.jsonl`, including resume without new work and `--review-existing`. Customer counts use unique customer IDs; journeys use `(customer_id, journey_id)`. It reports sessions/turns, channel/persona/scenario distributions and single-/multi-session journey counts; saved counts do not prove planned coverage.
- **Review log:** quality-review history, feedback, issues and tag.
- **Judge summary:** latest score per session, average, below-threshold and unreviewed sessions. Judge artifacts are separate from the dataset summary.

Điểm thấp vẫn được lưu để phân tích. Đọc dẫn chứng trong review trước khi sửa prompt; điểm judge không phải kết quả evaluation của agent.

### File tham chiếu để làm test set sau này

`testset.json` and `private_test.json` stay at the dataset root and contain selected scenario references with a reviewed BTC level and its rationale, not dialogue, calls, expected outcomes, success_if or ground truth:

```json
{
  "conversation_source": "conversation/conversations.jsonl",
  "scenarios": [{"customer_id": "C051", "journey_id": "J051", "level": "M1", "level_reason": "Tiếp nối nhu cầu; yêu cầu KM hết hạn là ca khó M1 theo C.4."}]
}
```

The reference lists do not assert that a journey has been generated or is ready for testing.
Each reference requires `level: "M1" | "M2"`; `level_reason` records the content-based
decision. The label pipeline preserves this level and rejects missing/invalid levels.
Do not infer difficulty from call count, channel count, tags or a target ratio.
BTC C.4 explicitly includes changed minds, contradictory prior information, expired
promotion requests and unanswerable questions in M1 hard cases. M2 requires an
actual advanced behavior, such as TTL/identity-poisoning defenses, complex promotion
conditions, changing inventory, historical policy versions, order tracking or deletion.
The ≥20 + ≥5 hard / ≥40 thresholds describe completion levels, not label quotas.
The dataset CLI roots remain the directories passed to `--output-dir`; the ground-truth exporter
reads `<dataset>/conversation/conversations.jsonl` and still writes to `<dataset>/asr/`.

Generator vẫn sinh tuần tự theo ngày của cùng khách, dùng lịch sử giữa các
journey; khi làm test độc lập phải xác định history cần thiết, không tự nạp
expected facts vào memory. Luồng import Excel `test_set/public` là luồng riêng.

### Pilot raw conversations đã sinh

Đã gọi API thật với 5 khách, giữ trọn 12 phiên thuộc 5 scenario:

```powershell
uv run python scripts/dataset/generate_dataset.py --customer C001 --customer C013 --customer C016 --customer C033 --customer C041 --workers 5 --tag raw-conversation-pilot
```

Output hiện có 144 turns: 6 phiên hotline, 3 Facebook, 3 Zalo. Validator raw
conversation trả `valid: true`, 5 customers, 12 sessions. Không tạo ground truth,
entity labels hay audio. Đã xóa conversation/ASR/audio/review cũ; giữ nguyên
`generated/test_set/` của luồng import Excel độc lập.

Judge đánh giá 11/12 phiên đạt ngưỡng 4, trung bình 4,42/5. `S016-3` đạt 3/5 do
lặp trạng thái chờ lấy hàng và hỏi lại lựa chọn đã có trong lịch sử; giữ nguyên
mẫu để người dùng duyệt, không tự gen lại hoặc chạy full.

Kiểm tra hồi quy: `uv run python -m unittest tests.test_generate_dataset tests.test_entity_contract`
qua 31 test; validator ground truth BTC độc lập vẫn đọc đủ 4 dialogues.


## 6. Chạy tiếp và cải thiện dữ liệu

- Chạy lại cùng lệnh sẽ bỏ qua phiên đã lưu và sinh phần còn thiếu, dùng transcript cũ làm lịch sử.
- `Ctrl+C` dừng lượt gọi mới và chờ các request đang chạy; phần đã hoàn tất được lưu. Chạy lại cùng lệnh để tiếp tục.
- Khi `STOPPING`, `stopped` đếm khách bị hủy/dừng, không cộng vào `failed`. Request HTTP đang chạy vẫn cần trả về hoặc timeout trước khi worker thoát; SDK có thể retry bên trong request nên thời gian chờ không phải timeout đơn lẻ.
- `--tag` chỉ gắn nhãn review, không buộc sinh lại dữ liệu đã tồn tại.
- Sinh pilot nhỏ → đọc judge issues → chỉnh prompt chung → sinh vào output mới; chỉ chạy full sau khi người dùng duyệt pilot.
- Nếu đổi rubric/prompt judge, chấm hai bản bằng cùng rubric trước khi so sánh điểm.

### Sinh lại riêng các phiên failed

Sau khi chỉnh prompt/model, kiểm tra lựa chọn rồi mới gọi LLM:

```powershell
uv run python scripts/dataset/generate_dataset.py --retry-failed --output-dir dataset/generated --dry-run
uv run python scripts/dataset/generate_dataset.py --retry-failed --output-dir dataset/generated --workers 4 --tag retry-v2
```

Giới hạn theo khách hoặc phiên cụ thể:

```powershell
uv run python scripts/dataset/generate_dataset.py --retry-failed --customer C032 --output-dir dataset/generated
uv run python scripts/dataset/generate_dataset.py --retry-failed --session-id S069-1 --session-id S068-1 --output-dir dataset/generated
```

- Chọn theo review **cuối cùng trong log**, đối chiếu `score < --min-score` hiện tại,
  không dựa vào summary có thể cũ. Review cũ vẫn giữ, review mới được append với
  `mode: retry_failed`; chỉ review mới nhất được tính trong summary.
- Chỉ thay phiên đã lưu và đang failed. Phiên đạt, chưa được review, chưa sinh,
  khách khác và metadata identity/order đã lưu không bị thay. Lỗi API khi tạo
  phiên thay thế giữ nguyên phiên cũ; các phiên retry hoàn tất trước đó vẫn được lưu.
- Trong cùng khách, xử lý theo thời gian: lịch sử trước phiên đang retry gồm các
  phiên cũ được giữ và kết quả retry trước đó, không gồm phiên tương lai.
- Không tự sinh lại phiên sau đã đạt. CLI cảnh báo các phiên sau giữ nguyên có thể
  tham chiếu lời thoại cũ; cần đọc lại tính liên tục trước khi dùng dataset mới.
- Không có phiên phù hợp thì không gọi API và không ghi lại output. Mỗi lần gọi
  chỉ thử một lần cho mỗi phiên được chọn; điểm thấp vẫn lưu để đọc review và
  chỉnh tiếp, không tự lặp cho đến khi đạt.
- Phiên chưa sinh do lỗi API dùng lệnh resume bình thường, không phải `--retry-failed`.
  Lệnh retry không tạo lại ground truth hoặc audio; chúng có thể cũ sau khi sửa transcript.

PowerShell có chế độ chỉ retry conversation, không chạy lại hai bước ASR/TTS:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\dataset\generate_all.ps1 -RetryFailed -DryRun
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\dataset\generate_all.ps1 -RetryFailed -Workers 4
```

Trong PowerShell có thể lọc bằng `-SessionId S069-1,S068-1`. Chỉ chạy lại export
ground truth và TTS sau khi đã duyệt conversation. Exporter ground truth tự phát
hiện conversation thay đổi bằng source hash và merge các call cập nhật vào file cũ.

### Context và rubric sau phân tích full run

Sales nhận catalog sản phẩm công khai đầy đủ, giống nguồn catalog của judge,
để tên model đã viết bằng chữ trên hotline không làm mất thông số của sản phẩm
thay thế. Đổi lại context mỗi lượt sales lớn hơn; chính sách nội bộ và kế hoạch
riêng của customer vẫn không được trộn qua vai. Bảo hành SKU ưu tiên catalog khi
policy quy định như vậy.

Hotline có tham chiếu đọc từng chữ số của mã đơn/vận đơn, giữ số lặp và số 0 đầu;
không ép đọc mã khi không cần. Customer/judge dùng pha phiên cụ thể thay vì ép
persona “lần ba” vào phiên đầu. Handoff chỉ xác lập việc chuyển người, không tạo
kết quả backend giữa các phiên. Judge không đòi agent bịa kết quả để tránh bị
trừ điểm vì chuyển tiếp; vẫn chấm lỗi thông tin, định danh, vòng lặp trong phiên,
bỏ qua dữ liệu sẵn có hoặc không ghi nhận yêu cầu tồn đọng.

Kiểm chứng cập nhật: 58 test offline của generation, retry, role context, storage
và entity contract qua. CLI retry dry-run trên dataset hiện có chọn đúng 22 phiên
failed thuộc 14 khách; PowerShell retry dry-run với `S069-1` chỉ chọn phiên đó và
không chạy export/TTS. Không gọi LLM hoặc thay conversation hiện có trong bước
kiểm chứng; chất lượng lời thoại theo prompt mới chưa được chấm bằng một lượt gen thật.

### Chẩn đoán lỗi dịch vụ LLM

Lỗi API được ghi kèm `role`, `provider`, `model`, endpoint đã bỏ credentials/query,
schema đang yêu cầu, HTTP status và request ID nếu SDK cung cấp. Request ID trong
body lỗi vẫn có thể xuất hiện trong thông báo dù header không có ID. Không suy
model lỗi từ dòng tiến độ của worker khác. API key được che trong thông báo.

HTTP 503 nghĩa là dịch vụ từ chối request vì không sẵn sàng/quá tải theo thông báo
provider, không phải lỗi entity hay JSON dataset. SDK đã retry theo
`LLM_MAX_RETRIES` (mặc định 3); không có thêm vòng JSON repair cho lỗi HTTP.
Giảm `--workers` chỉ giảm số khách gọi đồng thời, không bảo đảm dịch vụ hết 503.
Dừng một lần bằng `Ctrl+C`, chờ lưu rồi resume không có `--overwrite` khi provider
ổn định, hoặc chủ động đổi provider/model của vai trò bị lỗi.

Client phân biệt phản hồi rỗng, JSON chưa hoàn chỉnh, output bị cắt và JSON sai
schema. Trường hợp lỗi định dạng được xử lý từ ngữ cảnh gốc; không bịa dữ liệu
hoặc bỏ schema để ép lưu.



## 7. Xuất ground truth hotline theo BTC

```powershell
uv run python scripts/dataset/generate_ground_truth.py --dataset dataset/generated --dry-run
uv run python scripts/dataset/generate_ground_truth.py --dataset dataset/generated
uv run python scripts/dataset/validate_dataset.py --ground-truth dataset/generated/asr/ground_truth.json
```

Implementation: `dataset/generation/load_ground_truth.py`. `--dataset` là dataset root;
input `<dataset>/conversation/conversations.jsonl`, chỉ chọn hotline. Output mặc
định `<dataset>/asr/ground_truth.json`; `--output-dir PATH` đổi thư mục ASR.
Mặc định resume, bỏ qua call đã đạt review và có source hash khớp conversation.
`--dialogue-id ID` lọc các call được xử lý và giữ nguyên call ngoài lựa chọn.
`--overwrite` gen lại các call được chọn, không xóa các call khác trong file.
`--dry-run` chỉ in lựa chọn, không gọi API hoặc ghi output.

Ví dụ xuất một call vào thư mục thử riêng:

```powershell
uv run python scripts/dataset/generate_ground_truth.py --dataset dataset/generated --dialogue-id S001-1 --output-dir outputs/ground_truth_smoke
```

Exporter gọi LLM để giữ nguyên thứ tự/speaker và chuyển lời thoại sang dạng đọc:
số tiền/ngày/đơn vị bằng chữ, số điện thoại giữ đủ số 0 đầu, mã đơn/SKU và chữ
viết tắt được đọc rõ mà không đổi định danh. Không tóm tắt, sửa cách nói, thêm
thông tin CRM/catalog, bỏ câu hỏi, đổi phủ định hay làm tròn con số. Entity chỉ
được gán từ bằng chứng trong lượt nói; context/mapping tên sản phẩm chỉ giúp
hiểu tham chiếu, không được cung cấp giá/tồn kho/thuộc tính chưa nói.

Tên ngoại ngữ **bắt buộc phiên âm**, không giữ nguyên rồi trông chờ TTS tự đọc:
`AirPure` → “e pia”, `AirPure X` → “e pia ích”, `AirPure Y` → “e pia y” (giữ chữ y thường, không viết “i” hay “i dài”),
`RunLite` → “run lai”, `Pro` → “prô”, `COD` → “cê ô đê”.
Không thêm/bỏ hậu tố model hoặc đổi sản phẩm. Entity vẫn giữ dạng canonical,
chẳng hạn `sku: SKU-AP-X`; chỉ `text`/`full_text` dùng phiên âm.
Exporter chặn chữ số, acronym/model phụ âm viết hoa chưa đọc và spelling ngoại
ngữ đã biết từ `configs/asr_product_patterns.json` (cả chữ thường). Nguyên âm
đã đọc được như **“E” trong “E pia prô…”** không bị coi là acronym chỉ vì viết hoa.
Không tự lowercase hoặc thay nội dung để vượt kiểm tra. Từ ngoại ngữ ngoài
vocabulary vẫn cần LLM phiên âm/review; không có bộ dò mọi tiếng Anh tự động.
Dấu câu tiếng Việt giữ để ngắt nghỉ.

Đã export lại API thật 6 call/76 turns của pilot theo quy tắc phiên âm bắt buộc.
Ví dụ câu đầu hiện là “A lô, em tư vấn giúp chị máy lọc không khí e pia nhé…”,
và model X được đọc “e pia ích”. Validator chấp nhận đủ 6 call; bộ kiểm tra
không còn spelling ngoại ngữ đã biết. Cả 5 conversation gốc vẫn byte-identical;
agent vẫn nữ miền Nam, customer theo dataset. Chưa sinh lại WAV.

Whitelist hiện có **21 key đã xuất hiện trong ground truth BTC**:
`blocker`, `budget_vnd`, `bulky_fee_vnd`, `color`, `competitor_price_vnd`,
`delivery_days`, `exchange_fee_vnd`, `has_children`, `in_stock`,
`min_free_ship_vnd`, `order_id`, `payment`, `phone`, `price_vnd`, `promo_expiry`,
`return_days`, `room_area_m2`, `size_new`, `size_old`, `sku`, `warranty_months`.
Ví dụ ngưỡng miễn ship phải là `min_free_ship_vnd`, không phải
`shipping_threshold_vnd`. Không có key phù hợp thì bỏ nhãn đó, không tự tạo
`promo_gift`, `quantity`, `shipping_fee_vnd` hay alias mới. Contract này không
khẳng định đã biết tên field trong 8 call BTC giữ kín.

Python kiểm tra cấu trúc, key/type, SKU, thứ tự lượt và tự tạo `entities`,
`entities_multi`, `full_text`, `n_turns`. `id` giữ session ID; `scenario_ref` nối
journey/session; customer giữ metadata giọng từ conversation, agent cố định nữ miền Nam; `noisy: false` vì chưa thêm
nhiễu. Model được gọi độc lập lần hai để review spoken text và entity theo từng
lượt gốc, trả `faithful`, điểm 1–5, `summary`, `issues` bằng tiếng Việt. Một call
chỉ được lưu khi faithful, không có lỗi phải sửa và `score >= --min-score`
(mặc định 4). Review không chấm lại chất lượng/factual correctness của conversation
gốc và không tự sửa lỗi tư vấn trong nguồn.

### Rubric riêng cho ASR spoken text

`dataset/generation/ground_truth_rubric.py` định nghĩa riêng prompt conversion và
review, dùng chung một hợp đồng phiên âm/entity (`asr-spoken-v1`). Dùng cấu hình
model `JUDGE` không có nghĩa dùng rubric conversation: không chấm tư vấn, persona,
handoff, tiến triển hay tính đúng của câu trả lời gốc. Chỉ chấm giữ nội dung,
thứ tự lượt, khả năng đọc TTS và entity có căn cứ.

| Bản viết | Spoken text hợp lệ / nhãn canonical |
| --- | --- |
| `22` | `hai mươi hai`; không đổi thành hai mươi ba |
| `đổi size 42` | `đổi sai bốn mươi hai`; entity size vẫn là `42` |
| `size M sang L` | `sai em sang eo` hoặc cách đọc chữ tương đương; entity `M`/`L` |
| `hạn đổi bảy ngày` | `return_days: 7`, vì field bao gồm hạn đổi/đổi size/màu/trả |
| Nhắc lại `yêu cầu đổi cũ` | Có thể gán SKU khi một sản phẩm đã được xác lập duy nhất trong cùng call |
| Mã đơn đã đọc mơ hồ | Giữ lời gốc; bỏ `order_id` nếu không khôi phục được đầy đủ ký tự/dấu phân cách |

“Sai” trong ngữ cảnh size là phiên âm, không phải đổi nghĩa sang tính từ “sai”.
Không bắt đổi thành “sai-dờ” hoặc thêm giải thích vào transcript. Ngược lại,
ngữ cảnh không được dùng để bịa mã đơn, giá, tồn kho, thuộc tính hay lời xác nhận.
`return_days` không phải thời gian lấy hàng, giao hàng hoặc xử lý hoàn tiền.

Review phải viện dẫn khác biệt thật sau khi xét các tương đương trên. Phiên âm
hợp lệ không bị trừ điểm vì giống từ Việt khác; thiếu nhãn chỉ là lỗi khi nguồn
xác định được giá trị rõ ràng. Lỗi entity riêng có thể `faithful: true` nhưng vẫn
failed; lỗi bắt buộc sửa phải có điểm dưới 4, không dùng điểm 4 kèm yêu cầu sửa.
Mỗi review/summary mới ghi `rubric_version` để phân biệt với các lượt chấm cũ.
Đổi rubric không tự gen lại call đã đạt; dùng retry cho các case failed.

Kiểm chứng rubric mới: 25 test offline qua. LLM thật chấp nhận 5 mẫu hợp lệ
(size/sai, M/em–L/eo, hạn đổi, SKU tham chiếu cùng call, mã đơn mơ hồ không bịa
entity), đều 5/5; từ chối 2 mẫu sai thật (22→23 và gán tồn kho cho câu hỏi).
Một export thật trên dataset tạm tạo “Anh muốn đổi sai em sang eo.” với nhãn
M/L và “Thời hạn đổi là hai mươi hai ngày.” với `return_days: 22`, review 5/5.
Không thay conversation, ground truth hoặc WAV trong dataset người dùng.

Mỗi call đạt được merge và lưu ground truth nguyên tử ngay, không chờ hết batch.
Call lỗi API/schema/phiên âm/LLM review được ghi vào review và vẫn xử lý các call
còn lại; cuối batch CLI trả exit 1 nếu có call thất bại, nên script không chạy TTS.
Nếu gen lại một call bị lỗi, ground truth đã có của call đó vẫn giữ nguyên, nhưng
review mới nhất đánh dấu failed. Không ghi candidate lỗi vào file dùng cho TTS.
Conversation gốc không thay đổi và không sinh WAV.

Có thể dùng `--products PATH` để chỉ định JSONL mapping SKU/tên/alias của dataset
khác; mặc định Products seed hiện có, không gửi giá/tồn kho sang extractor.

### Review, resume và retry ground truth

Các file nằm riêng trong ASR, không trộn với review conversation ở dataset root:

- `asr/ground_truth.json`: các call đã chuyển và được chấp nhận.
- `asr/judge_reviews.jsonl`: append mọi lần thử, gồm ID, source hash, model, tag,
  score, faithful, summary/issues, stage và error nếu lỗi; candidate đã parse
  nhưng bị từ chối được lưu trong review để kiểm tra, không dùng cho TTS.
- `asr/judge_summary.json`: tổng số call hotline, số đạt, `failed_sessions`,
  `unreviewed_sessions`, `stale_sessions`, `missing_sessions`, điểm trung bình,
  `all_passed`. Lỗi chưa có điểm judge dùng `score: null`, không gán điểm giả.

```powershell
# Resume: chỉ làm call thiếu, lỗi hoặc source đã đổi
uv run python scripts/dataset/generate_ground_truth.py --dataset dataset/generated

# Xem lựa chọn trước, rồi chỉ retry những call lỗi theo review mới nhất
uv run python scripts/dataset/generate_ground_truth.py --dataset dataset/generated --retry-failed --dry-run
uv run python scripts/dataset/generate_ground_truth.py --dataset dataset/generated --retry-failed --tag gt-v2

# Lọc một call; không thay các call đạt khác
uv run python scripts/dataset/generate_ground_truth.py --dataset dataset/generated --retry-failed --dialogue-id S006-1

# PowerShell: chỉ retry ground truth, không chạy conversation/audio
.\scripts\dataset\generate_all.ps1 -RetryGroundTruth
```

`--retry-failed` không dùng cùng `--overwrite`. File GT cũ chưa có source hash/
review sẽ được chuyển và review lại một lần khi resume. Nếu sửa prompt/model mà
conversation không đổi, dùng `--overwrite` (PowerShell `-OverwriteGroundTruth`).
Source thay đổi được tự phát hiện; thay đổi prompt không tự làm mất hiệu lực call
đã đạt. Không có việc phù hợp thì không gọi API hoặc ghi lại file.

Chạy lại `generate_all.ps1` mặc định tiếp tục GT; chỉ khi bước này thành công mới
sinh audio. Ở phiên bản exporter cũ, các dòng `Converted` trước lỗi chưa được lưu
nếu batch chưa hoàn tất; không thể resume phần đó từ console log. Cơ chế checkpoint
mới bảo toàn các call đạt từ những lượt chạy sau cập nhật này.

Kiểm chứng cập nhật: 25 test offline exporter/checkpoint/entity/TTS qua, gồm chữ
“E pia…” đầu câu, lỗi giữa batch vẫn giữ call đạt, resume sau ngắt, retry riêng
failed, giữ output cũ khi candidate bị từ chối và thay đổi source hash. CLI dry-run
chọn `S006-1`; PowerShell `-RetryGroundTruth -DryRun` chạy đúng nhánh chỉ GT.
Không gọi LLM/TTS thật hoặc sửa dataset hiện có trong lượt kiểm chứng này.

Nếu các call được chọn có nhiều `call_date`, exporter không bịa một
`reference_date` chung. `scripts/eval/run_asr_eval.py` mặc định ngày BTC 2026-10-15 nếu
header không có ngày; để chấm entity ngày tương đối đúng, chọn các call cùng ngày
và truyền `--call-date` tương ứng khi khác ngày mặc định.

Kiểm tra implementation: 38 test exporter/entity contract/raw generation qua.
Smoke API thật với chữ số đã xác nhận `0901234567` giữ đủ số 0 đầu,
`4.890.000đ` thành “bốn triệu tám trăm chín mươi nghìn đồng”,
ngưỡng miễn ship `2.000.000đ` được gán `min_free_ship_vnd: 2000000`,
và câu hỏi “COD được không?” không bị gán thành lựa chọn thanh toán.
Nguồn được đối chiếu byte-identical; dữ liệu smoke tạm đã được xóa.

Đã chạy API thật export toàn bộ 6 call hotline (76 turns) của pilot vào
`dataset/generated/asr/ground_truth.json`; cả sáu qua bước đối chiếu nội dung.
Validator chấp nhận 6 dialogues; TTS loader đọc đủ 6 call/76 turns. Đối chiếu
SHA-256 xác nhận 5 file conversation và ground truth BTC gốc không thay đổi.
BTC gốc vẫn validate đủ 4 dialogues. Chưa sinh WAV trong bước export này.

## 8. Sinh audio TTS từ ground truth

Chạy exporter ở mục 7 trước. TTS đọc `dataset/generated/asr/ground_truth.json`
theo cấu hình mặc định; dataset/output khác thì chỉ định `--input PATH`.

Pipeline dùng [zerotts==0.1.5](https://pypi.org/project/zerotts/) chạy inference trên CPU.
Notebook dùng môi trường Python 3.12; cài và chạy bằng:

```powershell
uv sync --extra tts
uv run --extra tts python scripts/dataset/generate_tts.py --dialogue-id S001-1 --dry-run
uv run --extra tts python scripts/dataset/generate_tts.py --dialogue-id S001-1
```

TTS chỉ dùng ground truth độc lập đã chuẩn bị; không dùng các conversation raw như thể chúng đã được gán nhãn.

Lần đầu tải model khoảng 900 MB vào Hugging Face cache bên trong
`models/zerotts/`. Thư mục này có `.gitkeep`; các nội dung model được Git bỏ
qua. Pipeline chạy CPU, model có sample rate 48 kHz. Không cần GPU.

Sinh toàn bộ hội thoại hotline đã có trong ground truth:

```powershell
uv run --extra tts python scripts/dataset/generate_tts.py
```

Config mặc định là `dataset/generation/tts/config.yml`; đường dẫn tương đối tính
từ repository root. Output mặc định là `dataset/generated/audio_zerotts/cloned/`
để không trộn với WAV F5/preset cũ và không bị resume bỏ qua sau khi đổi pack.

`model.repo_id` chọn repository model; `model.model_dir` là thư mục cache gốc,
mặc định `models/zerotts`; `model.num_threads` mặc định 4. `model.voices_dir`
nhận một thư mục pack đã giải nén hoặc một ZIP thật. `model.voice_packs` nhận
danh sách ZIP; `--voice-pack PATH` có thể lặp nhiều lần. ZIP được import bằng
API chính thức vào `<model_dir>/custom_voices`, không ghi vào `~/.zerotts/voices`.
Các lượt chạy sau tự nạp pack đã import trong thư mục model này. Thiếu file
hoặc pack không tương thích sẽ báo lỗi, không thay bằng giọng khác.

- Loader tải model ZeroTTS một lần mỗi lượt chạy; inference CPU.
- Config mặc định đã bật regional mode bằng 5 voice pack người dùng cung cấp.
  Nam miền Trung chưa có pack nên được gán tường minh preset nam `giahuy`;
  đây không phải giọng miền Trung đã được xác nhận.
- Không tự mở rộng số/ngày/viết tắt bằng `normalize_vi_text`. Turn dài được chia bằng
  `zerotts.chunking.chunk_text(normalize_punctuation(text), max_chunk_sec=15)`,
  sau đó `clean_segment_punctuation`; các chunk giữ thứ tự và chỉ nghỉ giữa
  các turn.
- `--dry-run` kiểm tra input, đường dẫn ZIP/thư mục và route theo gender/region,
  chưa import ZIP, tải weights hay tạo audio; voice name/latent compatibility
  được kiểm tra lúc gen. WAV đã có vẫn được resume; chỉ công bố file tạm sau
  khi đủ mọi turn. Đổi giọng cần output mới hoặc `--overwrite`.

Đã import thực tế đủ 5 pack; pipeline mặc định sinh hoàn chỉnh S001-1 gồm
12 lượt, WAV mono 48 kHz dài 97,38 giây. Chưa nghe/chấm phát âm hoặc xác nhận
accent độc lập; nhãn giới tính/vùng miền theo mô tả người dùng.
Đã sinh thêm 6 mẫu ngắn đủ mọi tổ hợp giới tính/vùng, gồm cả preset fallback,
tại `outputs/tts_supplied_voice_samples/`; đều là WAV mono 48 kHz có tín hiệu
hợp lệ. `verification.json` lưu route, voice ID, thời lượng và peak từng mẫu.
Notebook có 9 code cell qua kiểm tra cú pháp; cell dựng config đã chạy với
thư mục ZIP thực trên local, chưa chạy trên hạ tầng Kaggle.

### Import voice pack clone và chọn đúng vùng

ZeroTTS local chỉ inference, chưa phát hành voice encoder. Clone phải thực hiện
trên [ZeroWeight Audio Studio](https://platform.zeroweight.ai/audio/voice-clone)
bằng tài khoản được phép, rồi tải ZIP từ Voice Library. Không chuyển MP3/WAV
thành `voice.npz` bằng cách đổi đuôi hoặc tạo latents giả.

```powershell
uv run --extra tts --frozen python scripts/dataset/generate_tts.py --voice-pack "D:/Downloads/giong-cua-ban.zip" --config dataset/generation/tts/config.yml --max-samples 1
```

Đây là ví dụ đường dẫn do người dùng cung cấp. Import in tên pack thực tế;
giá trị `voices` phải dùng đúng tên đó, không suy từ tên file ZIP hoặc tên
giọng Vbee. Nếu còn dialogue chờ, lệnh gen audio nên phải kiểm tra mapping trước.
Nếu WAV đã có hết, ZIP chỉ định vẫn được import mà không ghi đè audio cũ.
Có thể dùng `model.voice_packs` thay cho tham số CLI. Sau khi import thành công,
bỏ đường dẫn ZIP khỏi cấu hình nếu đã di chuyển/xóa ZIP; pack đã cài vẫn được nạp.

| Khóa mapping trong `voices` | Vai/giọng cần cung cấp |
|---|---|
| `customer_bac_male` / `customer_bac_female` | Khách nam / nữ miền Bắc |
| `customer_trung_male` / `customer_trung_female` | Khách nam / nữ miền Trung |
| `customer_nam_male` / `customer_nam_female` | Khách nam / nữ miền Nam |
| `agent_nam_female` | Agent nữ miền Nam, nên khác giọng khách |

### Mapping đang dùng và vị trí tài sản

| Vai/loại giọng | Pack/preset đang dùng | Tên pack thực tế |
|---|---|---|
| Khách nam Bắc | Đạt TQ | `scrLAi6oWfqId99l7yt6` |
| Khách nữ Bắc | cam | `DO0LS49Nwrh1zOVazCNu` |
| Khách nam Trung | Preset Gia Huy — fallback được cho phép, chưa xác nhận accent Trung | `giahuy` |
| Khách nữ Trung | Hương Giang | `gmelhwHQFKAzmobB8eSo` |
| Khách nam Nam | Anh Quân | `anhquan` |
| Khách nữ Nam | Nữ trẻ trung | `A1qIjbHfvxQW59Ob0CvG` |
| Agent nữ Nam | Nữ trẻ trung | `A1qIjbHfvxQW59Ob0CvG` |

ZIP đã chuyển khỏi root vào `models/zerotts/voice_packs/` với tên dễ đọc:
`bac_m_dat_tq.zip`, `bac_f_cam.zip`, `trung_f_huong_giang.zip`,
`nam_m_anh_quan.zip`, `nam_f_nu_tre_trung.zip`. Không đổi ID/nội dung bên
trong ZIP. Runtime giải nén/kiểm tra pack tại `models/zerotts/custom_voices/`;
model weights vẫn ở cache Hugging Face trong `models/zerotts/`. Toàn bộ tài
sản model/voice này được Git ignore, `.gitkeep` của thư mục model vẫn giữ.
Manifest tại `models/zerotts/voice_packs/manifest.json` lưu tên gốc, hash và
mapping để đối chiếu.

**Giới hạn:** chỉ có một giọng nữ Nam nên agent và khách nữ Nam hiện dùng
cùng một pack, không phải hai người nói có giọng khác nhau. Muốn làm audio
diarization phân biệt hai vai này cần thêm pack nữ Nam khác; không đổi pitch
để giả như đã có hai speaker. Không tự hạ yêu cầu agent miền Nam sang một
preset chưa biết vùng. Khách nam Trung là fallback nam được khai báo rõ,
không giả nhãn accent Trung đã được kiểm chứng.

Trên Kaggle, đính kèm 5 ZIP đã đổi tên qua Input riêng và đặt `VOICE_PACKS_DIR`
trong notebook tới thư mục chứa chúng. Không có ZIP trong Git; notebook báo
thiếu file thay vì âm thầm bỏ clone. Output Kaggle là `audio_zerotts_cloned`.


Chỉ cần có một khóa customer theo vùng là bật **regional mode**: mọi customer
được chọn phải có vùng trong ground truth và mapping đúng giới tính/vùng;
agent bắt buộc có `agent_nam_female`. Thiếu mapping báo lỗi, không fallback
sang `male`, `female` hoặc vùng khác. Vùng chưa biết không tự đoán. Giới tính
`u` chỉ được thay bằng `generation.unknown_gender` nếu khai báo tường minh.
Agent luôn chọn nữ miền Nam, không đổi theo vùng khách hay metadata agent cũ.
Chế độ preset không có khóa vùng vẫn chạy như trước; không được tuyên bố nó
đã đạt accent vùng miền. Route key sai cũng bị báo lỗi thay vì âm thầm bỏ qua.

Các MP3 ở `dataset/generation/tts/references/vbee/` là mẫu demo Vbee, **không phải
voice pack**. Chỉ upload khi có quyền sử dụng để clone. Các mẫu Trung hiện là
Huế, không đại diện mọi tỉnh miền Trung. Người dùng đã cung cấp 5 ZIP thật;
cấu hình hiện dùng các pack này theo mapping bên trên, không dùng MP3 trực tiếp.


### Các tham số chạy

- `--config`: YAML khác; `--input`, `--output-dir`: đổi dữ liệu/đích.
- `--dialogue-id`: chọn ID, có thể lặp lại nhiều lần.
- `--max-samples N`: giới hạn số hội thoại chưa có WAV.
- `--pause-ms`: khoảng nghỉ giữa các turn.
- `--dry-run`: kiểm tra input/chọn giọng, không tải model hoặc gen audio.
- Mặc định resume bỏ qua WAV đã có; `--overwrite` mới sinh lại chúng.
  Sau khi sửa transcript, giọng hoặc tham số, dùng `--overwrite` hoặc output mới.

Luôn dùng `uv run --extra tts ...` để uv giữ bộ dependency audio trong môi trường.

Đã kiểm chứng local: 3 test TTS qua; dry-run đọc 6 hội thoại/76 turns; pipeline
ZeroTTS sinh mẫu hai giọng trên CPU thành WAV mono 48 kHz dài 4,54 giây.
Chạy lại với resume giữ nguyên WAV. Đây là kiểm tra kỹ thuật, chưa chấm chất
lượng phát âm hoặc xác nhận accent miền Nam. Notebook chỉ được kiểm tra cú pháp,
chưa chạy trên hạ tầng Kaggle.

### Notebook Kaggle

Import [`kaggle_tts.ipynb`](../../../dataset/generation/tts/kaggle_tts.ipynb) vào Kaggle. Bật Internet
(không cần GPU); chạy các cell theo thứ tự. Notebook clone public/private
(Kaggle Secret `GITHUB_TOKEN`), cài môi trường uv Python 3.12, tạo config riêng,
dry-run, gen/nghe mẫu, gen full và nén WAV. Mặc định `RUN_FULL = False`; chỉ bật
sau khi nghe mẫu. Model cache ở `/kaggle/working/models/zerotts` qua
`model.model_dir`. Output có thể tải ZIP và đưa lại vào Kaggle Input để resume
ở phiên mới.
Chi tiết về context, phong cách hội thoại và pipeline: [hướng dẫn generation hiện có](../../../dataset/generation/README.md).

## 9. Label conversation thành testset BTC

Luồng riêng tại `dataset/generation/label_test/`, entrypoint
`scripts/dataset/generate_label_test.py`. Không sửa raw conversation, manifest tham chiếu,
ground truth ASR, WAV hoặc các file scenario đã import từ Excel.

```powershell
# Xem phạm vi, không gọi API/ghi output
uv run python scripts/dataset/generate_label_test.py --references dataset/generated/testset.json --sample 3 --dry-run

# Public và private theo tên manifest; output-dir là ROOT, script tự thêm split
uv run python scripts/dataset/generate_label_test.py --references dataset/generated/testset.json --output-dir dataset/generated/test_set --tag labels-v1
uv run python scripts/dataset/generate_label_test.py --references dataset/generated/private_test.json --output-dir dataset/generated/test_set --tag labels-v1

# Có thể nhận cả hai manifest trong một lệnh
uv run python scripts/dataset/generate_label_test.py --references dataset/generated/testset.json --references dataset/generated/private_test.json

# Chỉ một scenario; ID ổn định từ (customer_id, journey_id)
uv run python scripts/dataset/generate_label_test.py --references dataset/generated/testset.json --scenario-id LBL-C003-J070
```

Tên custom manifest cần `--split public|private`. Không cho ghi manifest private
vào split public hoặc ngược lại. `--sample N` giới hạn số scenario cần thử trong
mỗi manifest; không đổi manifest gốc. Chạy tuần tự theo scenario, không mở worker
đồng thời để tránh gọi chồng API/ghi đè checkpoint.

```text
<output-root>/
  public/
    LBL-C003-J070.json
  private/
    ...
  _reviews/
    public/
      judge_reviews.jsonl
      judge_summary.json
      provenance.jsonl
    private/
      ...
```

Chỉ file scenario BTC nằm trực tiếp trong public/private. Pipeline sinh nhãn dùng
`_reviews/<split>/` để lưu kết quả chấm và tiếp tục từ lần chạy trước. Summary
thống kê toàn manifest, không chỉ sample đang chạy; `all_passed: false` là bình
thường nếu mới label pilot và còn scenario chưa chạy.

### Nguồn, oracle và rubric

- Python join đúng `(customer_id, journey_id)`, giữ level đã phân loại trong manifest,
  cố định identity/kênh/ngày/thứ tự call và copy nguyên văn lượt C thành
  `customer_turns`. LLM chỉ trả nhãn.
- Context chứa source A/C, history thật trước scenario, schema/keys/tool BTC và
  registry slot/TTL runtime. Không dùng hidden blocker, ngân sách private hoặc
  expected outcome trong seed làm bằng chứng khách đã nói.
  Prompt chỉ gửi một bản nội dung evidence; session dùng `turn_ids`, oracle dùng
  ID evidence để tham chiếu. Catalog giới hạn ở sản phẩm được nói trong scenario,
  target/related SKU và SKU đơn có nguồn; vẫn giữ đủ variant màu/size của sản phẩm.
  Bản typed đầy đủ vẫn nằm trong context nội bộ cho validator/provenance.
- Oracle chạy chính hàm BTC trong module state cô lập: giá/tồn kho theo ngày,
  quote theo identity/address thật và policy có nguồn. Không gọi backend ngoài,
  không sửa BTC hay tự tính lại giá khuyến mãi. Giá sàn nội bộ bị loại khỏi payload.
- Đơn nhiều máy có vòng yêu cầu read-only `pricing.quote_order`: labeler nêu basket
  và nguồn C, Python trả quote thật, labeler hoàn thiện nhãn. Không tạo đơn giả
  hoặc dùng kết quả cộng giá do model tự suy luận.
- History/đơn có nguồn được kiểm tra qua `FixtureManager` rồi đưa vào `seed_history`.
  Đây là CRM fixture, không nạp oracle hay đáp án vào memory của agent. CRM order
  fixture không tự tạo BTC runtime `_ORDERS`; validator không cho đòi một
  `order.update` thành công với đơn mà backend thực tế không tìm thấy.
- Mỗi trường nhãn khác rỗng cần evidence `{path, source_ids}`. Có thể nhóm nhiều
  ID nguồn tại một field/container để phủ các giá trị liên quan; evidence ở path
  cụ thể hơn được ưu tiên. Facts/memory trộn lời A/C phải dẫn chứng riêng từng slot
  để không dùng lời khách không liên quan hợp thức hóa giá do agent nói.
  Validator kiểm tra ID, timeline, consumer và quyền nguồn của slot; oracle bổ sung
  chỉ map tên sang SKU, không giả làm tool_result của agent đang replay.
  Carry-over cần nguồn trước call; `must_not_ask` chỉ dùng nguồn trước hoặc lời khách
  mở đầu, không dùng fact chỉ biết ở lượt sau. `size` không thuộc `must_not_ask`;
  `payment` không thuộc carry-over. Lời agent báo giá một mình không đủ để lưu
  `price_quoted_vnd`; khách xác nhận ở call sau chỉ thiết lập fact từ thời điểm đó.
- `product_advised` là **một SKU chuẩn**, không phải tên sản phẩm, chuỗi ghép hay list.
  Khi khách nhắc nhiều sản phẩm, sản phẩm nhắc cuối ghi đè sản phẩm trước, theo thứ tự
  lượt khách rồi thứ tự trong câu. Facts lấy giá trị cuối call hiện tại; memory lấy
  giá trị mới nhất đến hết call. Ví dụ Joie Pact → Combi Sugocal lưu `SKU-MB-STR2`;
  Chicco → Spectra S1 → Medela Swing Maxi lưu `SKU-MB-PUMP2`. Oracle cung cấp aliases;
  validator chặn SKU ngoài oracle và sai thứ tự khi nhận diện được tên/mã rõ ràng.
  Combo có `attributes.bundle_of` là một sản phẩm với SKU riêng; tên rút gọn
  `combo <sản phẩm chính>` nhận diện được cả cách nói “kèm hai …” thay vì “+ 2”.
  Tên thành phần nằm trong cụm combo không phải một sản phẩm độc lập ghi đè combo;
  nếu nhiều combo trùng tên rút gọn, resolver không tự chọn một mã.
- Validator dùng format BTC và check bổ sung key, predicate, tool/args, oracle,
  fixture/preconditions và nguồn bằng chứng. `args_match` là subset, không bắt
  điền mọi tham số. Key mới nằm trong `proposed_keys` để review registry/consumer;
  không tự được đưa vào test chính thức chỉ vì tên hợp snake_case.
- `rubric.py` có prompt label/repair/review riêng, không dùng rubric conversation
  hoặc ASR; rubric hiện tại là `btc-label-v7`. Sinh mới dùng JUDGE.
  Retry dùng model/reasoning riêng bên dưới cho cả sửa nhãn và review, bằng hai request
  độc lập. Chỉ gửi judge khi deterministic validation đã sạch.
  Reviewer chấm grounding, timeline/TTL/identity, business truth, khả năng replay
  và predicate có thực sự chấm được, không bắt mua hay bắt chước lỗi agent nguồn.
- Basket oracle có `freeship`/`total_vnd` ở root; product quote có đơn giá ở `quote`.
  `price_vnd` luôn là đơn giá, không phải tổng basket. Basket quote không chứng minh
  một đơn lịch sử đã được tạo hoặc được miễn phí vận chuyển.

Scenario chỉ xuất sau khi validator không có lỗi, judge đạt `--min-score` (mặc định 4)
và không còn issue bắt buộc sửa. Review/provenance giữ candidate, nhãn, evidence,
phiên nguồn, source hash và rubric version; không nhét metadata vào scenario BTC.
Mỗi scenario đạt được lưu nguyên tử ngay. Lỗi ở scenario khác không mất file đạt;
process trả exit 1 nếu có attempt failed. Schema/validator không chứng minh được
mọi ngữ nghĩa; vẫn cần đọc pilot trước khi dùng làm benchmark.

### Resume và sửa riêng case failed theo feedback

```powershell
# Cùng lệnh: bỏ qua file đạt có source/contract hash và artifact hash còn khớp
uv run python scripts/dataset/generate_label_test.py --references dataset/generated/testset.json

# Chỉ thử lại review failed mới nhất, kèm candidate và feedback cũ
uv run python scripts/dataset/generate_label_test.py --references dataset/generated/testset.json --retry-failed --tag repair-v2
uv run python scripts/dataset/generate_label_test.py --references dataset/generated/private_test.json --retry-failed --tag repair-v2

# Nâng model + reasoning riêng cho retry (không đổi model sinh hội thoại)
uv run python scripts/dataset/generate_label_test.py --references dataset/generated/testset.json --retry-failed --retry-model gpt-6.1-sol --retry-reasoning-effort high --max-repairs 2 --tag repair-v11

# Giới hạn case để chỉnh prompt/kiểm tra
uv run python scripts/dataset/generate_label_test.py --references dataset/generated/testset.json --retry-failed --scenario-id LBL-C003-J070
```

Retry nạp candidate/evidence cũ, khôi phục basket requests đã resolve từ review log
và tính lại validation bằng contract hiện tại; không bắt model xin lại cùng basket.
Model trả **patch từng field**, chỉ được sửa các field được feedback/validator chỉ ra.
Field/call không nằm trong patch được giữ nguyên. Với `success_if`, chỉ predicate
được nêu mới đổi; predicate safety bị bỏ qua trong patch vẫn được giữ. Null xóa
predicate tùy chọn, `{}`/`[]` xóa nội dung map/list; evidence mới thay toàn bộ citations
của field được sửa. Schema đưa enum key/consumer hợp lệ trực tiếp vào request.

Mỗi scenario có một attempt ban đầu và tối đa `--max-repairs` lượt vá bổ sung
(mặc định 2; đặt 0 để không sửa bổ sung). Mỗi lượt validate trước judge; nhãn còn
lỗi deterministic không tốn một request review. Log `attempts` giữ stage/score/issues/
validation errors từng lượt. Không tự lặp vô hạn hoặc hạ tiêu chuẩn để lấy điểm đạt.
Reviewer không nhận điểm/feedback cũ; khuyến nghị của reviewer không cao hơn contract.

Retry/repair mặc định dùng `gpt-6.1-sol` trên provider OpenAI, reasoning `high`;
provider khác giữ model JUDGE. Endpoint phải hỗ trợ model và reasoning đã chọn,
không có fallback âm thầm. Dùng `LABEL_RETRY_LLM_MODEL`,
`LABEL_RETRY_REASONING_EFFORT` để cấu hình mặc định; CLI `--retry-model` và
`--retry-reasoning-effort` có ưu tiên cao hơn. Các model này dùng chung provider,
API key/base URL của JUDGE, không đổi CUSTOMER/SALES/ground-truth exporter.
Review log ghi label/judge/repair model và reasoning; chi phí/thời gian của retry
có thể cao hơn sinh mới.
Smoke `repair-v11`: ba scenario public retry đã qua validator và judge 5/5 bằng
`gpt-6.1-sol`/`high`; không relabel 47 scenario đã đạt trước đó.

`--overwrite` chủ động label lại các case được chọn; không dùng cùng retry.
Nếu replacement failed, giữ nguyên file đạt cũ và ghi trạng thái failed mới trong
review; không xuất candidate lỗi. Không có việc phù hợp/dry-run thì không gọi API
hoặc ghi lại output. Nếu nguồn/oracle/contract hoặc level trong manifest thay đổi,
resume đánh dấu stale và làm lại case liên quan. Đổi prompt không tự invalid các
case đã đạt. Khi sửa level ở file đã xuất, giữ nguyên log/hash review lịch sử;
review cũ không chứng minh level mới đã được judge duyệt.
  Nâng rubric version sẽ đổi hash: các file đã đạt theo rubric cũ vẫn được giữ
  nguyên, nhưng summary có thể đánh dấu stale. `--retry-failed` không relabel các
  case đã đạt đó; resume thông thường mới xử lý stale.

Output mặc định là `dataset/generated/test_set/{public,private}`. Các file Excel
có sẵn được giữ nguyên; labeler chỉ quản lý namespace `LBL-*`. Nếu có file `LBL-*`
ngoài manifest hiện tại, script từ chối để tránh chạy nhầm case cũ; không tự xóa
dữ liệu. Luồng import Excel thay snapshot cả split, nên không chạy lại importer
sau khi label nếu muốn giữ các file `LBL-*` trong cùng thư mục, hoặc dùng root khác.
Private ở đây là bộ tự kiểm thử riêng, không
phải private ẩn BTC. Đánh giá agent bằng runner riêng sau khi duyệt nhãn; việc
label đạt không khẳng định agent đã đạt TSR/CCR/RQR.

### Kiểu predicate và context cho labeling

`success_if` có schema typed riêng và có thể bỏ ở call thiết lập facts như
SAMPLE-05 call_1 của BTC; nếu có thì không được rỗng/tautological. Scenario vẫn
phải có tiêu chí BTC chấm được. TSR, CCR/RQR, HR và memory checks bổ sung nhau,
không phải một checklist buộc agent đọc đủ mọi chủ đề của hội thoại gốc.
`brief_must_contain` là **mảng tên field của HandoffBrief**, ví dụ
`["conversation_summary", "escalation_reason", "open_questions", "next_action"]`;
không phải object chứa nội dung brief hoặc mảng câu văn. BTC chỉ kiểm tra các
field này khác rỗng. Nhánh handoff của BTC bỏ qua `args_match`, nên validator
không cho dùng nó làm điều kiện giả. Với tool khác, `args_match` vẫn là subset.
Lỗi kiểu được chặn ngay tại output schema và lỗi tên field bị validator chặn.

Context giữ đầy đủ danh sách/schema tool BTC, nhưng chỉ lấy policy liên quan từ
policy refs và chủ đề thực sự đã nói, cùng dữ liệu catalog/quote theo ngày.
Giá trị oracle có bản typed cho validator/provenance; prompt không nhận thêm
một bản typed trùng với đoạn JSON evidence đã có. Feedback cũng không lặp lại
calls trong proposal khi candidate đã chứa toàn bộ nhãn. Không bỏ review issue
hoặc bằng chứng cần thiết để lấy điểm đạt.

Label scenario nhiều call có request dài hơn conversation. Nếu endpoint timeout,
lỗi được lưu với score null, không xuất file giả. Có thể điều chỉnh timeout qua
biến môi trường hiện có, ví dụ PowerShell `$env:LLM_TIMEOUT_SECONDS = "180"`;
`LLM_MAX_RETRIES` điều khiển retry HTTP của SDK, không phải số vòng sửa nhãn.

Lưu ý split: manifest chọn journey, không bảo đảm held-out theo khách. Fixture
`seed_history` giữ các phiên thật trước journey, kể cả journey không nằm trong
manifest đang label; nếu khách có ở cả hai split, history public có thể chứa
phiên được chọn cho private. Đây là bộ tự kiểm thử replay có lịch sử, không phải
cam kết private chưa từng xuất hiện trong dữ liệu public. Nếu cần held-out chặt,
phải chia manifest theo customer trước khi label; script không tự sửa lựa chọn.

### Pilot đã kiểm chứng

12 test hồi quy labeling qua; đã chạy LLM thật và publish 3 scenario / 9 call:

| Split | Scenario | Judge |
| --- | --- | --- |
| public | LBL-C003-J070 | 4/5 |
| public | LBL-C028-J069 | 5/5 |
| private | LBL-C001-J001 | 5/5 |

Pilot đã bắt các lỗi kiểu predicate, trích dẫn do model tự chép, thiếu coverage
nguồn và rubric reviewer đòi checklist vượt cơ chế BTC. Đã sửa bằng schema typed,
source ID nhóm + nguồn nguyên văn do Python giữ, và rubric theo metric thực tế.
Retry thật dùng candidate/feedback từ các review failed trước đó; khi sửa riêng
C028, hai file public/private đã đạt giữ nguyên từng byte.

Runner thật nạp đủ 3 scenario/9 call, validator BTC không có lỗi. Resume từng
scenario và retry cả hai manifest với API credentials bị tắt đều chọn 0 việc,
không ghi lại bất kỳ file output/review nào. Đây là kiểm chứng luồng label/review/
publish/resume, chưa phải kết quả benchmark agent TSR/CCR/RQR. Còn các scenario
khác trong manifest chưa label, nên summary toàn bộ vẫn chưa `all_passed`.

Output mặc định đã đổi sang `test_set/{public,private}`. Các mẫu pilot và review
đã sinh trước đó vẫn giữ tại `dataset/generated/labeled_test_set/` để review,
không tự chuyển/xóa hoặc nhập vào bộ test đang có. Muốn tiếp tục làm việc riêng
với pilot, truyền `--output-dir dataset/generated/labeled_test_set`.
12 test labeling và dry-run thực tế đã xác nhận đường dẫn mặc định mới, đồng
thời kiểm tra giữ nguyên file Excel có sẵn trong cùng split.

## Chuyển `seed_history` sang định dạng BTC

Bộ test của team ghi các phiên cũ (`SEED-...`) theo định dạng lịch sử trong `crm_seed.json`. BTC yêu cầu thêm trường `facts` (mỗi fact kèm `as_of`), có thể rỗng hoặc vắng, và bộ ẩn có cả hai dạng. Script sau viết lại các phiên seed từ transcript đã sinh:

```powershell
uv run python scripts/dataset/add_seed_facts.py --scenarios dataset/generated/test_set/public --scenarios dataset/generated/test_set/private --write
```

- `summary`: một đến hai câu như ghi chú CRM, không có tên hoặc SĐT. Phiên không có `facts` thì `summary` tự nêu các dữ kiện.
- `facts`: chỉ giữ dữ kiện có câu trích nguyên văn trong hội thoại (câu của khách; riêng giá và mã khuyến mãi là câu của nhân viên) và qua các bộ chuẩn hóa của perception. `interest_sku` lấy từ sản phẩm thiết kế của phiên khi khách nhắc tên. `as_of` là ngày của phiên.
- Khoảng một nửa số phiên giữ `facts`; phần còn lại có `facts: []` hoặc không có khoá (chia theo hash của `session_id`, chạy lại không đổi).
- Câu trả lời của model được lưu ở `.tmp/seed_facts_cache.json` để chạy lại không gọi model. Không có `--write` thì chỉ in ra.

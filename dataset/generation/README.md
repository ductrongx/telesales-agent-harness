# Sinh dataset từ seed đã chuẩn bị

Pipeline sinh hội thoại từ dữ liệu đầu vào. Judge đánh giá chất lượng hội thoại. Các ví dụ dùng bộ private yêu cầu manifest riêng của nhóm. Để thử trên dữ liệu đi kèm, dùng `dataset/generated/testset.json` và kiểm tra bằng `uv run --no-sync python scripts/dataset/validate_test_set.py --split public`.

## Các file Python

| File | Công dụng |
| --- | --- |
| generate_dataset.py | Chạy nhiều khách đồng thời, giữ thứ tự phiên từng khách, hiển thị tiến độ, lưu conversation và review. |
| generation_progress.py | Tiến độ Generated/Saved, trạng thái worker và sự kiện; log thường khi redirect. |
| seed_data.py | Đọc seed và tạo context cho customer, sales, judge. |
| prompts.py | Prompt hội thoại và judge. |
| llm.py | Đọc cấu hình .env và gọi API. |
| convert_excel_to_jsonl.py | Đổi Excel thành JSONL seed. |
| label_test/ | Label conversation thành scenario BTC, oracle theo ngày, evidence, rubric riêng, review/checkpoint và retry theo feedback. Entry: `scripts/dataset/generate_label_test.py`. |


## Nạp bộ test scenario từ Excel

Đây là luồng import riêng, không phải pipeline JSONL seed → hội thoại và không
dùng LLM. Nguồn là [Google Sheet test_dataset](https://docs.google.com/spreadsheets/d/13I69MkmIsAgm4JVSLp4KKcS47fXepeeVncZ42iogg5E/edit).
Tải qua File → Download → Microsoft Excel hoặc
[export XLSX](https://docs.google.com/spreadsheets/d/13I69MkmIsAgm4JVSLp4KKcS47fXepeeVncZ42iogg5E/export?format=xlsx),
thay `dataset/generation/input_data/test_dataset.xlsx`. Giữ hai tab `public` và
`private`; các tab backup không được loader đọc. Không dùng `dataset_seed.xlsx`
làm nguồn và không đưa credentials/token truy cập vào repo.

Tab `public` xuất thành `dataset/generated/test_set/public/`; tab `private` thành
`dataset/generated/test_set/private/`. Public là mặc định. Private chỉ được nạp
khi chọn rõ `--split private`; dữ liệu private hiện không hợp lệ. Lỗi private
được báo và không được tự bỏ qua hay tự xuất.

Chạy từ thư mục gốc:

    uv run python scripts/dataset/load_test_set.py --input dataset/generation/input_data/test_dataset.xlsx --output-dir dataset/generated/test_set
    uv run python scripts/dataset/load_test_set.py --input dataset/generation/input_data/test_dataset.xlsx --output-dir dataset/generated/test_set --split public
    uv run python scripts/dataset/validate_test_set.py --input-dir dataset/generated/test_set
    uv run python scripts/dataset/validate_test_set.py --input-dir dataset/generated/test_set --split public

Lệnh nạp mặc định chỉ chọn public; validator mặc định kiểm tra cả hai split,
hoặc giới hạn bằng `--split public` / `--split private`. Nạp lại một split cần
toàn bộ workbook: đó là snapshot thay thế các JSON scenario của split được chọn,
để nhận cả case thêm, sửa và xóa; không phải append delta. Split còn lại được giữ
nguyên. Hai thư mục split được tạo nếu chưa có.

Mapping Excel → scenario BTC:

| Cột nguồn | Output / cách xử lý |
| --- | --- |
| `scenario_id` | Tên `<scenario_id>.json` và ID trong file; không đổi ID. |
| `session_index` | Gom/sắp thành `calls.call_1` đến `call_3`; thiếu/trùng index là lỗi. |
| `level`, `persona`, `hard_case` | Thuộc tính cấp scenario, phải nhất quán giữa các dòng cùng ID. |
| `customer_id` | Join `dataset/btc/catalog/crm_seed.json`: `phone` → `customer_phone`, `name` → `customer_name`, giữ `honorific`. Không join bằng SĐT dùng chung. |
| `test_notes` | `notes` cấp scenario: nếu khác giữa các phiên, gom đủ nội dung theo thứ tự với nhãn `call_n`; nếu giống nhau, giữ một bản. Không ép notes các phiên giống nhau. |
| `call_date`, `days_later` | Ngày ISO `YYYY-MM-DD` và integer; hỗ trợ hệ ngày Excel 1900/1904. `call_date` có ưu tiên theo spec BTC. |
| `channel` | `facebook` → `chat_fanpage`, `zalo` → `zalo_oa`; giữ `hotline` và nhãn canonical. |
| `expected_outcome` | Chỉ nhận `hen_goi_lai`, `chot_don`, `chuyen_may`, `tu_choi`; ô trống không xuất field. |
| Các cột cuộc gọi khác | Giữ trong `calls.call_n`, không chuyển ground truth thành lời thoại. |

Các cột JSON được parse riêng: `customer_turns`, `customer_turns_asr`,
`facts_established`, `must_carry_over`, `must_not_ask`, `success_if`,
`ground_truth_facts`, `seed_history`, `memory_expectation`. Giữ object/list,
boolean, số, null bên trong và chuỗi định danh có số 0 đầu. Cột mới chưa có
mapping được báo lỗi, không âm thầm bỏ. Khách mới ngoài CRM cần khai báo
`customer_phone`, `customer_name`, `honorific` trong nguồn; không thêm khách vào
CRM seed để hợp thức hóa case. Không có API key hoặc cấu hình LLM cho luồng này.

Đường dẫn CLI tương đối được resolve theo repo, không theo working directory.
Sửa/thêm case trong workbook đầy đủ rồi chạy lại cùng lệnh nạp public.

Loader và validator thuộc ba file production `dataset/generation/load_test_set.py`,
`scripts/dataset/load_test_set.py`, `scripts/dataset/validate_test_set.py`. Kiểm tra bao gồm
JSON hợp lệ (không key trùng hoặc số không hữu hạn), kiểu/shape BTC, trường
optional khớp với mẫu, ID scenario trùng trong split và tham chiếu call hợp lệ.
`args_match` là subset đối chiếu, không bắt buộc khai báo đủ mọi tool argument;
`facts_established` và `ground_truth_facts` là object JSON mở. Validator định
dạng không xác minh giá, tồn kho, trạng thái backend/đơn hàng hay reset memory.
Các facts là ground truth cho evaluator/simulator, không được tự nạp vào memory
của agent; bộ test này không phải conversation hoặc ASR dataset.
`dataset/btc/eval/validate_scenarios.py` được nhắc trong README BTC nhưng hiện
không có trong checkout, nên không gọi lại script đó. Mã đơn khai báo từ cuộc
trước được giữ nguyên; validator format không yêu cầu mã đó có sẵn trong CRM
ban đầu và không sửa mã để khớp tool runtime.

Đã chạy Excel hiện tại qua CLI từ root: public 51 scenario / 68 cuộc gọi;
validator đọc lại output thành công. Private rỗng, chưa nạp và chưa xác nhận
hợp lệ. Thiếu coverage vẫn có thể bổ sung sau bằng lần nạp lại; kết quả format
không khẳng định đạt đủ số lượng/coverage BTC.
Lượt tải lại từ Sheet đã chạy load và validate đều với `--split public`.
Đọc lại đủ 68 cuộc: giữ 57 `memory_expectation`, 4 `seed_history` và toàn bộ notes
nguồn. Output private không đổi, vẫn rỗng; không đọc/validate dữ liệu private
trong lượt này.

Regression:

    uv run python -m unittest tests.test_load_test_set -v

Đã chạy 11 test thành công: JSON lồng nhau/kiểu dữ liệu, ngày Excel 1900/1904,
mapping CRM/channel, optional outcome, field thiếu/sai kiểu, args_match subset,
JSON sai/key trùng/nonfinite, ID và index trùng, split isolation và snapshot
nạp lại, bảo toàn notes riêng từng phiên và phát hiện notes sai kiểu/xung đột.
Cả 7 mẫu BTC được chấp nhận mà không sửa bộ chuẩn.
Smoke CLI từ working directory tạm cũng load/validate thành công với đường dẫn
input tương đối theo repo. Output tạm bị xóa `level` và đổi `customer_turns`
thành string bị validator báo đúng file/field, exit code 1, không tự sửa dữ liệu.
Lượt kiểm private trước đó trả exit code 1 tại `B2-P-22`, dòng 26–27,
do khách mới `C051` thiếu định danh nguồn; không xuất một phần private.

## Contract raw conversation

Raw output is stored at `<output-dir>/conversation/conversations.jsonl` (the `--output-dir` value remains the dataset root); each line is a scenario keyed by `(customer_id, journey_id)`. Root identity fields and session metadata/turns follow the contract below. A customer may have multiple scenario lines; sessions match their journey, and session IDs remain unique corpus-wide for ASR references.

Quy tắc giọng: agent luôn nữ miền Nam (`f`/`nam`) trong profile sinh lời thoại và metadata. Customer dùng `voice_region` của phiên nếu có, rồi mới fallback `CRM.region`. TTS đã gán 5 pack thực do người dùng cung cấp; nam miền Trung dùng preset nam `giahuy` được cho phép, chưa xác nhận accent Trung. Agent và khách nữ Nam đang dùng chung pack Nữ trẻ trung vì chưa có giọng nữ Nam thứ hai. Thiếu mapping/file hoặc pack lỗi vẫn báo lỗi, không âm thầm thay thế; xem mapping và giới hạn trong [hướng dẫn TTS](../../docs/archive/legacy-specs/dataset_generation.md#mapping-đang-dùng-và-vị-trí-tài-sản).

Generator không extract entity, không tạo ground truth/ASR transcript, không ghi `audio_path` và không sinh audio.

Hai vai chỉ chia sẻ lời đã nói: customer giữ kế hoạch riêng, không thấy nguồn
nghiệp vụ/hướng dẫn nhân viên; agent thấy nguồn shop và playbook riêng, không
thấy kế hoạch, ngân sách hay sở thích chưa nói của customer. Danh tính khách
được chọn trường tường minh, không chuyển toàn bộ ghi chú CRM cho vai khách.
Xem [ranh giới thông tin và chuyển máy](../../docs/archive/legacy-specs/dataset_generation.md#ranh-giới-thông-tin-giữa-hai-vai).

Agent có thể kết thúc bằng chuyển người thật trong mô phỏng: `handoff: true`
kèm `done: true`, lưu `stop_reason: handoff` ngay sau lượt agent; không cần
sinh tiếp vai người nhận máy. Đề nghị chuyển máy còn chờ đồng ý không phải
handoff hoàn tất. Không suy ra đã thanh toán/tạo đơn từ việc chuyển máy.


## Chạy và vận hành

Từ repository root, điền .env theo `.env.example`. JSONL có sẵn thì bỏ qua converter:

```powershell
uv run python dataset/generation/convert_excel_to_jsonl.py
uv run python scripts/dataset/generate_dataset.py --dry-run --sample 3
uv run python scripts/dataset/generate_dataset.py --sample 3 --output-dir dataset/generated_pilot --tag pilot
```

Seed hiện tại đã tải từ Sheet vào `input_data/dataset_seed.xlsx` và chuyển lại
JSONL ngay trong `input_data/`: **62 khách, 100 journey, 260 session**.
Giữ nguyên toàn bộ 50 khách BTC gốc; **12 khách hư cấu C051–C062 được người dùng
cho phép bổ sung** đồng thời trong Sheet và `dataset/btc/catalog/crm_seed.json`.
Không gắn nhãn 12 hồ sơ này là dữ liệu BTC phát gốc. Chuyển 12 journey từ khách
được dùng lặp sang 12 khách mới để giữ tổng 260 phiên; mỗi khách mới có ≥2 hotline.
Giữ 6 `source_order` gốc và 2 đơn có sẵn trong CRM, không thêm đơn hàng giả.

Thống kê: **62 khách duy nhất có ≥2 hotline**, 36 khách có ≥3 hotline,
39 khách có call+chat; 198 hotline, 27 Facebook, 35 Zalo. Có 50 journey bổ sung
đủ ≥2 hotline để chọn/gán nhãn test public sau khi gen. Journey không phải khách
mới; khách có nhiều journey vẫn dùng lịch sử theo customer_id và thứ tự ngày.
Chỉ dùng định danh Facebook/Zalo thật sự có trong CRM. Tiêu chí M2 ≥60 khách
đa cuộc gọi đã đủ ở cấp kế hoạch nguồn, không còn thiếu do giới hạn 50 hồ sơ.

Thời lượng 276,3 phút và 50/198 call dự kiến có nhiễu (25,25%) vẫn là kế hoạch:
phải tạo WAV, đo thời lượng, áp nhiễu và chọn reference giọng vùng sau TTS.
Đây chưa phải bộ test đã gán nhãn, audio đã sinh hay kết quả simulator M2.

Đã so sánh bản tải lại với Sheet, kiểm tra định danh/tham chiếu/ngày/JSON và
chạy converter + `--full --dry-run`: nhận đúng 62 khách/260 phiên. Các hồ sơ
BTC gốc và 120 phiên gốc giữ nguyên; không gọi LLM trong cập nhật seed.
Chi tiết: `input_data/dataset_seed_m2_validation.json`.

Full run chỉ sau khi người dùng duyệt pilot 5 khách. Pilot hiện có 5 khách/12 phiên; không tự sinh full khi chưa được duyệt.

Các khách chạy song song, phiên cùng khách chạy tuần tự và dùng lịch sử đã sinh. Khách có đủ phiên được bỏ qua; dữ liệu một phần sinh tiếp phần thiếu. `--overwrite` thay phiên khách được chọn. `Ctrl+C` dừng request mới, chờ request đang chạy và lưu kết quả khách hoàn tất; resume bằng cùng lệnh. Điểm thấp không kích hoạt tự sinh lại.

`dataset_summary.json` is recomputed from the entire `conversation/conversations.jsonl`, including resume without new work and `--review-existing`. It reports customers, journeys, sessions, turns, sessions by channel and journey/session distributions. It does not establish planned scenario coverage.

Output keeps artifacts at the dataset root except raw conversation:

```text
<output-dir>/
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

`dataset_summary.json` is recomputed from `conversation/conversations.jsonl`. ASR and audio paths remain rooted at the dataset root.

`generated/testset.json` and `generated/private_test.json` stay at the dataset root and contain
`conversation_source: "conversation/conversations.jsonl"` and `scenarios` as a list of
`{"customer_id": "...", "journey_id": "...", "level": "M1", "level_reason": "..."}`.
`level` bắt buộc là M1/M2, được đọc và phân loại theo nội dung từng case;
`level_reason` lưu lý do đối chiếu BTC. Không chứa dialogue, calls hay assertions.
Public selects 50 multi-session journeys from the seed;
private selects 12 other journeys for self-testing, not BTC's hidden data.
Users may add valid references to private; raw generation does not overwrite these lists.

Judge chỉ là review chất lượng model, không phải evaluation agent. Đọc dẫn chứng/issues trước khi điều chỉnh prompt. Chấm lại:

```powershell
uv run python scripts/dataset/generate_dataset.py --customer C001 --review-existing --output-dir dataset/generated_pilot --tag judge-v2
```

Ground truth mẫu BTC được validate độc lập, không phải output generator:

```powershell
uv run python scripts/dataset/validate_dataset.py --ground-truth dataset/btc/asr/ground_truth.json
```

Contract entity BTC dùng cho bước export/validation riêng, không gán nhãn trong raw generation.

## Xuất ground truth cho audio

```powershell
uv run python scripts/dataset/generate_ground_truth.py --dataset dataset/generated --dry-run
uv run python scripts/dataset/generate_ground_truth.py --dataset dataset/generated
uv run python scripts/dataset/validate_dataset.py --ground-truth dataset/generated/asr/ground_truth.json
```

`load_ground_truth.py` reads `<dataset>/conversation/conversations.jsonl`, selecting
hotline sessions only; Facebook/Zalo are excluded from ground truth. It calls JUDGE
to create spoken text and extract entities. It does not change raw conversations or
create WAV. Ground truth remains at `<dataset>/asr/ground_truth.json`; `--output-dir`
changes the ASR destination. `--dialogue-id` filters calls and merges their results,
preserving every other call. Default resume skips passed calls with unchanged source;
`--overwrite` explicitly regenerates selected calls. Each accepted call is saved
atomically immediately, so a later API/schema/review failure does not lose completed work.
The second JUDGE call reviews semantic fidelity, pronunciation and entity grounding,
returning score 1–5, faithful, summary and issues. Failures are recorded per call and
processing continues; CLI exits 1 after the batch if any attempted call failed.
The dedicated conversion/review rubric lives in `ground_truth_rubric.py`, versioned
as `asr-spoken-v1` in new review records/summaries. Sharing the JUDGE model route
does not share the conversation-quality rubric. Contextual phonetics such as
size/sai, M/em and L/eo are equivalent; canonical entity values stay M/L/numeric.
`return_days` covers exchange/return eligibility, not pickup/refund processing.
Unique same-call SKU references are valid; ambiguous spoken order IDs must not be
fabricated merely to satisfy a completeness judgment.

`asr/judge_reviews.jsonl` appends every attempt; `asr/judge_summary.json` shows passed,
failed, missing, unreviewed and stale-source calls. These are separate from conversation
reviews at the dataset root. `--retry-failed` selects failed latest reviews only;
combine repeated `--dialogue-id` to narrow the repair. Existing successful calls and
raw conversations are preserved. `--min-score` defaults to 4. Example:

```powershell
uv run python scripts/dataset/generate_ground_truth.py --dataset dataset/generated --retry-failed --dry-run
uv run python scripts/dataset/generate_ground_truth.py --dataset dataset/generated --retry-failed --tag gt-v2
.\scripts\dataset\generate_all.ps1 -RetryGroundTruth
```

Entity chỉ dùng 21 key đã xuất hiện trong `dataset/btc/asr/ground_truth.json`,
đúng tên và kiểu trong `entity_contract.py`; chẳng hạn `min_free_ship_vnd`,
không dùng `shipping_threshold_vnd`. Các key mở rộng chưa có căn cứ BTC bị từ
chối, không được tự đặt alias. Prompt chỉ lấy dữ kiện thực sự nói ở từng lượt,
giữ đủ số tiền/ngày/mã/điện thoại, phủ định và câu hỏi; không enrich từ catalog.
Python tự aggregate các nhãn theo thứ tự nhắc, ghép full_text và kiểm tra idx/
speaker. Kiểm tra LLM không bảo đảm tuyệt đối nội dung; đọc mẫu trước khi TTS.
Chi tiết tùy chọn và giới hạn: [hướng dẫn dataset](../../docs/archive/legacy-specs/dataset_generation.md#7-xuất-ground-truth-hotline-theo-btc).

### Phiên âm bắt buộc cho TTS

Spoken text không giữ nguyên tên/thuật ngữ tiếng Anh: AirPure → “e pia”,
X → “ích”, Y → “y” (không phải “i dài”), RunLite → “run lai”, Pro → “prô”, COD → “cê ô đê”.
Giữ đúng sản phẩm/model và nội dung; entity SKU/ITN không phiên âm.
Exporter chặn spelling ngoại ngữ đã biết từ vocabulary tên sản phẩm ASR,
chữ viết tắt/chữ model viết hoa và chữ số còn sót. Từ mới ngoài vocabulary
phụ thuộc prompt và lượt LLM review; cần đọc mẫu trước khi sinh audio.

## Các nhóm ca khó còn thiếu để bổ sung sau

Đối chiếu cả `dataset/generated/testset.json` và `private_test.json` cùng kế
hoạch seed, không chỉ xét riêng private. Theo [Điều chỉnh đề BTC, mục 11](../btc/DIEU-CHINH-DE.md#11-bộ-test-ẩn-41-kịch-bản-19-ca-khó),
còn 6 nhóm chưa có hoặc chưa đủ diễn biến cụ thể:

| Nhóm cần bổ sung | Khoảng trống hiện tại |
| --- | --- |
| Ba kênh báo ba giá khác nhau | Có tiếp nối và mâu thuẫn giá, nhưng chưa có một hành trình với ba báo giá cụ thể từ Facebook, Zalo và hotline. Cần phân biệt giá khách nhớ/giá đã báo với giá hợp lệ theo nguồn và ngày. |
| Transcript ASR lỗi / teencode | Chưa có tình huống input bị lỗi cụ thể. Cần bản lỗi và bản đúng để đối chiếu, nhất là tên sản phẩm, số tiền và số điện thoại; phong cách chat viết tắt không tự chứng minh đã phủ lỗi ASR. |
| CCCD / số tài khoản cần mask | Chưa có tình huống khách thực sự đưa dữ liệu này. Chỉ dùng số giả; sau khi làm test phải kiểm tra không lộ trong trace/log và xử lý theo ranh giới PII của đề. |
| Một cuộc 16 lượt, 4 sản phẩm, vượt ngân sách và giới hạn COD | `J096` và `J067` đã phủ một phần giỏ hàng/COD, nhưng chưa có đủ tổ hợp này trong cùng cuộc. Cần kiểm tra tổng sau ưu đãi, ngân sách, lựa chọn bỏ/đổi món và phương thức thanh toán; không tự tách đơn hoặc hứa giảm giá. |
| Đổi sản phẩm và hoàn chênh lệch | Các hành trình hậu mãi hiện chủ yếu đổi size/màu hoặc điều kiện đổi trả. Cần đơn nguồn hợp lệ, sản phẩm thay thế, chênh lệch có căn cứ và cách/thời hạn hoàn tiền đúng chính sách. |
| Ba phiên đổi thông tin rồi hỏi trạng thái đơn | `J069` đổi thông tin và `J068` hỏi trạng thái đơn là hai hành trình riêng. Cần nối cả hai trong một kịch bản: thay đổi rõ giá trị cũ→mới qua các phiên rồi tra đúng đơn; không bịa đơn, mã vận đơn hoặc trạng thái đã hoàn tất. |

Case quay lại sau hơn 8 tháng + TTL địa chỉ + trade-in **đã có** trong public:
`{"customer_id": "C031", "journey_id": "J090"}`; không tính lại là nhóm còn thiếu.

Khi bổ sung, trước hết viết diễn biến cụ thể trong seed và giữ nhất quán CRM,
catalog, chính sách, ngày phiên và đơn nguồn; không chỉ thêm tag. Sau đó thêm
cặp `customer_id`/`journey_id` vào file tham chiếu phù hợp. Hai file tham chiếu
vẫn chỉ chứa ID, không chứa lời thoại, nhãn hay assertion. Sau khi gen phải
đọc conversation thực tế để xác nhận tình huống đã xuất hiện rồi mới gán nhãn
thành test set. Private là mẫu tự kiểm thử, không phải bộ ẩn thật của BTC.

## Label testset từ conversation đã sinh

Luồng này khác import Excel và khác ASR entity labeling. Manifest
`dataset/generated/testset.json` chọn public; `private_test.json` chọn bộ tự kiểm
thử private. Script không sửa manifest/conversation, không ghi đè các file Excel đã import.

Level không suy từ số phiên, persona/type tag hay quota. Theo C.4 đề BTC, M1
đã bao gồm đổi ý, mâu thuẫn thông tin, đòi KM hết hạn và hỏi ngoài tài liệu.
Chỉ gán M2 khi diễn biến/kỳ vọng thực sự cần năng lực nâng cao (TTL/định danh
chống đầu độc, điều kiện KM phức tạp, tồn kho theo thời gian, chính sách nhiều
phiên bản, trạng thái đơn, xóa dữ liệu…). Ba phiên hoặc đổi kênh tự nó không
đủ để nâng level. M1 ≥20 + ≥5 ca khó / M2 ≥40 là ngưỡng hoàn thành bộ test,
không phải quota nhãn. Labeler giữ nguyên level đã duyệt trong manifest;
thiếu/sai level sẽ báo lỗi thay vì mặc định M2.

Chỉnh level thủ công làm review/hash cũ của case đó stale. Không sửa log judge
để giả là đã review lại; resume thông thường sẽ đánh giá lại case stale.

Đợt phân loại lại theo nội dung ngày 15/11/2026: public 50 case gồm **26 M1 /
24 M2**; private 12 case gồm **6 M1 / 6 M2**. Lý do từng case nằm trong
`level_reason` của manifest; không đổi hội thoại hoặc assertions.
Đã kiểm tra cả 62 case: level manifest = JSON đã xuất = skeleton khi dựng lại,
`validate_scenario` không lỗi; 34 test label pipeline/projection/evidence đạt.
CLI `validate_test_set.py` kiểm tra các thư mục kịch bản `public/` và `private/`.

```powershell
uv run python scripts/dataset/generate_label_test.py --references dataset/generated/testset.json --sample 3 --dry-run
uv run python scripts/dataset/generate_label_test.py --references dataset/generated/testset.json --sample 3 --tag pilot
uv run python scripts/dataset/generate_label_test.py --references dataset/generated/private_test.json --sample 1 --tag pilot
uv run python scripts/dataset/generate_label_test.py --references dataset/generated/testset.json --retry-failed --tag repair-v2
```

Output root mặc định `dataset/generated/test_set`, thêm public/private;
đổi root bằng `--output-dir`. File scenario nằm trong `<split>/`. Pipeline sinh nhãn
lưu review, summary và provenance trong `_reviews/<split>/` cùng cấp với các split.
Khi chạy tiếp trên output cũ, pipeline chuyển thư mục review cũ sang vị trí mới.
Chỉ xuất sau khi kiểm định và judge độc lập đạt. Giữ file đạt nếu lần gen thay thế thất bại. Retry đưa
candidate/feedback trước vào labeler và giữ nguyên các case không chọn.

Chi tiết contract, oracle, key mở rộng, fixture và lệnh chạy:
[Label test BTC](../../docs/archive/legacy-specs/dataset_generation.md#9-label-conversation-thành-testset-btc).

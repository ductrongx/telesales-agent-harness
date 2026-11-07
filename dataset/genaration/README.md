# Sinh dataset từ seed đã chuẩn bị

Luồng sinh hội thoại: JSONL seed → customer và sales diễn hội thoại → gán entity hotline
→ LLM judge chấm → lưu dataset và nhận xét. Chỉ có ba cấu hình model:
CUSTOMER, SALES, JUDGE. Judge cũng làm bước gán entity sau cuộc gọi.

## Các file Python

| File | Công dụng |
| --- | --- |
| generate_dataset.py | Chạy nhiều khách đồng thời, giữ thứ tự phiên của từng khách, hiển thị tiến độ, lưu output và review. |
| generation_progress.py | Màn hình Rich live: tiến độ Generated/Saved, trạng thái từng worker và sự kiện gần nhất; log thường khi redirect. |
| seed_data.py | Đọc seed và tạo context riêng cho customer, sales, judge. |
| prompts.py | Prompt chung để chỉnh dần chất lượng; tình huống cụ thể nằm trong seed. |
| llm.py | Đọc cấu hình .env, gọi API, thử sửa JSON khi sai định dạng. |
| entity_contract.py | Contract kiểu dữ liệu, vocabulary canonical và gom entity theo lượt thành format BTC. |
| schemas.py | Kiểm tra JSON, kiểu/nhãn entity, tính nhất quán transcript và aggregate; từ chối key chưa có contract. |
| convert_excel_to_jsonl.py | Đổi Excel thành JSONL, chỉ chạy khi Excel thay đổi. |


## Nạp bộ test scenario từ Excel

Đây là luồng import riêng, không phải pipeline JSONL seed → hội thoại và không
dùng LLM. Nguồn là [Google Sheet test_dataset](https://docs.google.com/spreadsheets/d/13I69MkmIsAgm4JVSLp4KKcS47fXepeeVncZ42iogg5E/edit).
Tải qua File → Download → Microsoft Excel hoặc
[export XLSX](https://docs.google.com/spreadsheets/d/13I69MkmIsAgm4JVSLp4KKcS47fXepeeVncZ42iogg5E/export?format=xlsx),
thay `dataset/genaration/input_data/test_dataset.xlsx`. Giữ hai tab `public` và
`private`; các tab backup không được loader đọc. Không dùng `dataset_seed.xlsx`
làm nguồn và không đưa credentials/token truy cập vào repo.

Tab `public` xuất thành `dataset/generated/test_set/public/`; tab `private` thành
`dataset/generated/test_set/private/`. Public là mặc định. Private chỉ được nạp
khi chọn rõ `--split private`; dữ liệu private hiện không hợp lệ. Lỗi private
được báo và không được tự bỏ qua hay tự xuất.

Chạy từ thư mục gốc:

    uv run python scripts/load_test_set.py --input dataset/genaration/input_data/test_dataset.xlsx --output-dir dataset/generated/test_set
    uv run python scripts/load_test_set.py --input dataset/genaration/input_data/test_dataset.xlsx --output-dir dataset/generated/test_set --split public
    uv run python scripts/validate_test_set.py --input-dir dataset/generated/test_set
    uv run python scripts/validate_test_set.py --input-dir dataset/generated/test_set --split public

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

Loader và validator thuộc ba file production `dataset/genaration/load_test_set.py`,
`scripts/load_test_set.py`, `scripts/validate_test_set.py`. Kiểm tra bao gồm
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

## Giới hạn pipeline sinh hội thoại

Không có observer, calculator nghiệp vụ, engine đặt hàng, sửa lời qua model phụ,
crosscheck, checkpoint hay snapshot. Mỗi phiên chấm một lần; điểm thấp vẫn được lưu
để xem lỗi và chỉnh prompt, không tự sinh lại cho đến khi được điểm cao.
Customer/sales diễn tình huống giả lập, có thể tiếp nhận yêu cầu theo nguồn;
không cần kết quả thao tác hệ thống thật. Không tự bịa tài khoản, mã hay thanh toán.

## Chạy từ thư mục gốc

Điền key và model trong .env theo .env.example. Nếu đã có JSONL thì bỏ qua converter.

    uv run python dataset/genaration/convert_excel_to_jsonl.py
    uv run python scripts/generate_dataset.py --dry-run --sample 3
    uv run python scripts/generate_dataset.py --sample 3 --output-dir dataset/generated_v2 --tag v2
    uv run python scripts/generate_dataset.py --sample-sessions 20 --shuffle-seed 42 --workers 4 --output-dir dataset/generated_v5 --tag v5-random20
    uv run python scripts/generate_dataset.py --full --workers 8 --tag full-v1

--sample lấy N khách đầu trong seed; --offset bỏ qua N khách đầu. Dùng --customer C001
(có thể lặp lại) để chọn khách, hoặc --full để chạy tất cả. --max-pairs mặc định 8
là giới hạn số cặp lời thoại. --shuffle-seed 42 trộn khách trước khi lấy mẫu,
cho phép lặp lại cùng nhóm mà không chỉ lấy các case đứng đầu Excel.
--sample-sessions đặt ngân sách số hội thoại thay vì số khách. Chọn trọn các phiên
của từng khách; khách không vừa ngân sách còn lại được bỏ qua, không cắt mất lịch
sử giữa các phiên. Vì giữ trọn hành trình nên kết quả có thể ít hơn ngân sách nếu
không có khách nào vừa phần còn lại. Kết hợp --shuffle-seed để lấy nhóm ngẫu nhiên
có thể tái lập; seed 42 với dữ liệu hiện tại chọn đúng 20 phiên của 8 khách.

--workers mặc định 8: mỗi worker sinh trọn một khách bằng các client riêng.
Các khách khác nhau chạy đồng thời, các phiên của cùng khách vẫn tuần tự và dùng
lịch sử thực của khách đó. Dùng --workers 1 để chạy tuần tự. Chỉ luồng chính ghi
conversation, ground_truth và judge log/summary khi một khách hoàn tất.
Terminal hiển thị một màn hình Rich live, tự cập nhật bốn lần mỗi giây:
- `Generated`: phiên đã sinh đủ lời thoại, entity và judge, tăng ngay khi phiên xong.
- `Saved`: phiên đã ghi đủ transcript, conversation và review, chỉ tăng sau khi lưu thành công.
- Bảng riêng từng worker/khách: session, bước customer/sales/entities/judge/closing clients và thời gian ở bước đó. Đồng hồ vẫn chạy khi API đang chờ.
- Số khách đang xếp hàng, đang xử lý, đã lưu và lỗi; các phiên vừa xong kèm số lượt và điểm judge nằm trong cùng màn hình. Lỗi được giữ trong log terminal, không bị mất khi các sự kiện mới đẩy ra khỏi danh sách gần nhất.
Hai thanh cùng đếm số phiên mới cần sinh của lần chạy. `Generated` có thể tăng
trong khi `Saved` còn bằng không vì vẫn lưu theo khách, không theo từng phiên.
Redirect output hoặc terminal không hỗ trợ tương tác thì dùng log từng bước và
tổng kết cuối, không phát mã ANSI hay spam theo mỗi nhịp đồng hồ.

Đã kiểm chứng 32 test entity/generator, gồm generated tăng trước khi phiên kế tiếp
xong nhưng saved chưa tăng, lưu đủ file trước khi báo saved, lỗi một phần và
Ctrl+C/resume. CLI smoke với backend giả lập có delay, hai worker và output tạm
đã quan sát cả hai thanh, đồng hồ chờ và bảng worker ở terminal rộng 80 cột.
Không dùng API thật hoặc sửa dataset đang chạy cho kiểm tra hiển thị này.
Khách lỗi vẫn được báo riêng và các khách khác tiếp tục; lệnh trả exit code 1
nếu có lỗi, không tự sinh lại để nâng điểm. Nếu API lỗi ở phiên sau, các phiên đã
hoàn tất của khách vẫn được lưu để chạy tiếp; lỗi đóng client cũng không làm mất
dữ liệu đã gen xong. Client được đóng khi xong từng khách và khi chấm lại.

Sales báo done chỉ đề xuất khép thoại; customer còn một lượt để hỏi thêm hoặc
xác nhận kết thúc. Vòng dừng khi customer báo done, sau lời khép của sales,
hoặc chạm giới hạn. Lý do dừng được ghi trong review, không phải kết quả mua hàng.
Hotline được truyền ngân sách text mềm theo thời lượng seed và lượng lời đã nói.
Hệ số 240 từ phân cách bằng khoảng trắng/phút chỉ là heuristic trong
generate_dataset.py, cần hiệu chỉnh khi có TTS thật. Nó giúp model diễn đạt gọn,
không cắt text hay ép dừng cuộc trao đổi khi vượt ngân sách.

Khách đã có đủ các phiên được bỏ qua; khách có dữ liệu một phần chỉ sinh các phiên
còn thiếu và dùng transcript đã lưu làm lịch sử. --overwrite sinh lại toàn bộ các
phiên của khách được chọn. Kết quả được lưu sau mỗi khách. Ctrl+C dừng lượt gọi mới,
hủy khách còn trong hàng chờ và đợi request đang chạy kết thúc; các phiên đã hoàn
tất của khách đang chạy được lưu, giữ nguyên dữ liệu cũ. Thoát với mã 130 và thông
báo số phiên đã lưu; chạy lại cùng lệnh để tiếp tục phần thiếu. Chỉ Saved to ...
là thông báo chạy hoàn tất bình thường; KeyboardInterrupt của bản cũ không chứng
minh dữ liệu đã được ghi dù bar Generating đã 100%.

Bản sửa tiến độ/ngắt ban đầu đã qua 21 test offline, gồm chạy mô phỏng toàn bộ 50 khách /
120 phiên với 8 worker, chờ đóng client trước khi cộng tiến độ, ghi dữ liệu trước
100%, lưu phiên hoàn tất khi ngắt và chạy tiếp bằng lịch sử đã lưu. Chưa chạy lại
API tại thời điểm đó. Lượt kiểm tra API mới được ghi ở cuối tài liệu. Trạng thái
pending/closing clients giúp xác định bước đang
chờ; riêng traceback KeyboardInterrupt không đủ để kết luận nguyên nhân worker
chưa kết thúc.

## Đọc judge và chỉnh prompt

Customer và judge nhận cùng `communication_profile`: các trường phong cách CRM
là mặc định, giá trị không rỗng trong `customer_constraints.communication` của
phiên ghi đè mặc định. Giữ cả mô tả/trường phong cách mới trong seed; không giới
hạn vào một tập nhãn cố định hay biến tình huống riêng thành quy tắc trong code.
Persona định hướng thái độ và động cơ, profile định hướng cách diễn đạt.

Chat dùng `writing_style`, `typo_frequency`, `formality_level`; hotline dùng
`speaking_style` và lời thực sự được phát âm. Prompt phân biệt viết tắt với lỗi
gõ, gọn với giải thích kỹ, và trang trọng với thân mật. Không buộc mỗi câu phải
có lỗi/từ đệm, không làm sai số tiền, điện thoại, địa chỉ hay mã để tạo nhiễu.
Validator chỉ bỏ khoảng trắng ở hai đầu, giữ xuống dòng, dấu câu và cách viết
bên trong. Phản hồi hotline có kiểm tra không còn chữ số, dùng lần thử sửa JSON
sẵn có để yêu cầu đọc thành lời và giữ đúng giá trị; chat vẫn được dùng chữ số.
Judge đối chiếu phong cách trên toàn phiên và xét lặp ở cả hai vai.

Seed hiện tại có 30 phiên typo none, 60 low và 30 medium; không có high. Vì vậy
không kỳ vọng toàn bộ chat có nhiều lỗi. 81/120 phiên là hotline, nên không dùng
lỗi gõ chat làm tiêu chuẩn độ tự nhiên cho phần này. Thay prompt chỉ ảnh hưởng
lần sinh mới; dữ liệu đã lưu được bỏ qua nếu không chọn thư mục mới/--overwrite.

1. Sinh một nhóm nhỏ vào thư mục output riêng.
2. Đọc judge_reviews.jsonl: score, summary và issues có dẫn chứng/hướng chỉnh.
3. Sửa quy tắc chung trong prompts.py cho loại lỗi lặp lại; không nhét đáp án riêng
   của sản phẩm, khách hoặc một cuộc hội thoại vào prompt.
4. Sinh lại cùng nhóm seed ở thư mục mới để so sánh; dùng --tag đặt tên lần chỉnh.
5. Thử thêm nhóm khác về persona, ngành hàng, kênh và tình huống trước khi chạy full.

Ví dụ giữ nhóm cũ để đối chiếu, rồi thử nhóm khác mà không sửa prompt theo từng case:

    uv run python scripts/generate_dataset.py --sample 3 --output-dir dataset/generated_v3 --tag v3
    uv run python scripts/generate_dataset.py --sample 8 --shuffle-seed 42 --output-dir dataset/generated_v3_extra --tag v3-extra

Nếu thay prompt judge, chấm cả bản cũ và bản mới bằng cùng rubric trước khi so
điểm; điểm cao hơn từ hai rubric khác nhau chưa chứng minh dataset tốt hơn.
Đọc trích đoạn/lượt trước khi tin issue. done chỉ là kết thúc liên hệ, không
đồng nghĩa phải mua. Thời lượng audio trong seed chỉ định hướng độ dài transcript;
thời lượng thật cần đo sau TTS.

Chỉ chấm lại dữ liệu đã có, dùng seed và prompt judge hiện tại:

    uv run python scripts/generate_dataset.py --customer C001 --review-existing --output-dir dataset/generated --tag judge-v2

Lệnh này thêm nhận xét vào log và cập nhật summary, giữ nguyên hội thoại/entity.
Summary dùng điểm mới nhất của mỗi session; --min-score mặc định 4 chỉ để phân loại.
Điểm judge là nhận xét của model, cần xem dẫn chứng khi quyết định điều chỉnh prompt.

## Output

- conversations/<customer_id>.json: chat có turns; hotline có đường dẫn WAV dự kiến.
- asr/ground_truth.json: lời hotline và entity để làm TTS/ASR; chưa tạo WAV.
- judge_reviews.jsonl: lịch sử nhận xét, tag và stop_reason của các phiên mới.
- judge_summary.json: điểm trung bình, phiên dưới ngưỡng và phiên chưa được chấm.

### Contract entity và hội thoại

- Entity có bằng chứng trong lời nói của từng lượt; các lượt trước chỉ giúp hiểu tham chiếu/ngữ nghĩa. Extractor nhận `product_identity` gồm SKU, tên và alias, không nhận giá, tồn kho hay chính sách để điền vào nhãn.
- Tên nói tắt có thể resolve về SKU khi đủ rõ. Không tự tạo mã, thêm giá/tồn kho chưa nói hoặc thêm hậu tố variant từ catalog; size/màu được ghi riêng.
- `entity_contract.py` định nghĩa tập field mở rộng có kiểu: tiền là integer VND, số lượng/ngày/tháng là integer, diện tích là số dương, trạng thái boolean, định danh/ngày là chuỗi chuẩn. Thêm field bằng cách bổ sung contract và quy tắc extract, không cho model tự sáng tạo key.
- `blocker`, `payment`, `color`, `promo_condition` dùng vocabulary canonical. Các cách nói về hỏi chồng đều dùng `can hoi chong`; không lưu câu mô tả làm nhãn. `promo_gift` là tên quà được nói như `màng lọc`, không phải mã quà; số lượng quà dùng `promo_gift_quantity` nếu được nói.
- `blocker` chỉ là trở ngại đang được khách nêu ở lượt C, không phải intent, chủ đề hay kết quả phiên. `doi size` không thuộc vocabulary blocker. Hỏi hạn đổi, size còn hàng hoặc phí đổi không tự tạo blocker. Không gán lại trên lời nhắc của agent hay kéo sang lượt khách sau nếu không có bằng chứng mới; không bắt buộc nằm cuối phiên. Schema chặn blocker trên lượt A, extractor yêu cầu sửa nhãn thay vì âm thầm xóa.
- Model chỉ trả entity từng lượt. Python gom giá trị không trùng theo thứ tự nhắc: một giá trị giữ scalar, nhiều giá trị dùng list và khai báo `entities_multi`. Aggregate không phải trạng thái cuối phiên. Nhiều giá trị cùng field trong một lượt dùng list; chấm từng lượt cần dự đoán khớp toàn bộ list.
- Hotline thường một hoặc hai câu ngắn, khoảng 15–40 từ phân cách bằng khoảng trắng cho lượt thông thường; đây là hướng dẫn mềm, không có hard word cap. Được dùng tên gọi quen/tên rút gọn rõ nghĩa, không bắt khách đọc SKU. Không đọc mọi chính sách hoặc nhắc lại toàn bộ đơn mỗi lượt. Thời lượng seed không phải chỉ tiêu phải nói cho đủ.
- Judge chấm tính tự nhiên, đúng persona, tiến triển, entity thiếu/sai và canonical contract; không chấp nhận sai kiểu chỉ vì tương đương về nghĩa. Judge nhận quy tắc nội dung riêng, không áp format phản hồi của extractor cho aggregate do Python tạo. Điểm thấp vẫn được lưu, không tự gen lặp để nâng điểm.

Kiểm tra trực tiếp mẫu BTC:

    uv run python scripts/validate_dataset.py --ground-truth dataset/btc/asr/ground_truth.json

Sau khi đổi contract, không resume dữ liệu cũ không tương thích. Output cũ trong `dataset/generated/` đã được xóa trong lần cutover này; seed và `dataset/btc/` giữ nguyên. Chạy pilot rồi dùng `--full --output-dir dataset/generated` để sinh tiếp các khách còn thiếu bằng cùng contract.


Có thể kiểm tra cấu trúc JSON bằng scripts/validate_dataset.py --output-dir <dir>.
Đây là kiểm tra hình dạng dữ liệu; chất lượng nội dung do judge và người đọc đánh giá.

### Kiểm chứng cutover contract

Đã chạy 30 test entity/generator và validator trên cả bốn mẫu BTC. Smoke bằng LLM
thật xác nhận yêu cầu đổi size/hỏi phí không tạo blocker; trở ngại hỏi chồng vẫn
được nhận diện, không lan sang agent hoặc câu hỏi tiếp theo.

Đã xóa và gen lại C001/C021 bằng tag `blocker-evidence-v2`: sáu phiên (bốn hotline,
hai chat), toàn bộ output qua validator. Summary đạt sáu trên sáu phiên ở ngưỡng
4, trung bình 4,17/5. S021-1 không còn blocker giả ở yêu cầu đổi size; blocker
hiện chỉ xuất hiện ở hai lượt khách tự nói cần hỏi chồng trong S001-1.

Customer API từng trả nội dung chỉ gồm khoảng trắng dù finish_reason là stop,
làm JSON repair hết lượt. Đã resume phiên thiếu bằng cùng generator, không nới
schema, đổi model hoặc thay bằng dữ liệu giả. Đây vẫn là pilot; điểm judge không
chứng minh mọi nhãn đều đúng hoặc ASR đạt chất lượng. Không tự sửa nhãn theo đáp
án BTC hoặc lặp gen vì điểm thấp.


## Kết quả đọc generated_v2

9 phiên của 3 khách: judge trung bình 3,89/5, 7 phiên đạt ngưỡng 4.
Cả 3 khách cùng nhóm hỏi người nhà và cùng ngành máy lọc không khí, nên mẫu này
chưa đủ để kết luận chất lượng ở tình huống/nhóm sản phẩm khác.

| Phiên | Điểm cũ | Đối chiếu lời thoại |
| --- | --- | --- |
| S001-1 | 4 | Trả lời đúng nhưng phần khép thoại thiếu ghi nhận khách hẹn lại. |
| S001-2 | 5 | Có câu trả lời và lời khép hợp lý. |
| S001-3 | 2 | 16 lượt lặp giới hạn thao tác; không tiến tới tiếp nhận rõ hoặc hẹn xử lý. |
| S002-1 | 3 | Dừng sau câu trả lời; issue của judge trích câu ở idx 2 thành idx 4 và dùng kết quả dự kiến làm tiêu chí. |
| S002-2 | 4 | Kết thúc ngắn, thiếu ghi nhận khách còn cân nhắc. |
| S002-3 | 4 | Khách gán địa chỉ cụ thể thành ký ức phiên trước dù lịch sử chưa có; cần phân biệt CRM với lời đã nói. |
| S003-1 | 4 | Có thông tin hữu ích nhưng dài và thiếu khép thoại; còn chữ số trong mã kỹ thuật ở idx 2. |
| S003-2 | 5 | Trả lời phù hợp, giới hạn giữ giá được nói rõ. |
| S003-3 | 4 | Hẹn lại vì chưa phù hợp là hợp lý; issue coi sales_done sai vì chưa tạo đơn là chấm sai. |

Ngoài issue judge: phone ở S003-3 idx 3 mất số không đầu; min_free_ship_vnd ở
idx 2/4 gán 0 dù chỉ nói miễn phí đơn này, không nói ngưỡng. Entity vẫn dùng
dictionary linh hoạt; điều cần chỉnh là cách trích bằng chứng và giữ ngữ nghĩa.
Hai phiên còn chữ số ở mã kỹ thuật là S002-1 idx 2 và S003-1 idx 2.
Các hotline dài 104–1.453 từ phân cách bằng khoảng trắng dù seed đều định hướng
1,1 phút; đây là thống kê text, chưa phải đo thời lượng audio.

Điều chỉnh dùng quy tắc chung: khách quyết định khép liên hệ, phản hồi có bước
tiếp theo trong mô phỏng, phân biệt CRM với ký ức, diễn đạt gọn theo thời lượng,
entity có bằng chứng và judge đối chiếu đúng lượt. Không đặt giá, SKU, người,
ngày hay kết quả riêng của các phiên này trong prompt.

## Chạy thử generated_v3 qua API

Đã sinh và đọc đủ 13 phiên: 9 phiên của nhóm ban đầu, thêm 3 phiên đổi trả và
1 phiên hỏi hàng hết. Model: customer dùng DeepSeek, sales/judge dùng OpenAI
theo cấu hình được duyệt. Không có khách lỗi API; v2 được giữ nguyên.

| Nhóm | Số phiên | Điểm trung bình | Đạt ngưỡng 4 |
| --- | --- | --- | --- |
| Nhóm ban đầu | 9 | 4,44 | 8/9 |
| Đổi trả | 3 | 4,67 | 3/3 |
| Hết hàng | 1 | 4,00 | 1/1 |
| Tổng | 13 | 4,46 | 12/13 |

Cả 13 phiên đều dừng bằng customer_done; không phiên nào chạm giới hạn lượt.
Phiên từng lặp 16 lượt còn 8 lượt, đã thống nhất phương án tiếp theo. Cả 9
hotline không còn chữ số trong text. Tuy vậy, lời thoại chưa ngắn đều; một số
lượt còn nhắc lại cả yêu cầu hoặc suy nhãn ngưỡng miễn phí từ việc đơn được miễn phí.
Điểm judge chỉ là một tín hiệu; rubric đã thay đổi nên không so điểm thẳng với v2.

Các điểm sửa chung sau khi đọc v3:

- Catalog tóm tắt bổ sung giá và stock của tất cả sản phẩm; giữ chi tiết biến thể
  cho nhóm SKU liên quan. Sales không còn phải đoán giá khi khách chuyển phương án
  hoặc tên có chữ số được viết thành lời đọc.
- CRM truyền số điện thoại cho mọi kênh, để chat vẫn có dữ kiện liên hệ đã lưu.
- Sales nhận customer_finished để khép ngắn, giữ nhất quán bước hỗ trợ mà nguồn
  cho phép trong mô phỏng, và không nhắc nội tình prompt/dữ liệu được cấp.
- Diễn đạt lại điều kiện giữ đúng cận/ngày hiệu lực; entity thiếu bằng chứng
  thì bỏ khóa, không lấy 0 làm mặc định hoặc diễn giải thành ngữ thành đại lượng.
- Ngân sách text mềm giúp giảm chủ đề phụ và phần lặp, vẫn trả lời câu hỏi cần thiết.

V3 là kết quả trước các chỉnh sửa cuối kể trên và được giữ nguyên để đối chiếu.
Code sau các chỉnh sửa cuối đã qua 15 test offline. Lần chạy v4 dưới đây thử
các chỉnh sửa đó trên nhóm cũ và nhóm seed mới; vẫn chỉ có 6 file Python generation.

## Chạy thử generated_v4: 10 phiên

Lệnh đã chạy bằng cấu hình API được duyệt:

    .venv/Scripts/python.exe -u scripts/generate_dataset.py --customer C003 --customer C016 --customer C031 --customer C049 --customer C050 --output-dir dataset/generated_v4 --tag v4

5 khách, 10 phiên: 5 hotline, 3 Facebook, 2 Zalo; gồm hỏi mua, đổi size, khách cũ,
hết hàng và mua nhiều món. Không khách nào lỗi API. Validator xác nhận cấu trúc
hợp lệ cho đủ 10 phiên. Hash toàn bộ v2/v3 trước và sau chạy giống nhau.
Đợt này dùng code hiện tại, không sửa code hay sinh lại phiên để nâng điểm.

Judge trung bình **4,40/5**, **9/10** đạt ngưỡng 4; S016-3 đạt 3/5.
Cả 10 phiên dừng bằng customer_done, không chạm giới hạn lượt. Đây là điểm của
judge, không có nghĩa 9 phiên đã hết lỗi. Đã đọc đủ lời thoại và nhận xét cả 10 phiên.

| Phiên | Kênh | Điểm | Lượt | Nhận xét sau đối chiếu |
| --- | --- | --- | --- | --- |
| S003-1 | hotline | 4 | 8 | Đã báo được giá mẫu thay thế; entity idx 5 mang giá từ lượt trước dù khách không nói giá ở lượt này. |
| S003-2 | Zalo | 5 | 16 | Tư vấn có căn cứ nhưng khách nhắc lại cân nhắc/lõi lọc và lời khép nhiều lần; judge chưa bắt phần lặp. |
| S003-3 | hotline | 4 | 10 | Phone giữ số 0 đầu, ngưỡng miễn ship có căn cứ; nhiều lượt nhắc lại chờ tài khoản và chọn chuyển khoản. |
| S016-1 | hotline | 5 | 8 | Tiếp nhận đổi size và lấy tại nhà theo nguồn, không tự hứa ngày giao đôi mới. |
| S016-2 | hotline | 5 | 6 | Nối tiếp yêu cầu đúng; phân biệt lịch theo chính sách với lịch thực tế chưa xác minh. |
| S016-3 | Facebook | 3 | 10 | Mốc lấy hàng đã qua nhưng tiếp tục nhắc 1–2 ngày và chưa có bước xử lý mới. |
| S031-1 | Facebook | 5 | 16 | Xác minh điều kiện thu cũ và có thể đổi lựa chọn theo nhu cầu; dài, còn xác nhận/nhắc lại nhiều. |
| S031-2 | Zalo | 5 | 14 | Dài; idx 6 coi catalog stock 0 và inventory ngày 19/10 có 20 máy là mâu thuẫn, chưa ưu tiên mốc inventory mới. |
| S049-1 | Facebook | 4 | 12 | Nhận báo khi có hàng nhất quán; idx 8 gán độ ồn Panasonic sang Xiaomi. |
| S050-1 | hotline | 4 | 14 | Tổng tiền 10.935.000đ khớp các giá đã báo; sai hạn chương trình, còn lặp chờ thông tin thanh toán và suy entity phí. |

Các điểm đã cải thiện trên mẫu này:

- S003-1 báo được giá Xiaomi Smart 4 Lite, thay vì nói thiếu giá như v3.
- S049-1 đã nhận yêu cầu thông báo khi có hàng và giữ nhất quán ở lượt cuối.
- Cả 5 hotline không có chữ số trong text; phone ở S003-3 và S016-1 giữ số 0 đầu.
- Ngưỡng miễn ship trong C003 được nói rõ rồi mới gán nhãn, không mặc định 0.

Độ dài chưa đạt đều: 5 hotline có 385–915 từ phân cách bằng khoảng trắng,
trong khi target text mềm cho seed 1,1 phút là 264 từ. S003-1 giảm từ 872 từ
ở v3 xuống 530, nhưng S003-3 còn 915 so với 927 trước đó. Chưa có audio/TTS,
nên đây không phải phép đo thời lượng thật. Các chat dài nhất đạt hơn 2.000 từ.

Lỗi có dẫn chứng cần ưu tiên ở lần chỉnh tiếp, dùng quy tắc chung:

1. **Giảm lặp ở cả customer và sales.** Khách đã đồng ý bước tiếp theo thì khép
   một lần; không nhắc lại cả lựa chọn/trở ngại rồi hỏi thêm cùng nội dung. Judge
   cần đánh giá tiến triển và lặp dựa trên lời thoại, kể cả khi dữ kiện đúng.
2. **Làm rõ tiến độ ở seed cho tình huống nhiều phiên.** Nguồn hiện có chính sách
   lấy/đổi hàng nhưng thiếu trạng thái xử lý mới ở phiên sau, nên model lặp chưa
   xác minh. Có thể bổ sung neo tiến độ công khai của phiên khi chuẩn bị seed;
   không cần thêm engine tác nghiệp. Đã qua mốc hẹn phải thừa nhận trễ và thống
   nhất bước xử lý theo nguồn, không bắt đầu lại cùng khoảng chờ.
3. **Ưu tiên nguồn theo thời điểm.** Khi có inventory có ngày, dùng mốc gần nhất
   không sau ngày phiên; stock catalog là nền nếu chưa có mốc cập nhật. Không coi
   hai giá trị ở hai thời điểm là xung đột đồng thời. C031 có inventory 15/10 là 0,
   19/10 là 20; tại phiên 25/10 cần dùng mốc 19/10.
4. **Giữ thuộc tính và hiệu lực gắn đúng đối tượng.** SP-FAN-01 chỉ ghi 22 dB cho
   Panasonic; Xiaomi được ghi 22 W, không có độ ồn. AIR-2ND-50 hết hạn 04/11,
   nhưng S050-1 idx 14 nói hết hôm nay 22/10. Không chuyển thông số giữa các mẫu
   hoặc biến ngày còn hiệu lực thành ngày hết hạn.
5. **Entity bám từng lượt.** S003-1 idx 5 không nói giá nhưng có price_vnd;
   S050-1 idx 2/4 không nói phụ thu cồng kềnh nhưng có bulky_fee_vnd=0;
   idx 12 nói còn hiệu lực hôm nay nhưng entity lại đặt promo_expiry=22/10.
   Giữ dictionary linh hoạt, bỏ giá trị không được nói, không bổ sung từ nguồn
   hoặc lượt khác. Khoảng giao có cận trên vẫn được lấy cận trên như quy ước.

Các nhận xét này đề xuất cho lần chỉnh tiếp; chưa sửa prompt/code sau khi chạy v4.
Không đặt đáp án, khách, SKU, ngày hoặc mức giá riêng của các phiên vào prompt.

## Chạy thử generated_v5: tiến độ và 4 worker

Thêm thanh tqdm và ThreadPoolExecutor ngay trong generate_dataset.py; không thêm
module hay model. Mỗi worker dùng client riêng và chạy trọn một khách theo thứ
tự phiên; luồng chính ghi các file tổng hợp. Prompt và seed giữ nguyên so với v4.

    uv run python scripts/generate_dataset.py --sample-sessions 20 --shuffle-seed 42 --workers 4 --output-dir dataset/generated_v5 --tag v5-random20

Chọn ngẫu nhiên theo khách với seed 42, giữ toàn bộ hành trình; được đúng 20 phiên
của 8 khách. Thanh tiến độ đạt 20/20 (100%) sau **6 phút 55 giây**. Không có khách
lỗi API, exit code 0. Đây là thời gian của lần chạy này, chưa phải benchmark cùng
một nhóm seed với --workers 1 nên không kết luận hệ số tăng tốc.

| Khách | Nhóm tình huống | Phiên | Judge trung bình |
| --- | --- | --- | --- |
| C005 | Hỏi người nhà trước khi mua | 3 | 4,33 |
| C012 | So giá | 3 | 5,00 |
| C013 | So giá | 2 | 5,00 |
| C020 | Đổi size / hậu mãi | 3 | 4,00 |
| C024 | Hỏi nhiều chưa mua | 3 | 4,67 |
| C026 | Hỏi nhiều chưa mua | 2 | 4,50 |
| C027 | Liên hệ lại nhiều lần | 3 | 4,67 |
| C046 | Hỏi ngoài tài liệu | 1 | 4,00 |
| Tổng | | 20 | 4,55 |

11 phiên được 5/5, 9 phiên được 4/5; cả 20 đạt ngưỡng judge. Cả 20 kết thúc bằng
customer_done. Output gồm 15 hotline, 3 Zalo, 2 Facebook. Validator xác nhận
cấu trúc hợp lệ; kiểm tra tập session ID, thứ tự phiên, review và ASR khớp seed,
không thiếu/trùng phiên, không còn file tạm. Không hotline nào có chữ số trong
text. Hash toàn bộ v2/v3/v4 trước và sau chạy giống nhau.

18 test offline đã qua, gồm đồng thời hai worker thật bằng barrier, lịch sử riêng
của từng khách, chỉ luồng chính ghi file, đóng client, cập nhật tiến độ, giữ output
khách thành công khi khách khác lỗi, và chọn trọn hành trình theo ngân sách phiên.

Điểm judge không có nghĩa dữ liệu đã hết lỗi: các review vẫn nêu so sánh sản phẩm
thiếu căn cứ, lời hotline dài, entity suy trạng thái từ lượt khác, và hỗ trợ nhiều
phiên thiếu bước theo dõi rõ. Một số issue cần đọc lại vì judge có thể diễn giải
quy tắc quá chặt hoặc nhầm ví dụ persona với dữ kiện bắt buộc. Nhóm v5 khác v4,
nên không dùng chênh lệch điểm để khẳng định chất lượng prompt đã tăng.

## Kiểm tra phong cách và rà luồng ngày 01/10/2026

Đã làm rõ profile theo kênh trong prompt customer và judge, phân biệt viết tắt
với lỗi gõ, giữ xuống dòng/cách viết và giảm việc đọc lại động cơ từ seed.
Không thêm module/model/vòng sinh lại theo điểm judge. Bổ sung kiểm tra chữ số
trong phản hồi hotline bằng cơ chế thử sửa JSON đã có. Lỗi API giữa các phiên
hoặc lỗi đóng client không còn làm mất các phiên của khách đã hoàn thành.

26 test offline qua, gồm bảo toàn cách viết từ model tới sales/judge/history/file,
CRM fallback và override phong cách theo phiên, sửa chữ số riêng cho hotline,
lưu phần hoàn tất khi API/cleanup lỗi và chạy tiếp đúng lịch sử. Đã kiểm tra cả
120 phiên seed về profile, phân tách kế hoạch riêng, ngày nguồn, catalog, sản
phẩm trùng và thứ tự lịch sử của 50 khách; không phát hiện lỗi ở các mục này.

Lượt API `generated_style_v1` dùng đúng nhóm đã được duyệt C001/C002/C003/C016/C049:
13 phiên, 4 worker, 5 phút 49 giây, exit 0, cấu trúc hợp lệ, đủ review và không
còn file tạm. 9 hotline, 3 Facebook, 1 Zalo; judge trung bình 4,38, cả 13 đạt
ngưỡng 4. Lượt này phát hiện một chữ số còn nằm trong tên chuẩn kỹ thuật;
kiểm tra phản hồi hotline được bổ sung sau đó và đã kiểm thử offline. Giữ
nguyên file thử để đọc được lỗi này, không sửa transcript sau khi chấm.

Sau khi làm rõ lỗi gõ và việc nhắc lại động cơ, thử lại riêng 3 chat C001/C003/C016
vào `generated_style_v2`, dùng lịch sử hotline đã sinh ở v1, không gen lại voice.
Đây là nhóm kiểm tra chat, không phải một bộ hành trình đầy đủ. Điểm lần lượt
5/4/5, cấu trúc hợp lệ. Có lỗi gõ thật như "nhăn em", "tuôi", "chồg", "hiêu",
viết tắt và xuống dòng; các trường phong cách vẫn lấy từ seed.

| Phiên chat | Từ trong lời khách v1 | Từ trong lời khách v2 |
| --- | ---: | ---: |
| S001-2 | 331 | 231 |
| S003-2 | 679 | 932 |
| S016-3 | 226 | 565 |

Phong cách rõ hơn không đồng nghĩa mọi cuộc thoại gọn hơn. C003 vẫn lặp động cơ
và kể dài; judge mới chỉ ra cả phần lặp của khách và nhân viên. C016 tiếp tục
hỏi cách theo dõi/chuyển xử lý khi nguồn không có trạng thái, link hay liên hệ
đã xác minh, nên trao đổi dài hơn. Cần theo dõi các nhóm này ở lần chạy rộng:
chỉnh quy tắc chung từ lỗi lặp, bổ sung neo tiến độ/liên hệ thật sự có trong shop
khi chuẩn bị seed, không bịa dữ kiện để khép cho nhanh. Seed chỉ có bốn tổ hợp
phong cách và không có typo high, nên độ đa dạng vẫn bị giới hạn bởi dữ liệu đầu
vào. Không so điểm v1/v2 như benchmark vì rubric đã được chỉnh.

Nhóm ngẫu nhiên ban đầu không chạy được: bộ duyệt tự động từ chối gửi dữ liệu
của khách ngoài nhóm đã được xác nhận tới API. Các lượt API trên chỉ dùng nhóm
đã được duyệt; kiểm tra context offline vẫn bao phủ toàn bộ seed.

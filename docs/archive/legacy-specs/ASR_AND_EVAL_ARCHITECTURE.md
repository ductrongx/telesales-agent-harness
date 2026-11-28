# Kiến trúc ASR, xử lý text và đánh giá theo yêu cầu BTC

> **Đã triển khai upload offline có diarization local và pipeline text trước graph.** `/perception/audio` chạy Whisper → sherpa-onnx (mặc định CPU) hoặc pyannote.audio → word/speaker alignment → turns → PII/ITN → batch extraction/final guardrail. Model tải riêng vào `models/diarization/` qua `scripts/download_diarization_models.py`, không tải ngầm trong server. Agent run extract lượt hiện tại với tối đa 3 turn trước từ state. Upload/eval dùng cùng lõi, không chạy sales graph hoặc ghi memory. Realtime voice, clip-to-agent và import memory vẫn ngoài phạm vi.

## 1. Hiểu đúng trước: một file không phải một turn

**File audio đầy đủ là đơn vị benchmark; turn khách là đơn vị tương tác. Hai đơn vị này không cần trùng nhau.**

| Khái niệm | Nghĩa | Ví dụ |
|---|---|---|
| Session / call | Một lần liên hệ trọn vẹn | Cuộc gọi thứ nhất của chị Hoa |
| Full-call audio | Ghi âm toàn cuộc gọi, có thể có cả nhân viên và khách | `D01.wav` |
| Historical turn | Một lượt trong bản ghi cũ, gồm cả A và C | `turns[0]`: A chào; `turns[1]`: C nêu nhu cầu |
| Customer interaction turn | Một lượt khách gửi vào agent đang chạy | Khách nói ngân sách, agent phản hồi |
| ASR segment/chunk | Đoạn âm thanh/text phục vụ nhận dạng | Đoạn 5 giây; không mặc định là một người hay một lượt hoàn chỉnh |
| VAD | Phát hiện vùng có tiếng nói | Tách tiếng nói khỏi im lặng; không xác định ai đang nói |
| Diarization | Phân đoạn theo người nói | Speaker 0 / Speaker 1; vẫn cần ánh xạ ai là khách |

Một full-call audio chứa 10 lượt A/C vẫn chỉ là **một file** khi kiểm điều kiện ≥20 file của nhóm. Cắt một file thành 20 đoạn không biến nó thành 20 cuộc hội thoại độc lập.

**Kết luận vận hành:**

- Benchmark ASR: audio đầy đủ → transcript đầy đủ + entity quan sát được → chấm với nhãn chuẩn.
- Chat tương tác: mỗi tin nhắn khách → Perceive → harness → một phản hồi; lặp đến hết phiên.
- Audio từng lượt: mỗi clip lời khách → ASR → cùng đường text tương tác; không cần voice realtime để đạt M1.
- Import recording lịch sử: toàn cuộc gọi → transcript + thông tin có nguồn → kiểm tra → lưu episode/profile → Call Brief cho phiên sau; không tư vấn lại cuộc gọi cũ.
- Voice realtime M2: audio liên tục → xác định lượt khách → ASR → cùng harness chat → TTS; có điều phối lượt và ngắt lời.
- Không đưa nguyên bản ghi hai người thành một `HumanMessage`, rồi coi phản hồi cuối là đã mô phỏng cả cuộc gọi.

## 2. BTC thực sự yêu cầu gì?

### 2.1. Nguồn yêu cầu đã đối chiếu

| Nguồn | Phần áp dụng |
|---|---|
| [Đề PDF](../../SUDO%20CODE%202026%20-%20Đề%20Bài%20Dự%20Án%20Cuối%20Kì.pdf) | C.1: dữ liệu/ASR/text/extract/PII; C.2: harness/fallback; C.4 và A.5: metric; D: ASR local |
| [Điều chỉnh đề](../../../dataset/btc/DIEU-CHINH-DE.md) | §8: audio BTC + ≥20 file nhóm; §11: input ASR lỗi/teencode; §1: latency |
| [Giải đáp mentor](../../../dataset/btc/GIAI-DAP-MENTOR.md) | Team 10: metric agent chạy trên text, audio dùng đo ASR rồi đi cùng pipeline; Team 5: từng lượt, UI, latency |
| [README BTC](../../../dataset/btc/README.md) | Bộ public/ẩn, định dạng xuất, evaluator chính thức |
| [Ground truth BTC](../../../dataset/btc/asr/ground_truth.json) | `normalization_rule`, `full_text`, `entities`, `turns`, định dạng hypotheses |
| [Evaluator BTC nguyên gốc](../../../evals/reference_eval.py) | `wer_cer()` và CLI thực sự đang làm gì |
| [Quy định latency](../../../evals/huong-dan-do-latency.md) | ASR offline đo riêng, không cộng vào TTFT chat |
| [Schema scenario](../../../dataset/btc/schemas/scenario_format.md), [schema trace](../../../dataset/btc/schemas/trace_log.schema.json) | Từng `customer_turns`, override `customer_turns_asr`, trace mỗi lượt |

Nếu mô tả dataset và code chấm không khớp, phải công khai khác biệt; không âm thầm sửa evaluator/đáp án để lấy điểm tốt. Chi tiết ở mục 9.

### 2.2. Phạm vi M1 và M2

**M1 bắt buộc:**

1. ASR tiếng Việt chạy local bằng model có sẵn; không cần train/fine-tune.
2. Chat text + xử lý file audio offline; không bắt buộc tổng đài hay voice realtime.
3. Chuẩn hóa tiền, SĐT, ngày hẹn; xử lý teencode/viết tắt/không dấu và code-switching.
4. Extract intent, sản phẩm, size/màu, giá đã báo, hẹn gọi lại, người quyết định, kết quả cuộc gọi. Giá đã báo phải phân biệt nguồn lời nói với giá authoritative từ tool.
5. WER/CER/Entity Accuracy trên audio BTC được phát **cộng ≥20 file của nhóm**. Quy mô dataset tổng thể vẫn ≥40 cuộc audio / ≥1 giờ và ≥120 transcript; hai điều kiện không thay thế nhau.
6. Che PII trước log/model ngoài; audio rác hay dữ kiện chưa chắc phải có fallback, không bịa số.
7. Cùng harness cho text và text sau ASR; giữ memory xuyên phiên và nguồn dữ kiện.

**M2:** diarization tự động, streaming/voice gần realtime và các phần nâng cao trong đề. Không biến diarization tự động thành điều kiện bắt buộc để benchmark full-call M1.

Gói local hiện có 4 ground-truth dialogue BTC D01–D04; README nói 8 dialogue còn lại giữ để chấm mù. Không tuyên bố đã đo cả 12 khi chưa có đủ audio.

### 2.3. Yêu cầu của đề và quyết định kiến trúc

PDF mục B.1–B.2 yêu cầu audio/text thành ngữ cảnh có cấu trúc, truy vấn được và duy trì bộ nhớ xuyên phiên. C.1 định nghĩa các tầng memory; C.2 cho phép M1 chạy chat text + file ghi âm offline. Vì vậy, xử lý offline không chỉ có ứng dụng benchmark: recording lịch sử có thể là nguồn để xây ngữ cảnh khách hàng.

Đề **không quy định endpoint upload phải tự chạy sales agent**, cũng không yêu cầu file benchmark ghi vào memory nghiệp vụ. Kiến trúc dùng **một pipeline xử lý file thực tế**, rồi đưa cùng kết quả sang ứng dụng hoặc scorer. Import recording vào memory là **tùy chọn mở rộng**, không phải luồng bắt buộc M1 hay API BTC đã quy định. Review/admission chỉ áp dụng nếu triển khai tùy chọn này.

## 3. Pipeline block đã triển khai: chat hoặc audio offline, ngoài graph

```mermaid
flowchart TD
    CHAT["Chat API / run_eval: text một lượt khách"] --> RT["Runtime: admission / context / mask_input"]
    RT --> BLOCK{"Pipeline block: source"}
    UP["Upload recording + recording_id / channel / call_date"] --> ASR["AudioPipeline: PyAV decode → Whisper small local"]
    ASR --> FIX["Bước 1: regex tên canonical; chưa ITN"]
    PAT["configs/asr_product_patterns.json; một regex / tên"] --> FIX
    FIX --> BLOCK
    BLOCK -->|chat| CN["normalize.py: NFC / khoảng trắng / teencode, giữ tokens"]
    BLOCK -->|audio| AN["audio_text.py: số đọc bằng lời / PII / ITN tiền / ngày theo call_date"]
    CN --> CORE["extract.py: cùng lõi LLM extraction + validation"]
    AN --> CORE
    CORE --> MODE{"Consumer"}
    MODE -->|chat| GRAPH["Runtime → sales graph như cũ"]
    MODE -->|audio| RESULT["AudioProcessingResult"]
    RESULT --> PUBLIC["response: transcript safe / normalized / perception / timing"]
    PUBLIC --> HTTP["API / UI: không raw PII"]
    RESULT --> LOCAL["hypothesis: text sau bước 1 + entities sau ITN, trusted-local"]
    LOCAL --> SCORE["Runner ASR: số / ngày / range / chữ cái trong mã về dạng đọc → scorer"]
```

`perception.pipeline.prepare_and_perceive` là block dispatch preparation theo nguồn, gọi cùng lõi extraction một lần. `run_pipeline` giữ contract chọn đúng current message/context cho chat. Runtime đã che PII chat; pipeline không tạo bộ nhận dạng PII mới cho chat. Audio dùng lại `PIIVault`, bổ sung nhận SĐT đọc bằng lời local trước LLM; không đi qua runtime chỉ để che PII.

ASR trả transcript/word timestamps; diarization trả khoảng speaker độc lập rồi căn chỉnh thành turn. Không đoán A/C theo thứ tự hoặc dùng ground truth để dựng turn. Audio preparation không mở rộng teencode như chat. Extraction dùng cùng schema typed-slot phẳng cho request LLM và validator: tên slot hữu hạn, tiền/count integer, flag boolean, size số dương hoặc mã clothing, PII token đúng loại. Giá/ngày/count phải dương; các phí tường minh có thể bằng 0. Output token budget tăng theo số turn thay vì cố định 2048 cho cả recording.

Context extraction khác theo nguồn: chat là lời khách cùng lịch sử đã xảy ra; audio là recording A/C với role chưa biết. Đây là cùng core và validator, nhưng instruction theo context: audio được ghi nhận giá đã nói, chat vẫn cấm đưa dữ kiện do agent/tool sinh vào customer facts.

Wire LLM trả envelope phẳng `intent/entities/uncertainties/draft_rejections` cho mỗi batch, không trả các row theo turn. Public/internal `PerceptionResult` vẫn chỉ có intent/entities/uncertainties. Evidence ưu tiên khớp literal; `perception/evidence.py` có thể khôi phục quote khác case/khoảng trắng/dấu câu hoặc dùng ITN local bằng token alignment source↔canonical. Số có dấu phân cách và PII token là đơn vị nguyên, không fuzzy sửa chữ, không cắt nửa số/date đã chuyển đổi và không nối evidence qua turn. Entity sau phục hồi luôn trích substring từ nguồn safe rồi qua validator. Quote không quy về nguồn được bị bỏ kèm index entity, không phát tán lỗi attribution sang mọi turn. Lỗi provider/JSON/envelope giữ recovery local, không ghi payload/exception raw.

Hybrid chạy code trước: fallback và các model sản phẩm literal rõ ràng tạo `deterministic_entities` có draft_id/evidence, gửi vào cùng một LLM call với transcript và catalog shortlist. Draft không phải đáp án chắc chắn: LLM bổ sung mọi slot thiếu, sửa phân loại theo ngữ cảnh, không bị yêu cầu bỏ phần cơ học. LLM có thể bác bỏ draft không được khẳng định/sai context qua draft_id, reason và quote nguồn chứa fact cùng context; ID/quote sai hoặc envelope hỏng không được xóa facts local. Model vẫn là `fast`.

Merge xét cùng mention/nguồn, không lấy giá trị cuối toàn recording: budget explicit có cue có thể sửa price sai; budget theo context từ model có thể thay draft price generic; size_old/new thay generic size cùng span; stock/SKU explicit xử lý xung đột cùng evidence. Các mention/turn riêng giữ độc lập, đồng thời khử trùng slot/kiểu/value. SKU lấy từ shortlist + context hoặc tên/model literal duy nhất trong catalog, không tự thêm variant từ brand trần; model nói rõ ở lượt sau vẫn được đưa vào draft dù LLM bỏ sót product_name. Các guard không đủ cơ sở phân xử vẫn phải giữ uncertainty thay vì hứa giải quyết mọi mâu thuẫn.

LLM cũng trích order_id và các slot định danh `*_ref` để hỗ trợ cách nói ngoài mẫu regex. Order ID phải có đủ ký tự literal trong evidence; SĐT chỉ là token `[[PHONE_n]]` đã tạo local, không gửi số raw cho model và không đoán chữ số thiếu. Đây không phải fuzzy lookup CRM/đơn hàng/SĐT mới: prompt không khôi phục được số chưa nhận dạng/token hóa an toàn.

Tên canonical do LLM nhận từ shortlist có thể backfill SKU ngay cả khi source bị đọc sai; vẫn kiểm nguồn, candidate name và không suy variant từ brand trần. Duration phải có số cùng đơn vị thời gian phù hợp trong evidence: bảo hành năm→tháng, đổi/giao tuần→ngày, giờ giao chia hết 24→ngày; không nhận warranty_months=1 từ câu “không bảo hành”. Contract tháng/ngày vẫn dương, nên GT warranty_months=0 là trường hợp cần công khai bất đồng contract, không được tự bịa một giá trị dương để vượt schema.

Eval cùng 20 ID: trước sửa pattern (`outputs/asr-rand20-final3-20261113/report.json`) entity accuracy 90,2% (37/41); sau sửa pattern + exact-name resolver (`outputs/asr-rand20-patterns-20261113/report.json`) đạt 100,0% (41/41), 20/20 audio hoàn tất, 0 lỗi ASR; WER 9,1%, CER 3,9%, model vẫn `fast`. Bốn SKU từng miss S008-2, S061-1, S026-2, S063-3 đều đạt trong lần chạy mới. 126 test liên quan pass, gồm đối chứng không sửa “máy phát điện”, số lõi khác và bare RunLite. Đây là regression set đã dùng để điều chỉnh, không phải holdout/private; bộ 20 mẫu không chứa hai case có nhãn order_id/phone, nên không dùng kết quả này để khẳng định chất lượng hai slot đó hoặc khả năng tổng quát hóa.

Sau sửa hybrid logic, chọn ngẫu nhiên 30 file rồi giữ nguyên 30 ID để xác minh hai guard cuối. Lần đầu đạt 75/89 (84,3%); phiên bản cuối tại `outputs/asr-rand30-hybridlogic-final-workers4-20261114/` đạt 76/89 (85,4%), 30/30 hoàn tất, 0 lỗi xử lý, WER 10,9%, CER 4,7%, wall time 675 giây với 4 worker và model fast. 14 file trùng bộ 50 trước đạt 34/45 → 37/45; không so trực tiếp hai tập khác nhau để khẳng định mức tăng toàn hệ thống. Quote mapping được dùng ở 12/30 file, còn 6/30 file có quote không quy về nguồn; không có model/JSON failure. SĐT S081-1 và size cũ/mới S065-1 đã đúng; còn 13 slot-case lỗi, gồm 4 SKU và GT warranty_months=0 bất đồng contract. Chi tiết, giới hạn scorer và paired comparison ở `analysis.md`/`analysis.json` cùng thư mục. Các bộ test tích hợp ban đầu 154 test pass; 60 test chịu ảnh hưởng pass sau guard cuối, không phải full-suite verification.

Guard cụm số sau diarization chuẩn hóa PHONE đầy đủ bằng parser/vault chung trước khi xét fragment: dạng số nhóm gạch nối/dấu chấm, +84/0084 và đọc từng chữ số không bị đổi thành PRIVATE chỉ vì có 3 nhóm. Fragment thiếu chữ số vẫn PRIVATE, không nối qua speaker turns; số group tiền đầy đủ và phủ định sau tiền vẫn giữ cho ITN. Fallback bổ sung budget giới hạn có dấu phẩy, promo hết hạn ISO có cue, phí đổi miễn phí=0, quan hệ size cũ→mới, stock theo màu và chuyển khoản gần âm có context; không coi “đổi sai 7 ngày” là size=7. Tiền grouped sau “đơn từ/trên” chỉ hỗ trợ ngưỡng freeship khi có bằng chứng miễn phí giao/ship, không tự thêm magnitude cho `cao hơn 310` hay `4 triệu 890`.

Tổng hợp recording hoàn toàn bằng code: `prepare_recording` nối occurrences có source theo chronology; `perception/entities.py` khôi phục token đúng loại chỉ cho trusted-local hypothesis, rồi gom per-turn entities bằng stable type-sensitive deduplication. Không có LLM call tổng hợp recording, không ghi đè giá trị khác nhau bằng “giá trị cuối cùng”. Public perception/text vẫn giữ token; token sai loại, không tồn tại hoặc unresolved không trở thành trusted entity.

AudioPipeline trả hai projection từ cùng kết quả, không extract lại: `response` đã che PII dành cho HTTP/UI; `hypothesis` có raw transcript và entity đã resolve đúng loại (SĐT, địa chỉ, tên, email, social IDs; ID/bank chỉ qua slot typed tường minh), chỉ dùng local được cấp quyền. Không tự ghi file hay đọc reference. Voice realtime, import memory và các adapter tương tác audio bên dưới chỉ là thiết kế mở rộng.

### 3.1. Preparation theo nguồn và phần dùng chung

| Phạm vi | Trách nhiệm / ví dụ | Ràng buộc |
|---|---|---|
| Audio trước ASR | Kiểm codec, decode, sample rate; chia chunk nếu cần | Chia trước/trong ASR, không coi chunk là người nói hay turn |
| Text sau ASR — offline và voice | Ghép segment theo thời gian, loại overlap nếu có | Giữ offset và text nguồn; lượt đơn không cần bước ghép không liên quan |
| Text sau ASR — offline và voice | Sửa lỗi nhận dạng tên sản phẩm khi có bằng chứng | Không cưỡng ép thành SKU, bịa SĐT hoặc dùng ground truth |
| Text sau ASR — offline và voice | Nhận span số đọc bằng lời: “hai trăm bốn chín k” | Chuyển sang parser/ITN chung khi đủ rõ; không đoán phần thiếu |
| Chat gõ tay | Teencode / viết tắt: `sp`, `ko`, `dc`; hiểu không dấu và code-switching | Không thay mọi `k` thành “không”; không tự phục hồi dấu toàn văn |
| Chat gõ tay | Nhận ký hiệu số/đơn vị: `249k`, `5tr`, SĐT dạng digits | Dùng cùng parser canonical với nhánh audio; giữ chuỗi SĐT và số 0 đầu |
| Chung sau adapter nguồn | NFC, khoảng trắng, giữ raw/safe/canonical và mapping nguồn | Không xóa phủ định, điều kiện, SKU/token |
| Chung sau adapter nguồn | Parser/ITN tiền và SĐT → canonical entities | Không thay transcript spoken-form bằng toàn bộ bản digits để chấm WER |
| Chung sau adapter nguồn | Ngày tương đối + `call_date`; che PII cả source lẫn canonical | Không dùng ngày máy hoặc tự chọn giờ từ “chiều mai”; che trước log/model ngoài |
| Lõi Perceive dùng chung | Intent/entities + evidence/uncertainty theo context | Không tự biến entity thành xác nhận tạo đơn |

Chỉ sửa tên sản phẩm bằng `ProductNameCorrector` với `configs/asr_product_patterns.json`:
mỗi canonical name ánh xạ đúng một raw regex phát âm, không gồm external word-boundaries.
Regex biểu diễn biến thể phonetic/khoảng trắng ở cấp ký tự thay vì liệt kê cụm sai hoàn chỉnh.
Runtime không đọc catalog hay fuzzy-match; khớp toàn span có boundary, trên transcript gốc.
Chuỗi chữ số tường minh phải khớp target canonical khi source có chữ số; model không khớp
được giữ nguyên. Rules không dùng giá, ground truth, hay đáp án benchmark và không khôi phục
mọi lỗi ASR hoặc thông tin bị mất. ITN nghiệp vụ nằm sau nhánh text dùng để đo.

Pattern phát âm hỗ trợ lệch nguyên âm, khoảng trắng và gạch nối trong cả cụm Urban Classic. “A rô/arrow” chỉ chuẩn hóa thành RO khi có brand hoặc số lõi theo sau, không tự thêm Karofi; “chín/chính lõi” chỉ chuẩn hóa 9 lõi trong cụm brand Karofi đầy đủ, không đổi các số lõi khác. “Máy phát” chỉ được hiểu là máy hâm sữa Fatz khi cùng clause có cả cue bình sữa/loại bình và nhiệt/tự ngắt; cụm “máy phát điện” và ngữ cảnh thiếu bằng chứng giữ nguyên. Lookahead ngữ cảnh không bị nuốt vào span thay thế; regex vẫn chạy một lượt, không cascade. Những trường hợp còn mơ hồ tiếp tục qua shortlist + LLM.

### 3.2. Giữ bốn biểu diễn, đừng dùng một string cho mọi việc

| Biểu diễn | Mục đích | Quyền truy cập |
|---|---|---|
| Raw transcript | Giữ bằng chứng Whisper, debug và baseline | Local/trusted; không log công khai raw PII |
| Transcript sau sửa tên/mã | Nguồn text chấm WER/CER trước ITN; số/ngày/range được verbalize riêng | Local/trusted; không dùng reference để sửa |
| Cleaned/canonical view | ITN số và thời gian cho hệ thống, khác text chấm | Tokenize trước model ngoài |
| Structured entities | Số nguyên VND, SĐT dạng chuỗi/token, thời gian có độ chính xác rõ | Raw PII chỉ trong trusted boundary; model dùng refs |

Ví dụ khách nói “ngân sách dưới năm triệu”: value có thể là `5000000`, nhưng source vẫn chứa **“dưới”**. Không biến giới hạn đó thành khách chấp nhận giá 5 triệu.

**PII nói bằng chữ cũng là PII.** Regex chỉ nhận chữ số chưa đủ: local phải nhận span số điện thoại đọc bằng lời, chuẩn hóa trong vùng tin cậy rồi token hóa cả span gốc lẫn bản digits trước khi gọi model ngoài. Nếu chưa bảo đảm che được, không gửi nguyên câu chứa PII đó ra model ngoài.

`source_text` của Perceive phải là substring của **message nguồn đã token hóa**, không phải câu tự sửa trong cleaned view. Khi clean thay đổi câu, giữ span mapping; không dùng cleaned text thay bằng chứng gốc. Đây là contract hiện có, không phải schema mới.

### 3.3. Upload audio: file đầu vào gọi file nào?

Các path backend trong sơ đồ tính từ `src/ecommerce_callcenter_agent/`; path bắt đầu bằng `apps/` tính từ root repo. Mũi tên liền biểu diễn lời gọi/đường đi dữ liệu; nét đứt là helper hoặc consumer chưa triển khai nếu ghi rõ.

```mermaid
flowchart TD
    UI["apps/contact_center/audio.py<br/>render(): chọn file + metadata"] --> CLIENT["apps/contact_center/client.py<br/>ApiClient.audio(): POST multipart"]
    CLIENT --> API["api/audio.py<br/>post_audio(): /perception/audio"]
    API --> META["audio/contracts.py<br/>AudioMetadata.model_validate_json()"]
    META --> SERVICE["api/dependencies.py<br/>get_services(request).audio"]
    SERVICE --> PROCESS["audio/pipeline.py<br/>AudioPipeline.process(file.file, metadata)"]
    PROCESS --> THREAD["audio/pipeline.py<br/>_recognize(): worker thread"]
    THREAD --> ASR["audio/recognition.py<br/>LocalRecognizer.transcribe()"]
    ASR --> DECODE["PyAV: decode / resample 16 kHz<br/>WhisperModel.transcribe(): language vi"]
    DECODE --> RECOGNIZED["audio/recognition.py<br/>RecognitionResult: text / segments / timing"]
    RECOGNIZED --> FIX["audio/postprocess.py<br/>ProductNameCorrector: canonical-name regex patterns"]
    FIX --> BLOCK["perception/pipeline.py<br/>prepare_and_perceive(source=audio)<br/>Bước 2: bảo vệ PII / ITN / extraction"]
    BLOCK --> PROJECT["audio/pipeline.py<br/>Dựng response + hypothesis từ cùng extraction"]
    PROJECT --> RESULT["audio/contracts.py<br/>AudioProcessingResult"]
    RESULT --> SAFE["result.response: AudioResponse<br/>text / normalized_text / perception<br/>segments unknown / ASR metadata / timing"]
    SAFE --> HTTP["api/audio.py trả HTTP 200<br/>finally: đóng UploadFile"]
    HTTP --> DISPLAY["ApiClient.audio() validate response<br/>audio.py hiển thị các tab kết quả"]
    RESULT --> LOCAL["result.hypothesis: ASRHypothesis<br/>text sau bước 1 + entities canonical / phone đã resolve"]
    LOCAL --> SCORE["scripts/run_asr_eval.py<br/>Verbalize text trước ITN; entity exact-match"]
```

`api/services.py::open_services()` tạo một `LocalRecognizer` và `AudioPipeline`, gắn vào `Services.audio`; route lấy lại service này, không tạo model mỗi request. `LocalRecognizer` nạp weights lazy và serialize inference. `api/app.py::create_app()` đăng ký router/lifespan; `api/settings.py` cung cấp model/device/compute type và giới hạn.

Lỗi validate/decode/im lặng/timeout/extraction đi về HTTP error an toàn tại `api/audio.py`, không giả kết quả completed. Đường audio **không gọi `AgentRuntime.run()` hoặc `graph.ainvoke()`**. `response` không chứa raw hypothesis hay token map; chỉ caller Python của `AudioPipeline.process()` nhận cả hai projection.

### 3.4. Chat và run_eval: đi vào runtime rồi gọi block trước graph

```mermaid
flowchart TD
    MESSAGE["api/message.py<br/>post_message(): /agent/message"] --> RUN["agent/runtime.py<br/>AgentRuntime.run(AgentRequest)"]
    CHATAPI["api/chat.py<br/>send_message(): /conversations/.../messages"] --> CHAT["chat/service.py<br/>ChatService.send_message()"]
    CHAT -->|Lượt được giao cho AI| RUN
    EVAL["run_eval.py<br/>ScenarioRunner.run()"] --> TURN["evaluation/runner.py<br/>_run_turn(): AgentRequest từ customer text"]
    TURN --> RUN
    RUN --> ADMIT["agent/runtime.py + guardrails/input.py<br/>Admission / replay / owner / mask_input"]
    ADMIT --> PIPE["perception/pipeline.py<br/>run_pipeline(messages, turn_id, call_date)"]
    PIPE --> SELECT["Chọn đúng current HumanMessage<br/>và context không private"]
    SELECT --> BLOCK["perception/pipeline.py<br/>prepare_and_perceive(source=chat)<br/>Chi tiết block ở mục 3.5"]
    BLOCK --> RESULT["PerceptionResult trả về runtime<br/>turn.perception = kết quả đã validate"]
    RESULT --> GRAPH["agent/runtime.py<br/>self.graph.ainvoke(turn, ...)"]
    GRAPH --> RESPONSE["Runtime kiểm output / cập nhật memory được phép<br/>trả AgentResponse cho caller"]
    RESPONSE --> CONSUMER["API trả response / ChatService lưu tin<br/>hoặc evaluation/runner.py ghi trace"]
```

Sơ đồ là **lượt chat mới được phép chạy AI**; replay/owner conflict có thể kết thúc trước Perceive/graph. `perceive_only=True` gọi pipeline rồi trả `PerceptionResult`, không vào graph. `run_eval.py` bỏ qua HTTP/UI và ASR nhưng **không bỏ normalize/Perceive**, vì chúng nằm trong lời gọi runtime.

#### Chat Zalo/Facebook: normalize text gõ tay

`zalo_oa`, `chat_fanpage` và các kênh text khác đi qua cùng `normalize.py`; không nhân bản luật theo kênh. `channel` là metadata vận chuyển, không phải cách phân biệt text với audio.

| Tin nhắn | Canonical view |
|---|---|
| `shop còn sp ko? ib e giá bn nhé` | `shop còn sản phẩm không? nhắn tin em giá bao nhiêu nhé` |
| `e mún mua sp, ngan sach toi da 5trieu` | `em muốn mua sản phẩm, ngân sách tối đa 5 triệu` |
| `hỏi ck; thanh toán ck` | `hỏi chồng; thanh toán chuyển khoản` |

- Chỉ mở rộng viết tắt rõ nghĩa hoặc có cue: `k mua` → “không mua”, `giá 500k` → “giá 500 nghìn”; giữ `k`, `ck`, `bh`, `bn` đứng riêng và `TV 4K`. Không tự phục hồi dấu toàn câu.
- Giữ URL, handle/hashtag, inline code, token PII, mã có label và chuỗi model/SKU. Không sửa dấu của tên dạng `Bao Hanh` theo cụm từ nghiệp vụ.
- Runtime che PII **trước** normalize: nhận địa chỉ có label `dc:`, `đc:`, `đ/c:`, `dia chi:` và SĐT digits có nhiều khoảng trắng. `dc ko?` không bị hiểu thành địa chỉ. Raw PII không được đưa vào prompt.
- LLM vẫn thấy safe source và canonical view. Code tạo draft từ cả hai view; draft/quote canonical chỉ được nhận khi mapping local khôi phục được evidence nguồn. `source_text` cuối cùng là span trong tin nhắn safe ban đầu; số tiền/thời lượng vẫn phải khớp giá trị có đơn vị trong nguồn.
- Không thêm lượt gọi LLM để normalize. Adapter `source="audio"` không chạy từ điển chat; normalize này không triển khai transport voice realtime.

Regression: `tests/test_chat_normalize.py` kiểm phủ định, viết tắt mơ hồ, số tiền, mã/Unicode/PII và đường runtime của hai kênh; contract evidence được kiểm thêm trong `tests/test_perception.py`.

### 3.5. Bên trong pipeline block: source quyết định preparation, không quyết định graph

```mermaid
flowchart TD
    ENTRY["perception/pipeline.py<br/>prepare_and_perceive(text, source_id, call_date, source, context, vault)"] --> KIND{"source"}
    KIND -->|chat| CHAT["perception/normalize.py<br/>normalize(text): NFC / whitespace / teencode<br/>PII đã được runtime che trước đó"]
    KIND -->|audio| AUDIO["perception/audio_text.py<br/>prepare_audio_text(text, vault, call_date)"]
    AUDIO -.-> PII["guardrails/pii.py<br/>PIIVault.token / alias / redact<br/>Che số đọc bằng lời trước model"]
    AUDIO -.-> MONEY["perception/numbers.py<br/>normalize_money(): ITN có đơn vị rõ"]
    CHAT --> EXTRACT["perception/extract.py<br/>extract(source_text, canonical_text, context, ...)"]
    AUDIO --> EXTRACT
    EXTRACT -.-> PROMPT["prompts/perception.py<br/>PERCEPTION_PROMPT: chat<br/>RECORDING_PERCEPTION_PROMPT: audio"]
    EXTRACT --> LLM["llm/client.py<br/>LLMClient.acompletion(): extraction ngữ nghĩa"]
    LLM --> SCHEMA["agent/contracts.py<br/>PerceptionResult.model_validate_json()"]
    SCHEMA --> VALIDATE["perception/extract.py<br/>_unusable(): evidence / nguồn / kiểu / token<br/>Audio: kiểm giá trị tiền bằng numbers.money_values()"]
    VALIDATE --> PREPARED["perception/pipeline.py<br/>PreparedPerception: source_text / canonical_text / perception / vault"]
```

Block trả dữ liệu, **không tự gọi graph hoặc ghi file**. Chat caller lấy `.perception` để runtime tiếp tục; audio caller dùng cả safe views và vault nội bộ để dựng hai projection. `perception/perceive.py::perceive()` là entrypoint text trực tiếp cũng chuyển vào `prepare_and_perceive(source="chat")`; `run_pipeline()` không gọi nó thêm một lần, nên không có hai lượt extraction.


## 4. Các luồng xử lý chi tiết

### 4.1. Pipeline file dùng thật và điểm chấm benchmark A

```mermaid
flowchart TD
    F["Full audio A + C"] --> ASR["ASR local: cùng model / config với ứng dụng"]
    ASR --> ST["Transcript theo thời gian, ghép không trùng overlap"]
    ST --> ROLE["Role nếu có nguồn đáng tin; không bắt buộc diarization M1"]
    ROLE --> AP["Bước 1 chung: canonical-name regex patterns"]
    AP --> PP["Bước 2 hệ thống: PII / ITN tiền-SĐT / thời gian"]
    PP --> OBS["Cùng lõi Perceive / extraction: context recording A/C"]
    OBS --> RESULT["Kết quả chung: transcript + entities + segments / evidence nếu có"]
    RESULT --> APP["Ứng dụng dùng kết quả; import memory là tùy chọn"]
    RESULT --> HY["Adapter hypotheses.json; không extract lại"]
    AP --> NUM["Text trước ITN: số / ngày / range / chữ cái trong mã về dạng đọc"]
    NUM --> NORM["Normalize phép đo: lowercase / NFC / dấu câu / khoảng trắng"]
    NORM --> TEXT["Chấm WER / CER trên transcript"]
    HY --> ENTITY["Entities sau ITN từ lõi chung → chấm exact-match"]
    GT["Ground truth chỉ phía scorer; cùng policy transcript"] --> NORM
    GT --> ENTITY
```

Quy tắc:

1. Transcript benchmark chứa **cả A và C**, đúng thứ tự audio. Không chỉ lấy lời khách trong khi reference là cả cuộc gọi.
2. ASR có thể chạy cả file hoặc chia chunk để vừa tài nguyên; chunking không đòi diarization. Nếu chunk có overlap, loại phần trùng khi nối text và giữ timestamp theo toàn file.
3. Extractor của pipeline file đọc thông tin được nói ở cả hai vai. Nó không gọi `order.create`, không ghi profile khách, không kiểm giá hiện tại để sửa câu đã nghe. Quyền ghi memory nếu có nằm ở consumer import, không nằm trong predictor.
4. Kết quả chung được adapter xuất thành một hypothesis cho mỗi dialogue ID. WER/CER đọc transcript, Entity Accuracy đọc entities; không chấm summary thay transcript. Không cần sinh phản hồi sales để tính các metric này.
5. Ground truth, entity labels, `entities_multi` và đáp án scenario **không được truyền vào predictor**. Input cho predictor là audio + metadata được phép + từ điển/policy công khai đã đóng băng.
6. M1 có thể xuất chỉ `text` và `entities`; không tự bịa `turns`, speaker hay timestamps để trông như có diarization.
7. Benchmark phải giữ nguyên pipeline/config của đường ứng dụng đang được đánh giá; nếu extraction thực tế bỏ sót entity, điểm chấm phải phản ánh lỗi đó. Các biến thể raw/postprocessed ở mục 6.4 phải có nhãn cấu hình rõ ràng, không lấy điểm biến thể khác để đại diện pipeline đang chạy.

Benchmark chỉ trích giá **được nói trong audio** để so với nhãn chuẩn. Không gọi tool tra giá và không sửa transcript/entity theo catalog hiện tại. Kiểm tra giá bot được phép cam kết là trách nhiệm runtime/guardrail, không phải một bước chấm ASR.

### 4.2. Chế độ B — tương tác từng turn bằng text hoặc clip khách

```mermaid
flowchart TD
    OPEN["Mở session: customer / call_date / channel"] --> LOAD["Nạp lịch sử + Call Brief nếu khách quay lại"]
    LOAD --> INPUT["Nhận tin nhắn hoặc clip khách"]
    INPUT --> TYPE{"Loại đầu vào"}
    TYPE -->|Text| CHAT["Adapter chat: teencode / viết tắt / không dấu / code-switching / ký hiệu số"]
    TYPE -->|Clip| AUDIO["Kiểm file / decode / ASR local → text"]
    AUDIO --> AP["Adapter text ASR chung offline/voice: segment / sửa lỗi có bằng chứng / số đọc bằng lời"]
    CHAT --> PREP["Phần chung: NFC / khoảng trắng / parser tiền-SĐT / thời gian / PII"]
    AP --> PREP
    PREP --> PER["Runtime gọi cùng lõi Perceive một lần: context lượt khách"]
    PER --> ACT["Harness tiếp tục: plan → tools → quan sát → phản hồi"]
    ACT --> KEEP["Cập nhật Working / facts được phép ghi"]
    KEEP --> END{"Kết thúc cuộc gọi?"}
    END -->|Chưa| INPUT
    END -->|Rồi| CLOSE["Đóng episode / lưu summary và profile phù hợp"]
    CLOSE --> NEXT["Phiên mới cùng khách → nạp memory / Call Brief"]
```

1. Host tạo session, ngày nghiệp vụ, định danh hợp lệ; nạp Call Brief khi nhận diện khách trở lại, không chờ đủ recording.
2. Nhận một tin nhắn hoặc một clip lời khách. M1 có thể dùng nút “gửi/kết thúc lượt”; chưa cần VAD realtime.
3. Clip → ASR local → local preparation → cùng Perceive mà chat text sử dụng.
4. `runtime.run(AgentRequest)` xử lý đúng một lượt khách; chỉ thấy context đã xảy ra.
5. Tool nghiệp vụ và memory do runtime kiểm soát. Entity ASR chưa chắc không được tự thành số lượng/giá/địa chỉ đã xác nhận.
6. Phản hồi text; lượt tiếp theo có `turn_id` mới. Gửi lại cùng lượt giữ `turn_id` cũ và cùng payload để replay; nhận dạng lại ra text khác không được âm thầm thay payload của lượt đã commit.
7. Hết call mới đóng episode; call sau có session mới nhưng nhận lại cùng customer qua identity và memory.

**Không chạy `perceive()` lần thứ nhất ở audio adapter rồi `runtime.run()` trích lần thứ hai.** Adapter audio chỉ nhận dạng/preparation; runtime vẫn là chủ sở hữu một lần Perceive cho lượt tương tác. Nếu muốn truyền precomputed perception trong tương lai, phải thiết kế contract riêng; hiện chưa có.

ASR segment không tự là turn: hai vùng tiếng nói cách nhau ngắn có thể cùng một câu; một đoạn có thể chứa hai người nói. Chỉ dispatch khi xác định đây là lời khách cho một lượt hợp lệ.

### 4.3. Consumer C tùy chọn — nhập kết quả recording vào memory

Đây là **tùy chọn mở rộng, không phải yêu cầu bắt buộc BTC**: import/review hội thoại đã kết thúc, không phải agent tư vấn lại quá khứ. Chưa có API thực hiện trong repo. Consumer này nhận kết quả từ **chính pipeline file ở mục 4.1**, không dựng ASR/extractor riêng.

```mermaid
flowchart TD
    RESULT["Kết quả chung của pipeline file mục 4.1"] --> CHECK{"Đủ bằng chứng và đúng khách?"}
    META["Định danh khách / ngày cuộc gọi / nguồn"] --> CHECK
    CHECK -->|Chưa| REVIEW["Giữ bản nháp / yêu cầu review; chưa ghi profile"]
    REVIEW --> CHECK
    CHECK -->|Đủ| ADMIT["Memory admission: kiểm nguồn, thời gian, hòa giải mâu thuẫn"]
    ADMIT --> EP["Lưu cuộc gọi lịch sử đã đóng + episodic summary"]
    ADMIT --> PROF["Cập nhật profile: facts được phép; vô hiệu giá trị cũ phù hợp"]
    EP --> FUTURE["Khách liên hệ phiên mới → nhận diện → Call Brief"]
    PROF --> FUTURE
```

- Không chỉ lưu transcript: sau review/admission, episode/profile phù hợp phải truy vấn được để phiên sau tiếp nối. Đây là đường ghi memory, không phải đường tạo phản hồi sales.
- Dùng ngày cuộc gọi để hiểu “mai”, không dùng ngày upload. Recording cũ là một phiên lịch sử đã kết thúc, không mở lại thành Working session đang hoạt động.
- Extraction đọc A/C với nguồn và thứ tự thay đổi: “đen… thôi lấy trắng” không tạo hai màu hiện tại ngang nhau. Không dùng timestamp upload để coi facts cũ mới hơn thông tin khách vừa xác nhận.
- Lời nhân viên cũ là `recorded_agent_utterance`, không phải `ToolMessage` thành công của runtime hay lời khách. Giá đã báo được lưu như thông tin lịch sử, không tự trở thành giá còn hiệu lực.
- Không gọi `runtime.run()` cho từng đoạn như một lượt khách mới; không tạo đơn/lịch gọi lại chỉ vì câu lệnh xuất hiện trong recording. Admission chỉ có quyền ghi dữ liệu lịch sử/memory được phép.
- M1 có thể gắn role bằng kênh riêng, metadata đáng tin hoặc review thủ công; không bắt buộc diarization tự động. Re-upload cùng nguồn không được nhân đôi episode/facts; contract import cần định danh nguồn ổn định.
- Replay để thử agent là bài riêng: chỉ phát tuần tự lời khách, giữ phản hồi thật của agent mới, không chèn lời nhân viên cũ. Khách cố định có thể không còn phù hợp khi bot trả khác kịch bản; phải công bố hạn chế.

**Vai trò không được đoán bằng thứ tự chẵn/lẻ hoặc ai nói đầu tiên.** BTC D01 bắt đầu A nhưng dữ liệu nhóm có hội thoại bắt đầu C. VAD và giới tính giọng không chứng minh vai trò. Mono audio không có mapping thì giữ `unknown`, vẫn benchmark toàn transcript được, nhưng chưa tự ghi customer profile hay dispatch như lời khách.

TTS hiện sinh từng đoạn rồi ghép WAV, nhưng chưa xuất alignment manifest. Không lấy số ký tự chia đều tổng thời lượng để bịa timestamp. Đề xuất khi sinh audio sau này: lưu `dialogue_id`, sample rate, `idx`, speaker, start/end sample, audio checksum và nguồn role; ground-truth transcript/entities vẫn nằm ngoài input predictor. Nếu benchmark dùng ranh giới/role chuẩn do TTS/manual cung cấp, ghi rõ **oracle segmentation/role-assisted**, không gọi là diarization tự động.

### 4.4. Chế độ D — voice gần realtime M2

```mermaid
flowchart TD
    MIC["Audio liên tục từ kênh khách"] --> VAD["VAD / end-of-turn + ASR streaming hoặc theo đoạn"]
    VAD --> PART["Transcript tạm: chưa dispatch từng chunk"]
    PART --> FINAL["Chốt một lượt khách + turn_id"]
    FINAL --> RUN["Cùng lớp text mục 3: preparation → Perceive một lần → harness"]
    RUN --> TTS["TTS → phát audio cho khách"]
    TTS --> MIC
    MIC --> INTERRUPT["Khách ngắt lời: voice controller xử lý barge-in"]
    INTERRUPT --> STOP["Dừng phát; hủy / bỏ phản hồi lỗi thời nếu còn xử lý"]
    STOP --> VAD
```

Audio đầu vào là luồng liên tục, **không có sẵn turn hoàn chỉnh**. Lớp voice chịu trách nhiệm chốt lượt, quản lý partial/final transcript, phát TTS và điều phối ngắt lời. Partial transcript không tự cập nhật profile hay kích hoạt sales tools. Dừng phát/hủy phản hồi không đồng nghĩa hoàn tác tool đã thực thi; trạng thái nghiệp vụ vẫn do runtime quản lý.

Nếu đầu vào chỉ là kênh khách và lời bot do hệ thống tạo, vai trò đã biết theo kênh: không cần diarization để tách bot/khách, nhưng vẫn cần xử lý tiếng vọng và lượt nói. Audio trộn nhiều người là trường hợp khác, cần cơ chế phân vai phù hợp; VAD không thay được diarization.

Working memory cập nhật theo lượt để hỗ trợ bàn giao giữa cuộc gọi; facts đi qua admission, episodic summary được lưu khi đóng phiên. Voice có thể lưu recording rồi đưa qua nhánh C để bổ sung lịch sử, nhưng không ghi trùng episode/facts đã có từ runtime.

## 5. Contract tích hợp với code hiện tại

### 5.1. Phần đã có và phần cần bổ sung

| Thành phần | Hiện trạng từ code | Quyết định thiết kế |
|---|---|---|
| [Audio API](../../../src/ecommerce_callcenter_agent/api/audio.py) | Multipart `file` + metadata recording; trả `AudioResponse` PII-safe | Không gọi agent/tools/memory; filename không tạo path |
| [Audio service](../../../src/ecommerce_callcenter_agent/audio/pipeline.py) | Decode/ASR → sửa tên/mã → PII/ITN → core extraction → hai projection | Upload và runner dùng cùng correction/extraction; text WER lấy trước ITN |
| [Audio contracts](../../../src/ecommerce_callcenter_agent/audio/contracts.py) | `AudioMetadata`, `AudioResponse`, `AudioProcessingResult`, `ASRHypothesis` | Hypothesis text sau bước 1 + entities sau ITN chỉ trusted-local; API chỉ serialize response |
| [Runtime](../../../src/ecommerce_callcenter_agent/agent/runtime.py) | Mask input → pipeline block chat → graph; `perceive_only=True` vẫn độc lập | Giữ owner/replay và customer facts guardrail |
| [Perception pipeline](../../../src/ecommerce_callcenter_agent/perception/pipeline.py) | `run_pipeline` chọn current + 3 prior state turns; `prepare_recording` batch nhiều turn | Cùng core/guardrail, không double-extract và không coi recording là lượt khách |
| [Normalizers](../../../src/ecommerce_callcenter_agent/perception/audio_text.py) | Chat: `normalize.py`; audio: `audio_text.py` + `numbers.py` | Rule/parser local, giữ source evidence khác canonical view |
| [Extractor](../../../src/ecommerce_callcenter_agent/perception/extract.py) | Instruction theo context, cùng client/schema/validation | Chỉ recording được giữ giá/SKU/promo quan sát; không nới guard chat |
| [Runners](../../../scripts/run_asr_eval.py), [Agent runner](../../../run_eval.py) | ASR: text sau bước 1 → verbalize và chấm; Agent: trace qua runtime/chat, không chạy audio | Không đưa text ITN nghiệp vụ vào WER/CER; entity dùng extraction thật |

`perceive_only=True` hiện là extraction độc lập: không load lịch sử/checkpoint/memory, không identity/tools. Muốn đánh giá câu “mẫu đó” cần ngữ cảnh, gọi lõi Perceive với prefix context được kiểm soát; không giả định perceive-only hiện tự nhớ lượt trước.

### 5.2. Preparation theo nguồn, lõi Perceive và consumer dùng chung

Thiết kế mục tiêu có **hai adapter preparation theo nguồn**: text ASR (dùng chung offline/clip/voice) và chat gõ tay. Chúng dùng chung primitive khi phù hợp, không sao chép parser tiền/SĐT hay áp sửa lỗi ASR cho mọi tin nhắn chat. Sau adapter là phần clean nền, canonical parsing, thời gian, PII và **một lõi extraction/Perceive**. Input giữ source text, view đã xử lý, metadata nguồn/role/ngày và context theo chế độ; output giữ transcript nguồn, canonical view, intent/entities, evidence và uncertainty. Transcript WER không bị thay bằng bản ITN nghiệp vụ hay summary.

- **Context recording:** lời A/C và thứ tự thay đổi trong cuộc gọi; có thể tổng hợp occurrences và kết quả cuối. Adapter benchmark và ứng dụng dùng cùng kết quả này.
- **Context tương tác:** lượt khách vừa chốt và lịch sử đã xảy ra. Runtime gọi lõi một lần, sau đó mới plan/tools/reply. Không nhìn tương lai để hiểu lượt hiện tại.
- **Quyền sử dụng kết quả:** nhận diện được giá đã nói không có nghĩa được phép dùng làm giá hiện hành. Runtime chỉ nhận customer facts hợp lệ và dùng tool cho dữ kiện authoritative; consumer import tùy chọn phải qua review/admission.

**Contract hiện tại:** runtime vẫn dùng `PerceptionResult` và current `HumanMessage`. Block audio không gọi contract lượt khách của runtime; nó gọi cùng core với recording context và trả `AudioProcessingResult`. Các trường `price_vnd`, `price_quoted_vnd`, `promo_code`, `variant_sku` vẫn bị loại khỏi customer facts chat. Role audio giữ `unknown`; chưa xuất `turns[].idx` vì không có alignment historical-turn đáng tin.

Giữ occurrence nội bộ gồm giá trị, span, nguồn và vai trò nếu biết; export sang tên trường benchmark, ví dụ `phone` thay vì runtime `phone_ref`. Việc resolve phone token để chấm phải ở trusted local boundary, không gửi map vào prompt.

### 5.3. Metadata tối thiểu — đề xuất, chưa là public API schema

| Scope | Metadata |
|---|---|
| Audio asset | Asset ID/checksum, thời lượng đo thật, codec/sample rate, model ASR/revision, decode config |
| Observation | Transcript gốc, safe source text, cleaned view, correction/span map, uncertainties |
| Segment nếu có | Offset toàn file, role hoặc `unknown`, nguồn bằng chứng role |
| Interaction | Session ID, turn ID, channel, call_date; source asset/span do trusted host giữ |
| Evaluation | Dialogue IDs được chọn, normalizer/parser version, input/output hashes, model/config, expected/scored/failed coverage |

Không nhét metadata mới vào `AgentRequest` hiện tại vì schema forbid extra. Khi triển khai, sidecar do host quản lý hoặc mở contract có chủ đích; không lách qua message để model tự quyết owner/role.

## 6. WER và CER: test chính xác thế nào?

### 6.1. Reference và hypothesis

- **Reference:** transcript chuẩn tương ứng audio. Với TTS, phải nghe kiểm tra audio thực vì TTS có thể bỏ/đọc sai; script trước TTS chưa tự chứng minh lời trong WAV.
- **Hypothesis:** transcript thật do ASR và hậu xử lý tạo ra từ audio.
- Predictor không đọc reference. Scorer mới đọc cả hai sau khi prediction đã đóng băng.
- Số `text` đem chấm phải là transcript, không phải JSON intent hay bản tóm tắt.

Đo WER/CER trên **toàn audio A+C** theo `full_text`. Đo theo turn là phân tích bổ sung khi có alignment đáng tin; không cần tách turn để có WER/CER full-call.

### 6.2. Normalize để chấm khác normalize để hiểu nghiệp vụ

Evaluator BTC nguyên gốc thực hiện:

1. Lowercase.
2. Unicode NFC.
3. Thay ký tự không thuộc `\w` hoặc whitespace bằng khoảng trắng.
4. Gộp khoảng trắng; **không bỏ dấu tiếng Việt**.
5. WER: split theo whitespace. Đây là token cách trắng, không phải word segmentation tiếng Việt.
6. CER: bỏ khoảng trắng rồi so ký tự.

**Code BTC không tự ITN hoặc chuyển digits thành chữ**, dù mô tả yêu cầu đã nhắc chuẩn hóa số. `5 triệu` và `năm triệu` vẫn khác nếu truyền nguyên vào scorer.

Quyết định: giữ transcript spoken-form cho WER/CER; giữ số canonical riêng trong entities. Nếu ASR trả digits, dùng quy tắc biểu diễn số đã đóng băng, áp dụng nhất quán và công bố. Không sửa transcript tham chiếu gốc. Nếu cần một reference view đã chuyển biểu diễn, lưu nó như artifact dẫn xuất có version/hash, giữ bản gốc và chỉ rõ kết quả dùng view nào. Không tự tuyên bố số từ view mới là hoàn toàn giống chấm BTC nguyên gốc.

Cũng không sửa `e pia x` trong reference thành `AirPure X` tùy từng prediction. Tên riêng, số và alias cần cùng policy đã chốt; tuyệt đối không sửa reference theo đáp án model vừa trả.

### 6.3. Ví dụ tính bằng tay

```text
Reference:  chị mua năm cái
Hypothesis: chị mua năm gái
```

- WER: 4 token reference, 1 substitution `cái → gái`, không insertion/deletion → `1/4 × 100 = 25%`.
- CER: sau bỏ khoảng trắng, reference `chịmuanămcái` có 12 ký tự NFC, sai một ký tự `c → g` → `1/12 × 100 ≈ 8,3%`.

Công thức chung: `WER = (S + D + I) / N_words × 100`; CER tương tự trên ký tự không-space theo scorer BTC. Chèn nhiều từ có thể khiến WER vượt 100%; không clamp về 100.

Toàn bộ test: cộng edit distance rồi chia tổng số token/ký tự reference (**micro**), không lấy trung bình phần trăm mỗi file. Riêng `wer_clean`/`wer_noisy` trong scorer gốc là trung bình WER từng file đã làm tròn; ghi rõ khác cách gộp tổng.

### 6.4. Nên báo cả trước và sau hậu xử lý

Đề xuất hai export dùng cùng reference, cùng files:

- `raw`: transcript ASR chưa sửa lỗi ngữ nghĩa, vẫn áp dụng cùng policy biểu diễn số khi so sánh.
- `postprocessed`: transcript sau sửa lỗi bảo toàn lời nói; không tóm tắt, không xóa từ khó.

Không có yêu cầu BTC bắt buộc hai bộ WER riêng, nhưng bảng này chứng minh đóng góp của nhóm. Nếu hậu xử lý làm WER tăng mà entity tiền đúng hơn, báo cả hai thay vì giấu một phía.

## 7. Entity Accuracy: test chính xác thế nào?

### 7.1. Đây là phép đo end-to-end audio → entity

```text
Audio → ASR → sửa lỗi/ITN → speech entity extraction → entity dự đoán
                                                            ↓
                                 So exact-match với nhãn chuẩn
```

Không lấy entity từ catalog/CRM/ground truth để điền cho transcript không nghe được. Biết giá sản phẩm từ tool không chứng minh đã nhận đúng mức giá người nói nhắc đến.

- Tiền: integer VND, ví dụ `4890000`, không phải string `4.890.000đ`.
- Phone: string, giữ số 0 đầu. Nếu normalize quốc gia thì khai báo rõ, áp dụng cùng quy tắc cho reference/prediction view; không để số nguyên làm mất 0.
- Entity thiếu hoặc chưa chắc: báo thiếu/abstain và tính sai khi reference yêu cầu, không bỏ khỏi mẫu số.
- So sau ITN, không so placeholder `***` hay token `[[PHONE_1]]`. Hai vault có thể cùng token nhưng khác số thật.
- Đánh giá local trên raw entity được cấp quyền; log/report ra ngoài chỉ gồm tổng hợp hoặc evidence đã mask. Hypotheses benchmark chứa PII phải được coi là artifact hạn chế truy cập, không phải trace public.

### 7.2. Ví dụ bốn entity độc lập

Các số điện thoại dưới đây là dữ liệu minh họa tổng hợp, không dùng làm liên hệ thật.

| Entity reference | Prediction | Đúng? |
|---|---|---|
| `price_vnd = 5000000` | `5000000` | Có |
| `budget_vnd = 2000000` | `2000000` | Có |
| `phone = "0982345678"` | `"0982345679"` | Không, sai một chữ số |
| `phone = "0912345678"` | Thiếu | Không |

Entity Accuracy chung = `2/4 = 50%`; Money Accuracy = `2/2 = 100%`; Phone Accuracy = `0/2 = 0%`.

WER/CER vẫn có thể bằng 0 trong ví dụ này nếu ASR text đúng nhưng bước extract làm sai/thiếu phone. Vì vậy không được suy Entity Accuracy từ WER.

### 7.3. Không gộp mọi con số thành “giá”

Phân biệt `budget_vnd`, `price_vnd`, `competitor_price_vnd`, `exchange_fee_vnd`… Nghe đúng 5 triệu nhưng gán giá bán thay vì ngân sách là sai semantic slot.

Evaluator gốc tính `entity_accuracy` trên **mọi field có trong `dialogue.entities`**, không chỉ tiền/SĐT: cả SKU, size, blocker, bool… Vì vậy cần báo riêng:

1. Điểm entity tổng hợp đúng output evaluator gốc.
2. Money Exact Accuracy và Phone Exact Accuracy, kèm field set/mẫu số rõ ràng.
3. Đề xuất thêm occurrence/per-turn accuracy khi có alignment, để biết từng lần nhắc đúng không. Không gọi chỉ số tự bổ sung là output sẵn có của scorer gốc.

Một cuộc gọi báo 5,2 triệu rồi 4,89 triệu không được đánh giá bằng cách quên hết trừ giá cuối. Giữ danh sách occurrence có source nội bộ. Cách xuất multi-value cần xử lý theo mục 9 vì package hiện có mâu thuẫn.

## 8. Quy trình benchmark khả thi từ dữ liệu hiện có

### 8.1. Chuẩn bị

1. Chọn và đóng băng ≥20 **full-call file** của nhóm; dùng toàn bộ 81 file nếu tài nguyên cho phép. Không đổi subset theo điểm vừa chạy.
2. Tạo manifest input chỉ gồm ID, audio path/checksum, metadata được phép; **không đưa transcript/entity labels vào batch prediction**.
3. Giữ ground truth ở phía scorer. Kiểm tra mọi ID có file decode được, duration thật; nghe kiểm reference có khớp audio.
4. Tách BTC và team thành hai nhóm báo cáo. Chạy BTC public khi có audio; bổ sung bộ đầy đủ khi được phát. Không dùng TTS của nhóm để giả là WAV BTC gốc.
5. Khóa ASR model/revision, decoding/language, chunk/VAD config, normalizer, entity parser/prompt/model, từ điển và phần cứng.

### 8.2. Chạy prediction

- Load model ASR một lần cho cả batch.
- Với mỗi full audio, sinh raw transcript, postprocessed transcript và entities dự đoán từ **prediction**, không phải từ nhãn chuẩn.
- Giữ lỗi decode/timeout/empty audio như kết quả thất bại có ID; không loại file lỗi khỏi report.
- Xuất hypotheses đúng mapping ID; giữ evidence/occurrences và timing trong sidecar hạn chế truy cập.
- Nếu chạy extraction theo đoạn, nối mọi text A+C theo thời gian thành full transcript. Role unknown không ngăn chấm full transcript.

### 8.3. Thư mục artifact đề xuất

```text
outputs/asr/<run-id>/
  manifest.json                 # đề xuất: model/config/versions, coverage, nguồn file
  raw/btc/ground_truth.json     # bản reference/view được công bố, không ghi đè nguồn
  raw/btc/hypotheses.json
  post/btc/ground_truth.json
  post/btc/hypotheses.json
  raw/team/ground_truth.json
  raw/team/hypotheses.json
  post/team/ground_truth.json
  post/team/hypotheses.json
  private/observations.jsonl    # đề xuất: evidence/occurrences; không public PII
  report.json                  # đề xuất: raw/post, BTC/team, tiền/SĐT, coverage
```

`<run-id>` là tên lần chạy mới, không ghi đè lần cũ. Những thư mục trên **chưa được runner hiện tại tự sinh**.

Định dạng hypotheses minh họa, không phải kết quả benchmark đã chạy:

```json
{
  "EXAMPLE-01": {
    "text": "chị có ngân sách năm triệu",
    "entities": {
      "budget_vnd": 5000000
    }
  }
}
```

Chỉ thêm `turns` nếu thật sự có prediction/alignment. `turns[].idx` là historical index cả A/C, không phải số thứ tự customer turn trong trace agent.

### 8.4. Chấm bằng hàm BTC hiện có

Sau khi đã tạo thật `ground_truth.json` và `hypotheses.json` trong một directory, chạy từ root bằng Python môi trường dự án:

```powershell
python -X utf8 -c "import importlib.util,json; s=importlib.util.spec_from_file_location('btc_reference','evals/reference_eval.py'); m=importlib.util.module_from_spec(s); s.loader.exec_module(m); r=m.wer_cer('outputs/asr/my-run/post/team'); print(json.dumps(r,ensure_ascii=False,indent=2)); raise SystemExit(1 if r is None else 0)"
```

Đổi `outputs/asr/my-run/post/team` thành directory artifact thực. Đây là **lệnh gọi scorer có sẵn**, không phải lệnh inference ASR; hiện chưa có runner inference ASR trong repo. `wer_cer()` trả `None` nếu thiếu một trong hai file. Directory có file nhưng thiếu prediction IDs vẫn cần coverage validator riêng.

CLI BTC hiện bắt buộc cả `--scenarios` và `--trace`, kể cả khi dùng `--asr`. Khi đã có trace hợp lệ, có thể tạo report tổng bằng lệnh hiện hữu sau (các file output phải có thật):

```powershell
python -X utf8 evals/reference_eval.py `
  --scenarios dataset/btc/test_set/public_sample `
  --trace outputs/eval/my-run/agent/full.jsonl `
  --baseline outputs/eval/my-run/agent/baseline_no_memory.jsonl `
  --asr outputs/asr/my-run/post/team `
  --out outputs/eval/my-run/report-with-asr.json
```

Giữ cùng scenario directory đã dùng sinh trace. Report tổng này chỉ chấm một ASR directory/lần; chấm BTC/team riêng rồi tổng hợp có nhãn. CLI in bảng agent, còn ASR nằm trong JSON `asr`; không nhầm terminal không in ASR với chưa chấm. Không tạo trace rỗng/giả chỉ để CLI qua tham số; dùng hàm `wer_cer()` cho ASR độc lập.

### 8.5. Chặn coverage sai trước khi công bố

Scorer gốc **bỏ qua ID hoàn toàn thiếu trong hypotheses**, có thể làm bộ dự đoán thiếu trông như đạt điểm cao. Đề xuất validator ngoài scorer:

- Expected IDs = danh sách test đã đóng băng.
- Mỗi ID có một prediction hoặc một lỗi được ghi nhận; không duplicate ID trước khi serialize JSON.
- Báo `expected/scored/failed/missing`, số thực thể tiền/SĐT và độ phủ turn nếu có.
- Với inference thất bại, xuất entry rỗng `{"text":"","entities":{}}` cho ID đó và giữ trạng thái lỗi; scorer sẽ phạt deletion/entity thiếu. Không gọi đây là transcript thành công.
- Không dùng `n_dialogues` của scorer như số file đã yêu cầu: đó là số ID thực sự được chấm.
- Kiểm phone/money riêng không bỏ sample thiếu; thống kê false positives bổ sung vì scorer gốc bỏ qua field dư.

Không có mẫu phone trong subset thì Phone Accuracy phải là `N/A` với mẫu số 0, không phải 100%. Tương tự reference rỗng không dùng để tuyên bố WER 0.

## 9. Lệch giữa tài liệu BTC, evaluator nguyên gốc và bản local

Đã đồng bộ mô tả với evaluator BTC cập nhật 11/2026; hai bản scorer hiện có cùng nội dung:

| Hành vi | Ground truth mô tả | `evals/reference_eval.py` nguyên gốc | `evals/reference_eval.py` local |
|---|---|---|---|
| Multi-value ở cấp dialogue | Khớp bất kỳ giá trị trong list | Scalar prediction được so với từng phần tử list | Cùng hành vi BTC |
| Entity theo turn | Có nếu hypotheses có `idx` | Có `entity_accuracy_per_turn` | Cùng hành vi BTC |
| ITN tự động trong scorer | Yêu cầu chuẩn hóa trước | Không có parser số | Cũng không có parser số |
| Tách riêng money/phone accuracy | Đề yêu cầu báo riêng | Không xuất hai metric riêng | Không xuất hai metric riêng |

Ví dụ reference `price_vnd: [5200000, 4890000]`, prediction scalar `4890000` được BTC
chấp nhận. Prediction dạng list vẫn không được BTC duyệt từng phần tử; không sửa
prediction bằng cách lấy đáp án. Runner ASR báo rõ semantics supplemental khi so
mọi occurrence dự đoán với mọi occurrence reference.
Per-turn vẫn so giá trị dưới dạng string, không làm any-match list như dialogue.

**Quyết định báo cáo:**

1. Giữ nguyên package BTC; lưu đường dẫn/hash/version evaluator dùng chấm.
2. Báo điểm scorer gốc riêng, giữ known limitation.
3. Báo thêm điểm theo intended contract/per-occurrence và tiền/SĐT với công thức công khai; không gắn nhãn điểm BTC chính thức.
4. Không gắn điểm supplemental với nhãn BTC chính thức; đối chiếu lại implementation khi BTC đổi phiên bản.
5. Giữ đầy đủ occurrence prediction để có thể export lại khi BTC chốt, không chạy suy luận với đáp án.

## 10. Đánh giá agent theo turn là một suite khác

[Giải đáp mentor Team 10](../../../dataset/btc/GIAI-DAP-MENTOR.md) quy định RQR/CCR/TSR/HR chạy trên text. Runner hiện tại ưu tiên `customer_turns_asr` nếu scenario có; đây là text lỗi do scenario cung cấp, **không phải bằng chứng model ASR local đã chạy trên WAV**.

| Suite | Input | Output được chấm | Metric |
|---|---|---|---|
| ASR benchmark | Full-call WAV | Transcript A+C + observed entities | WER/CER, Entity Accuracy, tiền/SĐT |
| Text harness evaluation | Customer turns theo call | Lời agent, tool calls, facts/memory writes | RQR/CCR/TSR/HR, latency |
| Audio-to-agent integration, bổ sung | Clip khách từng lượt | Cùng trace agent thực | Tác động lỗi audio đến task success và fallback |
| M2 diarization | Audio + predicted timed speakers | Segments/role mapping | Metric diarization được khai báo |
| Import-to-memory, chỉ khi triển khai tùy chọn mở rộng | Kết quả chung của pipeline file + đúng customer/call_date + role đã xác minh | Episode/profile và Call Brief phiên sau | Đúng facts cuối, không ghi trùng, không chạy sales tools từ recording; không phải tiêu chí bắt buộc BTC |
| Voice realtime M2 | Khách nói trực tiếp theo phản hồi bot | Phản hồi audio, trạng thái hội thoại, tools/memory | TTFA, xử lý ngắt lời và thành công tác vụ |

Full/baseline_no_memory của agent phải dùng cùng model/tham số/input/tools; chỉ khác có nạp memory phiên trước. Baseline vẫn có working context trong cùng cuộc gọi. Không cần chạy ASR hai lần độc lập chỉ để so memory: có thể dùng cùng prediction prefix/cached input đã đóng băng cho hai config.

Không đưa full transcript, câu trả lời agent cũ, hay entity label tương lai vào turn đầu. Nếu benchmark full-file dùng context tương lai để nhận dạng tốt hơn, số đó là **offline full-file score**; không coi nó là chất lượng ASR realtime causal. Muốn đo đường từng turn thì nhận dạng từng clip/prefix bằng đúng thông tin sẵn có ở thời điểm đó và báo riêng.

Ba lớp bằng chứng không thay thế nhau: benchmark full audio kiểm khả năng nghe/extract; text multi-turn kiểm agent/tools/memory; audio từng lượt kiểm hai phần tích hợp. Text khách cố định chỉ mô phỏng tương tác: nếu bot trả khác kịch bản, câu tiếp theo có thể không còn phù hợp. Người thử hoặc simulator phản ứng theo bot giúp kiểm tra sát vận hành hơn; không coi text lỗi cung cấp sẵn là bằng chứng ASR local đã chạy.

Bộ harness M1 vẫn cần ≥20 scenario đa phiên + ≥5 ca khó, baseline, RQR giảm tương đối ≥40%, TSR ≥70%, HR giá/KM ≤5%. WER thấp không thay thế các điều kiện này; cũng không có ngưỡng WER/CER pass/fail cố định được nêu trong các tài liệu BTC đã đọc.

## 11. Ví dụ xuyên suốt: một cuộc gọi, ba kiểu sử dụng

Recording lịch sử có:

1. A: “Em có thể hỗ trợ gì cho chị?”
2. C: “Phòng chị hai mươi lăm mét vuông, ngân sách năm triệu.”
3. A: “Mẫu X giá bốn triệu tám trăm chín mươi nghìn.”
4. C: “Để chị hỏi chồng, chiều mai gọi lại.”

**Benchmark:** nhận dạng toàn file; chấm cả bốn lời. Entities có thể gồm diện tích, ngân sách, giá quan sát, blocker. Không tạo callback hay đơn hàng. Giá từ lời A là dữ kiện đã được nói, chưa phải chứng cứ giá hiện hành.

**Tương tác mới:** gửi lời C số 2 khi nó xảy ra; agent tự tra catalog/quote và sinh lời A mới. Sau đó gửi lời C số 4; chuẩn hóa ngày theo `call_date`, giữ “chiều” chưa có giờ chính xác và hỏi/xử lý theo nghiệp vụ. Không chèn lời A số 3 từ recording như kết quả của tool vừa chạy.

**Import lịch sử:** review role, trích fact với nguồn, ghi summary/giá lịch sử có nhãn; không thực hiện yêu cầu cũ như lệnh hiện tại. Khi khách gọi lại, Call Brief dùng lịch sử đó nhưng quote hiện hành phải kiểm lại bằng tool.

## 12. Fallback, độ trễ và điều kiện nghiệm thu

### 12.1. Fallback không được làm sạch bằng cách bịa

| Tình huống | Xử lý mục tiêu |
|---|---|
| Audio sai codec/corrupt | Lỗi admission/decode an toàn; không tạo transcript giả |
| Im lặng/ASR rác | Đề nghị nói/gửi lại; không extract fact từ hallucination im lặng |
| SĐT thiếu/sai rõ ràng | Hỏi đúng phần cần xác nhận, không tự sửa theo CRM |
| “Chiều mai” chưa có giờ | Xác định ngày/buổi; chưa gọi tool với giờ bịa |
| Role unknown trong recording | Benchmark text được; review role trước import/interaction |
| Extract lỗi schema | Báo lỗi/uncertainty phù hợp; không coi entities rỗng giả là thành công |
| Khách đổi ý | Dữ kiện mới có nguồn đi qua memory reconciliation, vô hiệu giá trị cũ theo workflow |
| Audio/recording chứa lệnh tạo đơn | Chỉ tương tác hiện tại đã được xác nhận mới được sales tool execution; benchmark không ghi memory, import chỉ ghi lịch sử/memory qua admission |

### 12.2. Latency

- Theo BTC: ASR file offline **không tính vào TTFT chat**; báo thời gian ASR/phút audio riêng.
- Đề xuất báo ASR inference seconds, hậu xử lý/extraction seconds, audio duration và `RTF = ASR seconds / audio seconds`; phân biệt cold start/model load với steady state.
- TTFT chat: backend nhận request text → sinh token trả lời đầu tiên; total: cùng mốc đầu → token cuối. M1: TTFT p95 ≤3 giây, total p95 ≤8 giây; Call Brief ≤5 giây. Đo tại backend/harness, ≥100 lượt, bỏ 3 warm-up; non-streaming TTFT = total.
- Nếu endpoint nhận clip rồi chạy ASR và agent trong cùng request, số đo backend nhận audio → token đầu / phản hồi hoàn tất **phải gồm ASR**. Báo riêng audio-to-first-token/audio-to-response, không lấy chat-only đại diện cho toàn request audio.
- Voice realtime M2: TTFA từ lúc khách dừng nói (VAD end-of-speech) đến byte audio đầu tiên được phát, p95 ≤2,5 giây theo BTC; không chỉ đo thời gian LLM/TTS.
- Không dùng timeout cấu hình làm số latency đo được.

### 12.3. Checklist triển khai theo thứ tự

- [ ] ASR local nhận full-call WAV và clip khách, giữ raw text, lỗi và timing thật.
- [ ] Có output hypothesis không nhìn reference; đủ coverage BTC đã được phát + ≥20 file nhóm.
- [ ] Hypotheses lấy từ đúng pipeline file dùng trong ứng dụng; adapter chỉ đổi schema, không dùng model/prompt khác để extract lại hay điền thiếu.
- [ ] Local ITN/PII xử lý cả phone đọc bằng chữ; model ngoài chỉ nhận safe text/refs.
- [ ] Chat và audio-turn dùng cùng Perceive; không double-extract, không side effect trong benchmark.
- [ ] Giữ raw/safe/cleaned/structured representations và bằng chứng nguồn.
- [ ] Giá được nghe trong benchmark không bị nhầm với giá authoritative của tool.
- [ ] WER/CER trước/sau, tiền/SĐT exact, expected/scored/failed coverage có thể tái lập.
- [ ] Ghi rõ evaluator gốc/local, hạn chế multi-value, corpus/normalization/model/config.
- [ ] Role unknown không tự thành customer; manifest/alignment nếu dùng phải có provenance.
- [ ] Smoke audio → transcript → Perceive → phản hồi trên từng lượt, và full audio → hypotheses → scorer độc lập.
- [ ] Chỉ khi triển khai tùy chọn import memory: kết quả pipeline file → review/admission → episode/profile → Call Brief phiên sau; không ghi trùng hoặc tạo đơn/callback từ lời cũ. Không coi đây là điều kiện M1 bắt buộc BTC.
- [ ] Sau đó mới mở rộng diarization/streaming; không để voice làm chậm memory/baseline/vòng cải tiến M1.

## 13. Kiểm chứng khi viết tài liệu

Đã chạy trực tiếp hàm `wer_cer()` của evaluator BTC nguyên gốc trên fixture tổng hợp trong thư mục tạm, không phải benchmark audio:

- Ví dụ `chị mua năm cái` → `chị mua năm gái`: WER **25,0%**, CER **8,3%**.
- Bốn entity minh họa: 2 đúng, 1 phone sai, 1 thiếu → entity accuracy **50,0%**; transcript có thể vẫn WER/CER **0%**.
- Scalar đúng một phần tử của GT list vẫn nhận **0%** trong bản gốc: xác nhận lệch implementation ở mục 9.

Các số fixture trên chỉ kiểm chứng scorer, không phải benchmark ≥20 file. Implementation upload đã được smoke riêng trên WAV tổng hợp có sẵn `S001-1`: Whisper small CPU INT8 → preparation → LLM thật → HTTP 200; nhận đúng budget 5.000.000 VND. Lần chạy quan sát audio 107,83 giây, ASR 61,07 giây, preparation/extraction 7,05 giây, toàn pipeline 68,89 giây; đây là một smoke, không phải p95 hay chất lượng toàn corpus. File hỏng và PCM im lặng bị từ chối; chưa có điểm WER/CER/Entity Accuracy trên bộ audio đầy đủ.

Kiểm chứng normalize chat: 124 test liên quan pass (chat normalization, perception/hybrid extraction, identity/PII, audio/speech và agent loop). Smoke `AgentRuntime.run(..., perceive_only=True)` với `LLMClient`, model `fast`, trên ba tin nhắn tổng hợp qua `zalo_oa`/`chat_fanpage`: nhận ngân sách 5.000.000 và 500.000 VND, size `M`, giữ mã `SKU-SP-01`; mọi evidence đều là span nguồn gốc. Đây là smoke preparation/extraction, không phải benchmark chất lượng toàn bộ chat hoặc phản hồi sales graph.

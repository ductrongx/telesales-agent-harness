# Hướng dẫn sinh dataset

Chạy các lệnh dưới đây trong PowerShell, từ thư mục gốc repository. Đây là pipeline sinh hội thoại để phát triển, không phải chạy agent hay đo chất lượng agent.

## 1. Chuẩn bị

```powershell
uv sync
```

Nếu chưa có `.env`, sao chép `.env.example` rồi điền cấu hình:

- `CUSTOMER_LLM_PROVIDER`, `CUSTOMER_LLM_MODEL`: model đóng vai khách.
- `SALES_LLM_PROVIDER`, `SALES_LLM_MODEL`: model đóng vai nhân viên tư vấn.
- `JUDGE_LLM_PROVIDER`, `JUDGE_LLM_MODEL`: model chấm và gán entity hotline; mặc định dùng cấu hình sales nếu không khai báo riêng.
- `OPENAI_API_KEY` / `DEEPSEEK_API_KEY`: key cho provider được chọn. Pipeline hiện hỗ trợ `openai` và `deepseek`.
- `AGENT_GENDER`, `AGENT_REGION`: metadata giọng cho bước TTS sau này.

Không commit `.env` hoặc API key. Chọn model thực tế có quyền truy cập; giá trị trong `.env.example` không bảo đảm model khả dụng với tài khoản của bạn.

**Pipeline generation hiện đọc `.env` qua `dataset/genaration/llm.py`, chưa dùng LiteLLM hay `configs/model.yaml` của stack agent mục tiêu.** Sinh/chấm thật sẽ gọi API và có thể phát sinh chi phí.

## 2. Chuẩn bị seed

Seed nằm trong `dataset/genaration/input_data/`. Generation đọc JSONL, không đọc Excel trực tiếp. Nếu đã có JSONL phù hợp thì bỏ qua bước chuyển đổi; chỉ chạy lại khi Excel thay đổi:

```powershell
uv run python dataset/genaration/convert_excel_to_jsonl.py
```

Converter đọc `dataset_seed.xlsx` và xuất các sheet thành JSONL trong thư mục input. Các nguồn gồm CRM, sản phẩm, tồn kho, khuyến mãi, chính sách, persona, đơn hàng và hành trình/phiên của khách. Giữ nguyên dữ liệu gốc trong `dataset/btc/`.

Luồng sinh dữ liệu:

```text
JSONL seed → Customer/Sales hội thoại → Entity hotline → Judge → Lưu output
```

Các khách có thể chạy song song; các phiên của cùng khách chạy tuần tự và dùng lịch sử đã sinh.

## 3. Lệnh chạy

### Kiểm tra lựa chọn seed, không gọi API hoặc ghi dữ liệu

```powershell
uv run python scripts/generate_dataset.py --dry-run --sample 3
uv run python scripts/generate_dataset.py --dry-run --sample-sessions 20 --shuffle-seed 42
```

### Sinh thử một nhóm nhỏ

```powershell
uv run python scripts/generate_dataset.py --sample 3 --workers 2 --output-dir dataset/generated_v2 --tag v2
```

### Sinh theo ngân sách số phiên, giữ trọn hành trình khách

```powershell
uv run python scripts/generate_dataset.py --sample-sessions 20 --shuffle-seed 42 --workers 4 --output-dir dataset/generated_v5 --tag v5-random20
```

`--sample-sessions` là số phiên tối đa, không bảo đảm luôn đủ đúng số yêu cầu: khách không vừa ngân sách còn lại sẽ bị bỏ qua, không cắt mất lịch sử của khách.

### Chọn khách cụ thể

```powershell
uv run python scripts/generate_dataset.py --customer C001 --workers 1 --output-dir dataset/generated_c001 --tag c001-v1
```

Có thể lặp `--customer` để chọn nhiều khách. Dùng ID tồn tại trong seed.

### Sinh toàn bộ seed

```powershell
uv run python scripts/generate_dataset.py --full --workers 8 --output-dir dataset/generated_full --tag full-v1
```

### Kiểm tra cấu trúc output

```powershell
uv run python scripts/validate_dataset.py --output-dir dataset/generated_v2
```

Validator kiểm tra schema, kiểu/vocabulary entity, aggregate/`entities_multi` và liên kết transcript hotline, bao gồm transcript mồ côi; không gọi API và không ghi dữ liệu. Kết quả `valid: true` không chứng minh nội dung hội thoại hoặc căn cứ nhãn nghiệp vụ đúng. Có thể kiểm tra riêng mẫu BTC bằng `uv run python scripts/validate_dataset.py --ground-truth dataset/btc/asr/ground_truth.json`.

### Chấm lại dữ liệu đã có, không sinh lại hội thoại

```powershell
uv run python scripts/generate_dataset.py --customer C001 --review-existing --output-dir dataset/generated_c001 --tag judge-v2
```

Lệnh vẫn gọi judge API, thêm nhận xét vào log và cập nhật summary; không sửa hội thoại/entity đã lưu.

### Xem toàn bộ tùy chọn

```powershell
uv run python scripts/generate_dataset.py --help
```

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
| `--output-dir PATH` | Thư mục output; mặc định `dataset/generated/`. |
| `--tag LABEL` | Nhãn lần chạy trong review log, không tự tạo thư mục riêng. |
| `--min-score N` | Ngưỡng phân loại judge 1–5, mặc định 4; không tự sinh lại phiên điểm thấp. |
| `--dry-run` | Chỉ đọc seed và in lựa chọn, không gọi API/ghi output. |
| `--review-existing` | Chấm lại output đã có. |
| `--overwrite` | Sinh lại các phiên của khách được chọn, thay kết quả tương ứng; không dùng cùng `--review-existing`. |

## 5. Output và cách đọc

```text
<output-dir>/
├── conversations/<customer_id>.json
├── asr/ground_truth.json
├── judge_reviews.jsonl
└── judge_summary.json
```

- **Conversation:** chat chứa các turns; phiên hotline chứa đường dẫn audio dự kiến và metadata phiên.
- **Ground truth:** transcript hotline và entity để làm TTS/ASR. Pipeline này **chưa tạo file WAV**; `audio_path` không chứng minh audio đã tồn tại.
- **Review log:** lịch sử điểm, nhận xét, issues, tag và lý do dừng phiên.
- **Summary:** điểm mới nhất theo phiên, điểm trung bình, phiên dưới ngưỡng và phiên chưa chấm.

Điểm thấp vẫn được lưu để phân tích. Đọc dẫn chứng trong review và kiểm tra hội thoại trước khi sửa prompt; điểm judge không phải kết quả evaluation của agent.

### Entity có cấu trúc, tương thích BTC

Extractor chỉ gán thông tin được nói ở từng lượt; ngữ cảnh giúp hiểu tham chiếu. Nó chỉ nhận mapping SKU/tên/alias, không nhận thuộc tính catalog để tự bổ sung dữ kiện. Chẳng hạn tên nói tắt có thể resolve về SKU, nhưng không được tự điền giá hoặc tồn kho của SKU đó. Ngày phiên giúp chuẩn hóa ngày khi đủ căn cứ.

`dataset/genaration/entity_contract.py` là contract chung của prompt và validator. Có thể mở rộng ngoài các key mẫu BTC, nhưng phải định nghĩa kiểu và ý nghĩa trước. Nhãn như `blocker`/`payment` có giá trị canonical để filter bằng code; quà tặng là tên được nói (`promo_gift: "màng lọc"`), số lượng quà là số riêng, không đổi tên quà thành mã DB. Không chấp nhận object giá theo SKU hoặc câu mô tả dài trong field nhãn.

LLM chỉ xuất entity từng lượt. Python tự tạo `entities` cấp hội thoại theo thứ tự nhắc, bỏ trùng, giữ scalar khi một giá trị hoặc list khi nhiều giá trị, đồng thời tạo `entities_multi`. Đây là các giá trị từng được nhắc, không phải trạng thái cuối của khách/đơn. Cùng một lượt có nhiều giá trị thì dùng list; dự đoán entity theo lượt cần khớp list đó.

Lời thoại ưu tiên lượt ngắn, một ý đang cần giải quyết, cho phép tên sản phẩm rút gọn theo ngữ cảnh và phong cách seed. Không ép đọc SKU, không nhồi catalog/chính sách hay kéo dài cho đủ thời lượng. Judge kiểm tra cả độ tự nhiên lẫn căn cứ/canonical entity, không chỉ tính đúng dữ kiện.


## 6. Chạy tiếp và cải thiện dữ liệu

- Chạy lại cùng lệnh sẽ bỏ qua phiên đã lưu và sinh phần còn thiếu, dùng transcript cũ làm lịch sử.
- `Ctrl+C` dừng lượt gọi mới và chờ các request đang chạy; phần đã hoàn tất được lưu. Chạy lại cùng lệnh để tiếp tục.
- Khi `STOPPING`, `stopped` đếm khách bị hủy/dừng, không cộng vào `failed`. Request HTTP đang chạy vẫn cần trả về hoặc timeout trước khi worker thoát; SDK có thể retry bên trong request nên thời gian chờ không phải timeout đơn lẻ. Thời gian `Age` chỉ cho biết đã ở bước đó bao lâu, không tự chứng minh tiến trình bị treo.
- Màn hình live có hai thanh: `Generated` tăng khi sinh/chấm xong một phiên; `Saved` chỉ tăng khi ghi đủ dữ liệu. Lưu theo khách nên hai số có thể khác nhau. Bảng worker hiển thị session, bước đang chạy và thời gian chờ; số lượt/điểm judge của phiên vừa xong nằm trong cùng màn hình. Khi redirect, chương trình xuất log thường thay cho màn hình live.
- Khi đổi prompt ở `dataset/genaration/prompts.py`, dùng **output directory mới** để giữ bản cũ và so sánh. Chỉ dùng `--overwrite` khi chủ động muốn thay dữ liệu cũ.
- `--tag` chỉ gắn nhãn review, không buộc sinh lại dữ liệu đã tồn tại.
- Sinh mẫu nhỏ → đọc issues → sửa quy tắc prompt chung → sinh lại cùng nhóm ở thư mục mới → kiểm tra thêm các persona/kênh khác → chạy full.
- Nếu đổi rubric/prompt judge, chấm hai bản bằng cùng rubric trước khi so sánh điểm.
- Nếu tiến trình đang chạy từ bản cũ, nhấn `Ctrl+C` một lần, chờ lưu và thoát rồi chạy lại cùng lệnh không có `--overwrite` để dùng giao diện tiến độ mới và resume phần thiếu.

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

Probe riêng hai cấu hình đang dùng đã thấy `deepseek-flash` ở
`api.deepseek.com` trả 503, còn `gpt-6-luna` ở `api.openai.com/v1` trả JSON thành
công. Đây là trạng thái tại thời điểm probe, không phải bảo đảm tải cho lượt full.
Không tự đổi model, key, retry hay dữ liệu khi thêm chẩn đoán lỗi.

### Phản hồi JSON rỗng, cụt hoặc sai schema

Client phân biệt phản hồi trắng/rỗng, JSON chưa hoàn chỉnh (EOF), output bị cắt
(`finish_reason=length`) và JSON hoàn chỉnh nhưng sai schema. Với ba loại đầu,
client yêu cầu tạo lại toàn bộ từ ngữ cảnh gốc; không đưa phản hồi hỏng vào lịch
sử assistant và không yêu cầu giữ nguyên một chuỗi JSON chưa hoàn tất. JSON đầy
đủ nhưng sai schema vẫn được đưa làm ứng viên để sửa đúng biểu diễn/giá trị.

Tối đa vẫn ba lần gọi cho phản hồi sai định dạng, không tăng retry hoặc đổi model.
Không tự nối dấu ngoặc, điền `done`, bỏ kiểm tra hotline/entity hay lưu lời thoại
giả. Refusal/content filter được báo riêng, không thử vượt qua như lỗi JSON.

Nếu cả ba lần vẫn lỗi, thông báo có role/provider/model/schema, response/request
ID, finish reason, số ký tự, completion tokens và loại lỗi. `length` là tín hiệu
giới hạn output; EOF với `stop` hoặc phản hồi chỉ khoảng trắng không chứng minh
hết token. Không thể bảo đảm dịch vụ sẽ luôn trả JSON hợp lệ.

Đã qua 37 test và smoke HTTP cục bộ chạy toàn bộ generator: whitespace → EOF →
JSON hợp lệ, sau đó extract, judge, lưu đủ output trong thư mục tạm. Không gọi
provider thật hoặc sửa dataset hiện có trong lần kiểm tra này.



## 7. Sinh audio TTS từ ground truth

Pipeline dùng [F5-TTS-Vietnamese-ViVoice](https://huggingface.co/hynt/F5-TTS-Vietnamese-ViVoice)
và fork inference được khóa theo commit trong dependency extra `tts`.
Dùng Python 3.12 cho stack này; NumPy 1.26 và các dependency audio được khóa tương thích.
Model có license **CC-BY-NC-SA-4.0**, không dùng thương mại; chỉ dùng giọng tham chiếu
mà bạn có quyền sử dụng và công bố audio là tổng hợp.

```powershell
uv sync --extra tts
uv run --extra tts python scripts/generate_tts.py --dialogue-id S012-3 --dry-run
uv run --extra tts python scripts/generate_tts.py --dialogue-id S012-3 --device cpu --output-dir outputs/tts_corrected --nfe-step 32
```

Lệnh thử đã chạy thật trên CPU sau khi sửa reference: đủ 4 turn của `S012-3`
thành `outputs/tts_corrected/S012-3.wav`, mono 24 kHz, PCM 16-bit, khoảng
30,340 giây; 32 bước inference, khoảng 821 giây chạy. Tín hiệu hữu hạn, khác
im lặng; Whisper-small nhận ra nội dung cả 4 turn, gồm phần báo giá/phí giao của
agent. ASR vẫn có lỗi từ; đây không phải kiểm chứng nghe về độ tự nhiên/giới tính.
File thử cũ `outputs/tts_smoke/S012-3.wav` dùng mapping và transcript reference
sai, không dùng để đánh giá cấu hình hiện tại.

Sinh toàn bộ hội thoại hotline đã có trong ground truth:

```powershell
uv run --extra tts python scripts/generate_tts.py
```

- Config: `dataset/genaration/tts/config.yml`. Đường dẫn tương đối trong YAML/CLI
  tính từ repository root. Mặc định input `dataset/generated/asr/ground_truth.json`,
  output `dataset/generated/audio/<id>.wav`, khớp `audio_path` của conversations.
- `load_data.py` đọc `dialogues[].turns`, giữ nguyên text, kiểm tra ID, thứ tự
  turn và speaker. Không đọc entities để tạo thêm lời nói.
- `model.py` tải checkpoint/vocab về `.cache/tts`, load F5 và Vocos một lần mỗi
  lượt chạy. `device: auto` chọn CUDA khi PyTorch hỗ trợ, nếu không dùng CPU.
  `--device cpu` ép CPU. Checkpoint training được đọc trên CPU trước; khi dùng
  CUDA chỉ model inference FP16 và vocoder được chuyển sang GPU, tránh đưa cả
  optimizer/non-EMA state của checkpoint vào VRAM.
- `synthesizer.py` chọn giọng từ gender của đúng speaker: C dùng
  `customer_gender`, A dùng `agent_gender`; gọi model từng turn và ghép tuần tự.
  Mặc định nghỉ 300 ms giữa hai turn, không chồng tiếng, không thêm noise.
  `noisy` và region trong ground truth không điều khiển hiệu ứng/giọng địa phương.
- `pipeline.py` điều phối; `scripts/generate_tts.py` là entry point nhận tham số.
  Có log từng turn và số WAV đã lưu. File tạm được thay thế nguyên tử sau khi
  đủ mọi turn; lỗi không ghi đè WAV cũ bằng audio dở.

### Giọng tham chiếu

`reference.male` và `reference.female` mỗi mục cần `audio` và `text` **đúng với
lời trong audio đó**. Mapping hiện tại: male dùng `ref2.wav`, female dùng
`ref.wav`, theo cấu hình người dùng sửa. `ref.wav` được Whisper-small nhận dạng
là “cả hai bên hãy cố gắng hiểu cho nhau”; `ref2.wav` được nhận dạng là câu bắt
đầu “Hồi giáo nhấn mạnh rằng…”, không phải cùng câu đó. Text của `ref2.wav`
đã được sửa theo ASR, chuẩn hóa chính tả; cần người cung cấp nghe xác nhận,
đặc biệt tên riêng “a la”. Pipeline không tự ASR hoặc xác nhận gender.
Hai speaker cùng gender sẽ dùng chung mẫu nếu chỉ cấu hình hai mục này.

F5 ước lượng thời lượng từ tỷ lệ độ dài reference audio/text. Khai báo sai text
có thể gây giọng kéo dài, lặp hoặc khó nghe; đổi gender không sửa được lệch này.
Sau khi đổi reference/text, phải gen ra output mới hoặc dùng `--overwrite`,
vì resume mặc định vẫn bỏ qua WAV đã tồn tại.

Có thể thêm `customer_male`, `customer_female`, `agent_male`, `agent_female`
với cùng cấu trúc `audio`/`text` để tách giọng theo vai trò; ưu tiên các mục đó
trước mẫu chung theo gender. Gender `u` báo lỗi, không tự đoán; nếu muốn chỉ định,
đặt `generation.unknown_gender: m` hoặc `f`.

### Các tham số chạy

- `--config`: YAML khác; `--input`, `--output-dir`: đổi dữ liệu/đích.
- `--dialogue-id`: chọn ID, có thể lặp lại nhiều lần.
- `--max-samples N`: giới hạn số hội thoại chưa có WAV; config `max_samples: 0`
  nghĩa là toàn bộ.
- `--speed`, `--nfe-step`, `--pause-ms`: tốc độ, số bước inference, khoảng nghỉ.
  Smoke hiện tại dùng 32 bước; chưa so sánh chất lượng 16 và 32 bước.
- `--device auto|cpu|cuda`; CUDA cần bản PyTorch phù hợp phần cứng/driver.
- `--dry-run`: kiểm tra input/chọn giọng, không tải model hoặc gen audio.
- Mặc định `resume: true` bỏ qua WAV đã có; `--overwrite` mới sinh lại chúng.
  Sau khi sửa transcript, giọng hoặc tham số, dùng `--overwrite` hoặc output mới.

Luôn dùng `uv run --extra tts ...` để uv giữ bộ dependency audio trong môi trường.
FFmpeg cho pydub dùng executable đi kèm `imageio-ffmpeg` nếu máy chưa cài FFmpeg.

### CUDA trên máy NVIDIA

`pyproject.toml` cấu hình Torch/Torchaudio 2.5.1 từ index chính thức
`https://download.pytorch.org/whl/cu124` trên Windows/Linux. Bản CUDA vẫn chạy
được với `--device cpu`. Sau khi cập nhật cấu hình, đồng bộ môi trường:

```powershell
uv sync --extra tts
uv run --extra tts python -c "import torch; print(torch.__version__, torch.version.cuda, torch.cuda.is_available())"
uv run --extra tts python scripts/generate_tts.py --dialogue-id S012-3 --device cuda --output-dir outputs/tts_cuda --nfe-step 32
```

Đã kiểm chứng `torch 2.5.1+cu124`, CUDA 12.4, `is_available() == True` và phép
tính tensor trên RTX 3050 Laptop GPU 4 GB. Gen đủ 4 turn của `S012-3` thành
`outputs/tts_cuda/S012-3.wav` trong khoảng 60 giây gồm load model; audio dài
30,340 giây, mono 24 kHz PCM16, tín hiệu hữu hạn và khác im lặng. Ba test TTS qua.
Chưa kiểm chứng VRAM cho mọi turn dài hoặc chất lượng nghe của bản CUDA.
Không tự fallback CPU khi yêu cầu `--device cuda` mà CUDA không khả dụng.

### Notebook Kaggle

Import [`kaggle_tts.ipynb`](../kaggle_tts.ipynb) ở root vào Kaggle. Bật Internet
và GPU; chạy các cell theo thứ tự. Notebook có URL Git của project, clone
public/private (Kaggle Secret `GITHUB_TOKEN`), môi trường uv Python 3.12, kiểm
tra CUDA, config riêng, dry-run, gen/nghe mẫu, gen full và nén WAV.
Mặc định `RUN_FULL = False`; chỉ bật sau khi nghe mẫu. `INPUT_FILE` và
`REFERENCE_OVERRIDES` cho phép lấy dữ liệu từ Kaggle Input thay vì Git.
Đã validate nbformat/cú pháp và smoke local các cell config, CLI dry-run/resume,
khởi tạo audio playback, full-run guard và ZIP. Chưa chạy clone/auth/install
trên hạ tầng Kaggle; không tự giữ output qua phiên, cần lưu/tải kết quả.

Nếu phần gen báo `ValueError: Key backend: module://matplotlib_inline.backend_inline`,
tiến trình uv đã kế thừa backend của notebook nhưng môi trường TTS riêng không
có backend inline đó. Loader F5 và helper chạy subprocess trong notebook đặt
`MPLBACKEND=Agg` trước khi import Matplotlib; không cài thêm Jupyter vào môi
trường TTS hoặc bỏ qua exception. Với notebook đang mở từ bản cũ, chạy cell
`import os; os.environ["MPLBACKEND"] = "Agg"` trước cell gen rồi chạy lại.
Audio playback trong kernel notebook không bị thay thế.
Đã smoke local với giá trị backend inline kế thừa: synthesize đủ 4 turn trên
CUDA, lưu WAV và xác nhận backend `Agg`; helper notebook cũng qua kiểm tra thật.

Chi tiết về context, phong cách hội thoại và pipeline: [hướng dẫn generation hiện có](../dataset/genaration/README.md).

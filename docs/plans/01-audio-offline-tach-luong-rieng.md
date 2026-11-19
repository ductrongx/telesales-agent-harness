# 01 — Tách luồng audio offline thành luồng extract riêng

Thiết kế: mục 18.6 (18.6.1, 18.6.3, 18.6.5). Song song được với `01-do-baseline-vong-0`.
Branch: `refactor/01-audio-offline`.

## Mục tiêu

1. Toàn bộ logic xử lý **file ghi âm offline** (ASR → diarization → ITN → **extract bằng LLM theo lô**) nằm gọn trong
   `src/ecommerce_callcenter_agent/audio/`, có **extractor, prompt và lần gọi LLM riêng**.
2. Luồng chat (`perception/extract.py: extract()`, `perception/pipeline.py: run_pipeline / prepare_and_perceive`) **chạy y như cũ**.
3. API gọi tới luồng audio: `POST /audio/recordings` (giữ `POST /perception/audio` làm alias).
4. Có cách **xuất hypotheses** để test: `scripts/run_asr_eval.py` (giữ nguyên định dạng) và script mới cho 1 file.

**Đây là refactor giữ nguyên hành vi.** Cùng input và cùng phản hồi LLM giả thì output phải giống hệt trước khi tách.

## Không làm trong plan này

- Không đổi prompt, schema đầu ra, hay logic kiểm entity của audio (để sau, xem plan 07).
- Không ghi gì vào bộ nhớ khách (plan 07, LÀM SAU).
- Không đổi luồng chat, không đổi `run_pipeline`.

## Bối cảnh code hiện tại

| Chỗ | Nội dung |
|---|---|
| `audio/pipeline.py:22` | `from ...perception.pipeline import RecordingTurn, prepare_recording` |
| `audio/pipeline.py:21` | `from ...perception.entities import aggregate_entities, project_entities` (chỉ audio dùng) |
| `audio/pipeline.py:23` | import `_phone_digits, _phone_token, protect_audio_text` từ `perception/audio_text.py` |
| `perception/pipeline.py:62-118` | `RecordingTurn`, `PreparedRecording`, `prepare_recording()` — chỉ audio dùng |
| `perception/pipeline.py:55-59` | `PreparedPerception` — **cả chat và audio dùng** |
| `perception/extract.py:617-741` | `extract_recording_batch()` — chỉ audio dùng |
| `perception/extract.py:27-543` | helper dùng chung: `_unusable`, `_draft_entities`, `_review_drafts`, `_checked_result`, `_response_format`, `_attribute_evidence`, `_dedup_candidates`… |
| `perception/extract.py:566` | `prompt = RECORDING_PERCEPTION_PROMPT if recording_context else PERCEPTION_PROMPT` |
| `prompts/perception.py:43` | `RECORDING_PERCEPTION_PROMPT` (f-string, dùng `BLOCKER_RULES` từ `perception/entity_schema.py`) |
| `api/audio.py` | route `POST /perception/audio`, gọi `get_services(request).audio.process(...)` |
| `api/services.py:42` | tạo `AudioPipeline(...)` |
| `scripts/run_asr_eval.py` | chỉ import `AudioPipeline`, ghi `hypotheses.json` |
| Test dùng code audio | `tests/test_hybrid_extraction.py`, `tests/test_recording_extraction_recovery.py`, `tests/test_perception.py` (các test tên `test_recording_*` dòng ~132, 273–340), `tests/test_audio_pipeline.py`, `tests/test_asr_eval.py` |

Kiểm tra nhanh: không có code chat nào gọi `extract(..., recording_context=True)` hoặc `prepare_and_perceive(..., recording_context=True)`
(đã grep: chỉ `perception/pipeline.py:83,93` khai báo/truyền tham số, không caller nào truyền `True`).

## Ranh giới import (bắt buộc)

Module trong `audio/` **được** import các thư viện lá (thuần, không phụ thuộc luồng):
`agent.contracts`, `guardrails.pii`, `perception.numbers`, `perception.audio_text`, `perception.audio_dates`,
`perception.fallback`, `perception.evidence`, `perception.entity_schema`, `perception.normalize`, `catalog.search`, `llm.*`.

Module trong `audio/` **không được** import: `perception.extract`, `perception.pipeline`, `perception.perceive`,
`prompts.perception`, `agent.nodes.*`, `agent.runtime`, `agent.memory`, `memory.*`.

Module ngoài `audio/` (trừ `api/`, `scripts/`, `tests/`) **không được** import `audio.extract`, `audio.recording`, `audio.prompts`.

## File được sửa / tạo

| File | Việc |
|---|---|
| `audio/prompts.py` (mới) | Chứa `RECORDING_PERCEPTION_PROMPT` (chuyển từ `prompts/perception.py`) |
| `audio/extract.py` (mới) | Bản riêng của extractor ghi âm: `extract_recording_batch()` + các helper nó cần |
| `audio/recording.py` (mới) | `RecordingTurn`, `PreparedTurn`, `PreparedRecording`, `prepare_recording()` |
| `audio/entities.py` (mới) | Chuyển `perception/entities.py` vào đây (chỉ audio dùng) |
| `audio/pipeline.py` | Đổi import sang module audio mới |
| `audio/service.py` (mới) | `AudioService`: lớp mỏng cho API và script gọi |
| `perception/pipeline.py` | Xóa `RecordingTurn`, `PreparedRecording`, `prepare_recording` |
| `perception/extract.py` | Xóa `extract_recording_batch`; `extract()` luôn dùng `PERCEPTION_PROMPT` |
| `prompts/perception.py` | Xóa `RECORDING_PERCEPTION_PROMPT` |
| `perception/entities.py` | Xóa (đã chuyển) |
| `api/audio.py` | Thêm route `/audio/recordings`, giữ `/perception/audio` làm alias |
| `scripts/audio/extract_recording.py` (mới) | Xử lý 1 file → ghi `response.json` + `hypothesis.json` |
| `tests/test_audio_extract.py` (mới), `tests/test_audio_boundary.py` (mới) | Test mới |
| `tests/test_hybrid_extraction.py`, `tests/test_recording_extraction_recovery.py`, `tests/test_perception.py`, `tests/test_audio_pipeline.py` | Sửa import / chuyển test recording |

## Các bước

### Bước 1 — Chụp kết quả trước khi sửa (để so sánh)

Chạy và lưu output test hiện tại:

```
uv run python -m unittest tests.test_hybrid_extraction tests.test_recording_extraction_recovery tests.test_perception tests.test_audio_pipeline tests.test_asr_eval
```

Tất cả phải OK trước khi bắt đầu. Ghi số test vào mô tả PR.

Tạo thêm một **test snapshot** tạm `tests/test_audio_extract.py::RecordingSnapshotTest` trước khi di chuyển code:
- Dùng client giả (copy class `Client` trong `tests/test_hybrid_extraction.py`) trả về một JSON cố định gồm 3 entity
  (`sku`, `budget_vnd`, `blocker`) và 1 `draft_rejections`.
- Gọi `prepare_recording([RecordingTurn("t1", "..."), RecordingTurn("t2", "...")], "rec-1", "2026-10-15", client=..., model="fast", vault=PIIVault())`
  với 2 câu có tiền, SĐT, tên sản phẩm (lấy câu mẫu từ `tests/test_perception.py:274-290`).
- Lưu `prepared.perception.model_dump(mode="json")` và từng `prepared.turns[t].perception.model_dump(mode="json")` làm hằng
  `EXPECTED` trong file test (in ra một lần rồi dán vào).

Test này phải **xanh trước và sau** khi di chuyển. Đây là bằng chứng giữ nguyên hành vi.

### Bước 2 — Tạo `audio/prompts.py`

- Cắt nguyên `RECORDING_PERCEPTION_PROMPT` từ `prompts/perception.py:43` tới hết chuỗi.
- Dán vào `audio/prompts.py`, kèm import mà f-string cần (`from ecommerce_callcenter_agent.perception.entity_schema import BLOCKER_RULES`
  nếu chuỗi dùng `{BLOCKER_RULES}`; đọc chuỗi để biết chính xác biến nào được dùng).
- Docstring đầu file: `"""Prompt riêng của luồng audio offline. Luồng chat không dùng file này."""`

### Bước 3 — Tạo `audio/extract.py`

1. Copy **nguyên văn** từ `perception/extract.py` các thành phần sau (giữ tên, giữ logic, giữ comment):
   `AGENT_SOURCED`, `_SPEAKER_HANDOVER`, `_unusable`, `_literal_value`, `_grounds_candidate_name`, `_fold_alias`,
   `_quantity_values`, `_duration_values`, `_resolve_catalog_sku`, `_ambiguous_brand_only`, `_attribute_evidence`,
   `_dedup_candidates`, `_response_format`, `_draft_entities`, `_overlaps`, `_merge_drafts`, `_review_drafts`,
   `_checked_result`, `extract_recording_batch`.
   **Không** copy `extract()` (là của chat).
2. Sửa import trong file mới:
   - `RECORDING_PERCEPTION_PROMPT` → `from ecommerce_callcenter_agent.audio.prompts import RECORDING_PERCEPTION_PROMPT`.
   - Bỏ import `PERCEPTION_PROMPT`.
   - Trong `extract_recording_batch`, thay `from ecommerce_callcenter_agent.perception.pipeline import PreparedPerception`
     bằng `from ecommerce_callcenter_agent.audio.recording import PreparedTurn` và dùng `PreparedTurn(...)` thay `PreparedPerception(...)`
     (cùng 4 trường, xem bước 4).
   - Các import còn lại phải nằm trong danh sách "được import" ở mục Ranh giới.
3. Docstring đầu file:
   `"""Extractor riêng của luồng audio offline: 1 lần gọi LLM cho mỗi lô lượt. Cố ý tách khỏi perception/extract.py (thiết kế 18.6)."""`
4. **Không** sửa logic ở bước này. Đơn giản hóa (ví dụ bỏ tham số `recording_context` vì luôn `True`) để sang plan 07.

### Bước 4 — Tạo `audio/recording.py`

Di chuyển từ `perception/pipeline.py`:

```python
@dataclass(frozen=True)
class RecordingTurn:            # nguyên văn từ perception/pipeline.py:62-67
    turn_id: str
    text: str
    speaker_id: str = "unknown"
    role: str = "unknown"

@dataclass
class PreparedTurn:             # bản riêng của audio, cùng trường với PreparedPerception
    source_text: str
    canonical_text: str
    perception: PerceptionResult
    vault: PIIVault

@dataclass
class PreparedRecording:        # nguyên văn, nhưng turns: dict[str, PreparedTurn]
    ...

async def prepare_recording(...)  # nguyên văn perception/pipeline.py:97-118,
                                  # đổi import extract_recording_batch sang audio.extract (import ở đầu file, không import trong hàm)
```

### Bước 5 — Chuyển `perception/entities.py` → `audio/entities.py`

- Copy nguyên file, xóa file cũ.
- `grep -rn "perception.entities" src scripts tests` → sửa mọi chỗ sang `audio.entities` (hiện có `audio/pipeline.py:21`, `tests/test_audio_pipeline.py:23`).

### Bước 6 — Sửa `audio/pipeline.py`

- Dòng import `perception.pipeline` → `from ecommerce_callcenter_agent.audio.recording import RecordingTurn, prepare_recording`.
- Dòng import `perception.entities` → `audio.entities`.
- Không đổi gì khác.

### Bước 7 — Dọn phía chat

1. `perception/pipeline.py`: xóa `RecordingTurn`, `PreparedRecording`, `prepare_recording` (và import không còn dùng).
   **Giữ** `PreparedPerception`, `prepare_and_perceive`, `run_pipeline`, `_recent_turn_context`.
2. `perception/extract.py`:
   - Xóa `extract_recording_batch` (dòng 617 tới hết file).
   - Dòng 566 đổi thành `prompt = PERCEPTION_PROMPT`.
   - Import đầu file: `from ecommerce_callcenter_agent.prompts.perception import PERCEPTION_PROMPT` (bỏ `RECORDING_PERCEPTION_PROMPT`).
   - **Giữ** tham số `recording_context` của `extract()` và các helper (fallback vẫn dùng). Không dọn thêm ở plan này.
3. `prompts/perception.py`: xóa `RECORDING_PERCEPTION_PROMPT`; nếu `BLOCKER_RULES` không còn được dùng trong file thì xóa import.
4. `grep -rn "RECORDING_PERCEPTION_PROMPT\|extract_recording_batch\|prepare_recording\|RecordingTurn\|PreparedRecording" src scripts tests`
   → mọi kết quả phải nằm trong `audio/` hoặc `tests/` (đã sửa ở bước 9).

### Bước 8 — `audio/service.py` và API

`audio/service.py`:

```python
class AudioService:
    """Điểm vào duy nhất của luồng audio offline cho API và script. Không chạy agent, tool hay bộ nhớ."""

    def __init__(self, pipeline: AudioPipeline):
        self.pipeline = pipeline

    async def process(self, file: BinaryIO, metadata: AudioMetadata) -> AudioProcessingResult:
        return await self.pipeline.process(file, metadata)
```

`api/services.py`: đổi `Services.audio` thành `AudioService | None`, khởi tạo `AudioService(AudioPipeline(...))`.
(Chỉ đổi kiểu và cách bọc; tham số `AudioPipeline` giữ nguyên.)

`api/audio.py`:
- Tách thân hàm `post_audio` thành `async def _process_upload(request, file, metadata) -> AudioResponse` (giữ nguyên toàn bộ
  validate và bảng lỗi).
- Route mới:
  ```python
  @router.post("/audio/recordings", response_model=AudioResponse, summary="Offline recording: ASR + audio extraction", ...)
  async def post_recording(request, file, metadata): return await _process_upload(request, file, metadata)
  ```
- Route cũ `/perception/audio` gọi cùng `_process_upload`, thêm `deprecated=True` vào decorator.
- `pipeline = get_services(request).audio` vẫn dùng `.process(...)` nên phần còn lại không đổi.
- **HTTP chỉ trả `AudioResponse`** (đã che PII). `ASRHypothesis` (có text thô) **không** trả qua HTTP, giữ như hiện tại.

### Bước 9 — Xuất hypotheses để test

1. `scripts/run_asr_eval.py`: không phải sửa logic (chỉ import `AudioPipeline`). Chạy lại để chắc chạy được (bước 11).
2. Tạo `scripts/audio/extract_recording.py` (chạy local, tin cậy):
   ```
   uv run python scripts/audio/extract_recording.py --file path.wav --recording-id rec-001 --call-date 2026-10-15 --out runs/audio/rec-001
   ```
   - Dựng `Settings.from_env()`, `LocalRecognizer`, `AudioPipeline` giống `run_asr_eval.py:121-142`, bọc trong `AudioService`.
   - `--out` phải là thư mục **chưa tồn tại** (`mkdir(parents=True, exist_ok=False)`), giống `run_asr_eval.py`.
   - Ghi 2 file: `response.json` = `result.response.model_dump(mode="json")`, `hypothesis.json` = `result.hypothesis.model_dump(mode="json")`.
   - In ra `timing` từ response.
   - Tham số `--channel` mặc định `hotline`.

### Bước 10 — Sửa và chuyển test

| Test | Việc |
|---|---|
| `tests/test_recording_extraction_recovery.py` | Đổi import sang `audio.recording`. Nếu có patch/mock tên module `perception.extract` thì đổi sang `audio.extract` |
| `tests/test_hybrid_extraction.py` | Đổi `RecordingTurn, prepare_recording` sang `audio.recording`; `_response_format` sang `audio.extract` |
| `tests/test_perception.py` | **Chuyển** các test recording (`test_recording_money_cannot_invent_a_missing_magnitude`, `test_recording_batch_masks_phone_before_one_request_and_preserves_turns`, `test_recording_batch_injects_candidates_and_accepts_candidate_sku`, `test_recording_canonical_product_name_from_candidate_is_grounded`, `test_recording_batch_attributes_evidence_to_its_own_turn`) sang `tests/test_audio_extract.py`, đổi import. Các test còn lại giữ nguyên |
| `tests/test_audio_pipeline.py` | Đổi import `perception.entities` → `audio.entities`; nếu có patch `perception.pipeline.prepare_recording` thì đổi sang `audio.pipeline.prepare_recording` |
| `tests/test_audio_boundary.py` (mới) | Xem dưới |

`tests/test_audio_boundary.py`:
- Dùng `ast` duyệt mọi file `src/ecommerce_callcenter_agent/audio/*.py`; gom các tên module trong `Import`/`ImportFrom`.
- Assert không có module nào bắt đầu bằng các tiền tố cấm ở mục Ranh giới.
- Duyệt `src/ecommerce_callcenter_agent/**/*.py` ngoài `audio/` và `api/`; assert không import `ecommerce_callcenter_agent.audio.extract`,
  `.audio.recording`, `.audio.prompts`.
- Assert `prompts/perception.py` không còn tên `RECORDING_PERCEPTION_PROMPT`, và `perception/extract.py` không còn `extract_recording_batch`.

`tests/test_audio_extract.py` thêm test API:
- Dùng `fastapi.testclient.TestClient` với app có `Services.audio` là `AudioService` giả (trả `AudioProcessingResult` cố định).
- POST multipart tới `/audio/recordings` và `/perception/audio` → cả hai 200, cùng body.
- Body không chứa khóa `hypothesis`.
  (Xem `tests/test_api_*.py` để biết cách dựng app và services giả đang dùng trong repo.)

### Bước 11 — Chạy kiểm

```
uv run python -m unittest tests.test_audio_extract tests.test_audio_boundary tests.test_hybrid_extraction tests.test_recording_extraction_recovery tests.test_perception tests.test_audio_pipeline tests.test_asr_eval tests.test_perception_wire_schema tests.test_chat_normalize
uv run python -m unittest discover -s tests
```

Nếu máy có model ASR local và thư mục audio, chạy thêm 2 file để chắc script vẫn chạy. Repo hiện chỉ có
`dataset/btc/asr/ground_truth.json`; thư mục audio mặc định `dataset/btc/asr/audio` phải được tải/đặt vào trước (xem `docs/SETUP.md`).
Không có audio thì bỏ qua bước này và ghi rõ trong PR.

```
uv run python scripts/run_asr_eval.py --out runs/01-audio/asr --sample-size 2
uv run python scripts/audio/extract_recording.py --file <một file .wav> --recording-id rec-check --call-date 2026-10-15 --out runs/01-audio/one
```

## Tiêu chí hoàn thành

- [x] `RecordingSnapshotTest` xanh trước và sau khi tách (output giống hệt).
- [x] Toàn bộ `unittest discover`: đạt trừ 4 lỗi có sẵn từ baseline (`test_no_test_leak`, `A2SharedPhoneTests...refusal_is_recorded`, `CLITests...timeout_is_distinguished`, `test_evidence_sanitation`), chạy với `PYTHONUTF8=1 SUDO_MEM0_RUNTIME=0`: 2098 test, 3 failure, 1 error, không lỗi mới sau merge.
- [x] `test_audio_boundary` xanh.
- [x] `/audio/recordings` và `/perception/audio` trả cùng kết quả.
- [x] `scripts/audio/extract_recording.py` ghi được `response.json` + `hypothesis.json` (chạy thật với faster-whisper small + diarization sherpa-onnx trên 1 clip giọng tổng hợp; `hypothesis` không lọt vào `response`). Trên Windows này phải nạp trước `onnxruntime.dll` của venv, vì `System32\onnxruntime.dll` (1.17.1) bị `sherpa_onnx` nạp nhầm.
- [x] `grep` ở bước 7.4 chỉ còn kết quả trong `audio/` và `tests/`.

## Rủi ro

- **Test patch theo đường dẫn module cũ** (`mock.patch("ecommerce_callcenter_agent.perception.extract....")`) sẽ âm thầm không
  patch được. Grep `patch(` trong các test ở bảng bước 10 và sửa đường dẫn.
- **Helper bị trùng ở hai nơi** là đánh đổi có chủ ý (thiết kế 18.6.5). Ghi chú điều này trong docstring của `audio/extract.py`.

# 07 — (LÀM SAU) Audio offline: bản ghi cuộc gọi có cấu trúc và nạp vào bộ nhớ khách

Thiết kế: mục 18.6.1, 18.6.2. **Không thuộc đợt đầu.** Cần plan 01 (audio đã tách) và `04-perceive-luat-extractor-song-song`
(đường ghi bộ nhớ đã ổn định) đã merge. Branch: `feature/07-audio-memory`.

Plan này chia 2 phần, làm theo thứ tự. Phần A không đụng bộ nhớ.

## Phần A — Bản ghi cuộc gọi có cấu trúc (schema riêng của audio)

### Mục tiêu

Đầu ra mới của luồng audio, theo schema thiết kế 18.6.1:
`customer_facts`, `quotes_by_agent`, `blockers`, `commitments`, `objections`, `outcome`, `uncertainties`. Có vai người nói A/C.

### File

| File | Việc |
|---|---|
| `audio/contracts.py` | `CallRecord`, `CustomerFact`, `AgentQuote`, `Blocker`, `Commitment`, `Objection`, `Uncertainty` (Pydantic, `ContractModel`) |
| `audio/roles.py` (mới) | Gán vai A/C cho speaker |
| `audio/prompts.py` | `CALL_RECORD_PROMPT` mới (giữ `RECORDING_PERCEPTION_PROMPT` cho benchmark) |
| `audio/extract.py` | `extract_call_record(turns, call_date, *, client, model, vault) -> CallRecord`; giờ mới được đơn giản hóa helper (bỏ tham số `recording_context` luôn True) |
| `audio/pipeline.py` | `process()` trả thêm `call_record` trong `AudioProcessingResult` |
| `api/audio.py` | `AudioResponse` thêm `call_record` (bản đã che PII) |
| `scripts/audio/extract_recording.py` | Ghi thêm `call_record.json` |

### Các bước chính

1. **Gán vai** (`audio/roles.py`): diarization hiện chỉ cho `speaker_id` (`audio/pipeline.py` ghi rõ "no A/C role is inferred").
   Luật: speaker nói câu chào mở đầu có "em chào", "bên em", "shop", "cửa hàng", hoặc nói giá/SKU nhiều nhất → `A`; speaker còn lại → `C`.
   Không chắc (2 speaker cùng điểm) → mọi lượt `role = "unknown"`, và Phần B **không** ghi fact khách.
   Viết test với transcript mẫu trong `dataset/btc/asr/ground_truth.json` (có `role` A/C trong ground truth để so).
2. **Extractor call record:** một lần gọi LLM theo lô (giữ cơ chế 12 lượt/lô), structured output đúng schema `CallRecord`.
   Kiểm sau khi nhận:
   - `quote` phải là chuỗi con của lượt nguồn (`EvidenceIndex`);
   - `customer_facts` chỉ từ lượt `C`;
   - `quotes_by_agent` chỉ từ lượt `A`, `price_vnd` phải nằm trong `money_values(quote)`;
   - SĐT/tiền không chắc → chuyển sang `uncertainties`.
3. **`outcome`:** luật trên `commitments`/`blockers` (giống W2 ở plan 02): có lời hẹn → `hen_goi_lai`; nhân viên xác nhận đơn → `chot_don`…
4. **Benchmark không đổi:** `run_asr_eval.py` vẫn đo WER/CER/Entity Accuracy trên đường luật hiện có. `call_record` chỉ ghi thêm ra file.

### Test

- Transcript 2 speaker giả → vai đúng; `customer_facts` chỉ từ C; giá nhân viên báo vào `quotes_by_agent`.
- LLM giả trả fact có `quote` không có trong transcript → bị loại.
- HTTP response không chứa SĐT thô.

## Phần B — Nạp vào bộ nhớ khách (cổng ghi của store)

### Mục tiêu

API `POST /audio/recordings` nhận thêm metadata tùy chọn `ingest_memory: true` và `caller_phone`. Khi bật:
`CallRecord` → bộ nhớ khách qua **cổng ghi của store** (L3 → L5), với `source = recording`.

### Điểm nối

Luồng audio **không** import `agent.*`, `memory.*` trực tiếp (giữ test ranh giới của plan 01). Thêm một interface nhỏ ở `audio/`:

```python
class MemoryIngestPort(Protocol):
    def ingest_call_record(self, record: CallRecord, *, customer_ref: str, call_date: str) -> IngestReport: ...
```

Hiện thực port nằm **ngoài** `audio/`, ví dụ `memory/recording_ingest.py`. Nó đổi `CallRecord` thành `MemoryCandidate`
(xem `agent/memory.py: candidates_for_turn` và `memory/extraction.py` để dựng đúng kiểu) rồi gọi `WriteEngine` như W1.
`api/services.py` tiêm port vào `AudioService`.

### Quy tắc ghi (thiết kế 18.6.2)

| Điều kiện | Xử lý |
|---|---|
| `caller_phone` không có, CRM `not_found` mà không đăng ký được, hoặc `ambiguous` | Không ghi, báo lý do trong `IngestReport` |
| Khách mới | Đăng ký qua `crm.register_customer` (plan 02-crm-overlay) |
| Fact | `source = recording`, mức xác nhận `STATED`; **mâu thuẫn với fact mới hơn từ chat/call thì fact mới thắng** (đối chiếu `observed_on`) |
| `quotes_by_agent` | Vào `quote_history` có ngày của cuộc ghi âm |
| Episode | Mở + đóng một episode `channel = recording_upload`, `summary_text` theo template W2, `outcome` của record |

### Test

- Upload ghi âm cuộc 1 (record giả) với `ingest_memory=true` → chạy runtime cuộc 2 bằng chat cùng SĐT → Brief có sản phẩm, giá đã báo
  và blocker của cuộc ghi âm.
- Ghi âm có fact `room_area_m2=20`, chat mới hơn nói 25 → Profile giữ 25.
- Vai `unknown` → không ghi fact khách.

### Kịch bản demo

Upload ghi âm cuộc 1 → khách nhắn chat cuộc 2 → Call Brief tiếp nối đúng. Đây là bằng chứng cho Case 3 của đề.

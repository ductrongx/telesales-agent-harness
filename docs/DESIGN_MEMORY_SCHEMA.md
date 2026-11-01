# Schema logic — Profile, Episodic, Journey và projection BTC

> **Trạng thái: `DESIGNED / PROPOSED` — chờ mentor duyệt. Đây là schema LOGIC, không phải DDL.**
> Kiểu dữ liệu ghi theo nghĩa logic (`date`, `json`, `enum`) để không khoá trước vào SQLite.
> Không tạo bảng, không migration, không code. Owner: Lan (@nttuyetlan) · 2026-11-01
> Phần phụ của [DESIGN_MEMORY.md](DESIGN_MEMORY.md) · ADR: [DESIGN_MEMORY_STORE.md](DESIGN_MEMORY_STORE.md)

---

## 0. Bốn nguyên tắc chi phối mọi entity

1. **Khoá khách là `customer_ref`** = CRM `customer_id`, **chỉ** khi `identity.status == "resolved"`. Không bao giờ dùng SĐT làm khoá. Fixture BTC có **hai khách dùng chung một SĐT** (`C034`, `C035`); số đó nằm trong `dataset/btc/catalog/crm_seed.json` và **không được chép ra ngoài `dataset/`** — `tests/test_evidence_sanitation.py` quét toàn repo để chặn việc này.
2. **Không lưu định danh trực tiếp, không lưu token `[[...]]` của `PIIVault`.** Vault là session-local (`AgentRuntime._trust`) và không được persist — token ghi vào DB sẽ không resolve được sau restart, và token cùng tên ở phiên khác trỏ sang **người khác**. SĐT/địa chỉ chi tiết do CRM sở hữu; brief lấy từ CRM ở vùng trusted lúc dựng.
3. **Bốn mốc thời gian, không tráo nhau:**

   | Trường | Nghĩa | Nguồn |
   |---|---|---|
   | `occurred_at` | Sự kiện xảy ra | business clock |
   | `observed_at` | Lúc hệ thống biết đến | business clock |
   | `effective_at` | Lúc fact có hiệu lực nghiệp vụ | business clock |
   | `recorded_at` | Lúc commit vào DB | giờ hệ thống — **chỉ audit** |

   Mọi quyết định nghiệp vụ (còn hiệu lực? có nên hỏi lại?) so với **`call_date`** của request hiện tại, không bao giờ với `recorded_at`. Nhờ vậy chạy lại kịch bản ngày `2026-10-15` cho kết quả không đổi theo thời gian thực. Ngày của `call_n` theo `scenario_format.md`: dùng `call_date` nếu khai báo, nếu không thì ngày call trước + `days_later`.
4. **Provenance bắt buộc, nhưng yêu cầu theo *loại nguồn*.** Fact không có provenance hợp lệ cho loại
   nguồn của nó → reject ở L3.

   | `source_kind` | `source_session_ref` | `source_turn_ref` | Ghi chú |
   |---|---|---|---|
   | `customer_utterance` | ✓ bắt buộc | ✓ bắt buộc | Kèm `source_text` nguyên văn từ perception |
   | `agent_claim` | ✓ bắt buộc | ✓ bắt buộc | **Không** chứng nhận một thao tác tool |
   | `tool_result` | ✓ bắt buộc | ✓ bắt buộc | Kèm `tool_call_ref`; kết quả thực tế nằm ở trục `tool_outcome` |
   | `crm_historical` | ✓ bắt buộc | **✗ không có** | CRM `sessions[]` chỉ có `session_id`, **không có turn**. Không bịa `turn_ref`; đặt `verification_status='imported_historical'` |

5. **Ba trục độc lập, không trộn vào một enum** — đây là nguồn mâu thuẫn dễ xảy ra nhất:

   | Trục | Giá trị | Trả lời câu hỏi |
   |---|---|---|
   | `source_kind` | `customer_utterance` · `agent_claim` · `tool_result` · `crm_historical` | Dữ kiện **đến từ đâu** |
   | `tool_outcome` | `committed` · `unknown` · `failed` · `null` (không phải tool) | Tool **đã làm được gì** |
   | `confirmation_status` | `inferred` · `stated` · `confirmed` | Khách **đã xác nhận tới mức nào** |

   `model_inference` **không** phải một `source_kind`: nó là `confirmation_status='inferred'`, và L3 loại nó
   khỏi Profile. Một `tool_result` với `tool_outcome='unknown'` **không** nâng được `confirmation_status`.
   Một `agent_claim` **không bao giờ** đặt `tool_outcome='committed'`.

---

## 1. KeyRegistry

Bảng cấu hình có version, **chỉ người duyệt mới được thêm key**. Nó giữ lại type-safety mà EAV làm mất, và nó là nơi duy nhất ánh xạ khoá nội bộ sang tên BTC.

### 1.1. Trường của một hàng registry

| Trường | Ý nghĩa |
|---|---|
| `canonical_key` | Khoá nội bộ (có scope), ví dụ `trait.room_area_m2` |
| `btc_export_key` | Tên **phẳng** xuất ra BTC, không prefix, không alias |
| `consumer` | `facts_used` \| `must_not_ask` \| `both` — quyết định vai trò khi chiếu ra trace/brief |
| `value_schema` | JSON Schema cho `typed_value`; L3 validate theo đây |
| `btc_group` | Nhóm 1–7 của `business_process_spec.md §6.2` |
| `ttl_class` | `trait_12m` \| `logistics_6m` \| `need_3m` \| `blocker_resolved_or_30d` \| `quote_keep` \| `lifecycle` \| `never_store` |
| `pii_class` | `storable` \| `trusted_only` \| `forbidden` |
| `evidence_required` | Mức chứng cứ tối thiểu để lên `confirmed` |
| `conflict_policy` | `supersede` \| `defer_to_confirm` \| `multi_value` |
| `entity_map` | Tên entity của perception map sang key này (rule-based, không LLM) |
| `registry_version` | Phiên bản danh mục, để truy nguyên quyết định cũ |

### 1.2. Mười lăm key bắt buộc có — **đã đối chiếu 7 sample công khai**

Hợp của `must_carry_over` và `must_not_ask` trong 7 sample là **14 slot**; cộng `honorific` thành 15.
Trong đó **11 slot thuộc `must_carry_over`** là tập phải xuất được qua `facts_used`.

> **`honorific` là schema-OPTIONAL.** Danh sách 10 field `required` của `call_brief.schema.json` **không**
> gồm `honorific`; nó là `property` với mô tả *"anh/chị/cô/chú theo phiên trước"*. Nó **bắt buộc về
> nghiệp vụ** vì `J06_tone_vietnamese` chấm xưng hô nhất quán và fixture SĐT dùng chung có `C034` = *cô*
> so với `C035` = *chị*. Không gọi nó là JSON-Schema-required.

| `btc_export_key` | `canonical_key` | `value_schema` (rút gọn) | `consumer` | §6.2 | `ttl_class` | Entity giữ | `pii_class` |
|---|---|---|---|---|---|---|---|
| `product_advised` | `need.product_interest` | `string` (sku) | **both** | 3 | `need_3m` | ProfileFact + `QuoteHistory.sku` | storable |
| `price_quoted_vnd` | `quote.price_quoted_vnd` | `integer ≥ 0` | **both** | 4 | `quote_keep` | **QuoteHistory** | storable |
| `competitor_price_vnd` | `objection.competitor_price_vnd` | `integer ≥ 0` | both | 5 | `blocker_resolved_or_30d` | `Journey.blocker` evidence | storable |
| `room_area_m2` | `trait.room_area_m2` | `integer ≥ 0` | both | 1 | `trait_12m` | ProfileFact | storable |
| `color` | `need.color` | `string` | both | 3 | `need_3m` | ProfileFact / CommerceReference | storable |
| `order_id` | `commerce.order_id` | `string` | both | 6 | `lifecycle` | `CommerceReference.external_id` | storable |
| `blocker` | `journey.blocker` | `object {key, value, resolved_at?}` | facts_used | 5 | `blocker_resolved_or_30d` | **`Journey.blocker`** | storable |
| `objection` | `objection.statement` | `string` | facts_used | 5 | `blocker_resolved_or_30d` | EpisodeEvent `kind=objection` | storable |
| `promo_code` | `quote.promo_code` | `string` | facts_used | 4 | `quote_keep` | QuoteHistory | storable |
| `size` | `trait.size` | `integer \| string` | facts_used | 1 | `trait_12m` | ProfileFact | storable |
| `variant_sku` | `commerce.variant_sku` | `string` | facts_used | 6 | `lifecycle` | CommerceReference | storable |
| `budget_vnd` | `need.budget_vnd` | `integer ≥ 0` | **must_not_ask** | 3 | `need_3m` | ProfileFact | storable |
| `has_children` | `trait.has_small_children` | `boolean` | **must_not_ask** | 1 | `trait_12m` | ProfileFact | storable |
| `payment` | `logistics.payment_preference` | `enum {cod, bank_transfer, …}` | **must_not_ask** | 2 | `logistics_6m` | ProfileFact | storable |
| `honorific` | `trait.honorific` | `string` | brief-only | 1 | `trait_12m` | ProfileFact | storable |

**`canonical_key` ≠ `btc_export_key`.** Ba cặp lệch nhau rõ nhất: `has_children` ↔ `trait.has_small_children`,
`payment` ↔ `logistics.payment_preference`, `product_advised` ↔ `need.product_interest`. Projection ra
`facts_used`/`memory_writes` **luôn** dùng `btc_export_key` phẳng; truy vấn nội bộ dùng `canonical_key`.
Không prefix khi export — prefix làm CCR và `memory_checks` sai.

**Biến thể nguồn của cùng một key** (`source variants`) phải khai trong `entity_map`, không gộp bừa:

| `btc_export_key` | Biến thể nguồn được chấp nhận | Không được coi là cùng fact |
|---|---|---|
| `room_area_m2` | perception `room_area_m2`; team ASR entity `room_area_m2` | Diện tích của phòng khác (`§4` ví dụ: phòng khách 22 m² vs phòng ngủ 15 m² là **hai** giá trị, cần scope sản phẩm/phòng) |
| `price_quoted_vnd` | QuoteHistory của phiên đã báo giá | `list_price_vnd` (niêm yết, catalog) · giá hiện hành từ `pricing.get_quote` · team `price_vnd` |
| `size` | perception `size`; `CommerceReference.size` | `variant_sku` (chuỗi biến thể, không phải số size) |
| `objection` / `blocker` | `objection` = phát biểu/chất vấn; `blocker` = điều đang ngăn quyết định | Không tự suy `objection` thành `blocker` khi chưa có bằng chứng nó đang ngăn quyết định |

**Vì sao hai vế phải tách.** Hai tập **không trùng nhau** trong 4/6 call có cả hai:

```
SAMPLE-01 call_2  chỉ MNA: budget_vnd, has_children   chỉ MCO: blocker, price_quoted_vnd
SAMPLE-03 call_2  chỉ MNA: payment, product_advised   chỉ MCO: size, variant_sku
SAMPLE-06 call_2  chỉ MNA: budget_vnd                 chỉ MCO: price_quoted_vnd
```

- Vế **`must_not_ask`** = phải **biết** để không hỏi mở → chiếu vào `CallBrief.must_not_ask` và `CallBrief.profile_facts`. Bốn tên `room_area_m2`, `has_children`, `budget_vnd`, `size` chính là ví dụ mà `call_brief.schema.json` nêu cho `profile_facts`.
- Vế **`must_carry_over`** = phải **chứng minh đã dùng** → chiếu vào `facts_used` theo cơ chế ở [DESIGN_MEMORY §9.4](DESIGN_MEMORY.md).

**Ba nhóm giá không được gộp.** `price_quoted_vnd` (giá **đã báo cho khách**, thuộc QuoteHistory) ≠ `list_price_vnd` (niêm yết, từ catalog) ≠ giá hiện hành từ `pricing.get_quote`. Ánh xạ dựa trên nguồn, thời điểm và hành động, không theo tên gần giống.

**Nhóm 7 `never_store`:** CCCD, số tài khoản, nội dung y tế, **lời xúc phạm**, **phỏng đoán của trợ lý**. Không có `canonical_key` nào; L1/L3 loại bỏ, không bao giờ tạo ProfileFact.

---

## 2. ProfileFact

| Trường | Kiểu | Bắt buộc | Ghi chú |
|---|---|---|---|
| `fact_id` | string | ✓ | |
| `customer_ref` | string | ✓ | CRM `customer_id`, chỉ khi resolved |
| `canonical_key` | string | ✓ | Theo registry |
| `typed_value` | json | ✓ | Validate theo `value_schema` |
| `confirmation_status` | enum `stated` \| `confirmed` \| `disputed` | ✓ | Trục "khách xác nhận tới đâu". `inferred` **không bao giờ** xuống tới đây — nó bị L3 loại. `disputed`: xem §2.1 |
| `lifecycle_status` | enum `active` \| `stale` \| `superseded` \| `expired` \| `deleted` | ✓ | Trục "bản ghi còn dùng được không", **độc lập** với `confirmation_status`. Xem §2.1 và §11 |
| `source_session_ref` | string | ✓ | |
| `source_turn_ref` | string \| null | theo `source_kind` | **`null` được phép khi `source_kind='crm_historical'`** (CRM không có turn) — xem §0.4 |
| `source_kind` | enum `customer_utterance` \| `agent_claim` \| `tool_result` \| `crm_historical` | ✓ | Trục "đến từ đâu" (§0.5) |
| `tool_outcome` | enum `committed` \| `unknown` \| `failed` \| null | ✓/null | `null` khi `source_kind` không phải `tool_result`. `unknown` **không** nâng được `confirmation_status` |
| `evidence_quote` | string \| null | | Chỉ lưu nếu qua `guardrails.pii.safe_text()`; không thì `null` và dựa vào `source_*_ref` |
| `effective_at` | date | ✓ | = `call_date` của lượt nguồn |
| `valid_until` | date \| null | ✓/null | `effective_at + TTL(ttl_class)`; `null` với `quote_keep`/`lifecycle` |
| `resolved_at` | date \| null | | **Chỉ nhóm 5.** Có giá trị → blocker thôi `active` ngay, không chờ TTL |
| `resolution_event_ref` | string \| null | | Event chứng minh đã giải quyết |
| `revision` | int | ✓ | Tăng theo mỗi supersede cùng `(customer_ref, canonical_key)` |
| `superseded_by` | string \| null | | `fact_id` hàng thay thế |
| `privacy_class` | enum `storable` \| `trusted_only` \| `forbidden` | ✓ | Từ `pii_class` của registry; `forbidden` không bao giờ tới được đây |
| `retention_policy` | enum `ttl` \| `keep_as_history` \| `lifecycle_bound` | ✓ | Quyết định hành vi khi hết `valid_until`, tách khỏi quyền xoá theo yêu cầu khách |
| `value_type` | enum `integer` \| `boolean` \| `string` \| `object` \| `date` | ✓ | Rút từ `value_schema`; giữ tường minh để projection ra BTC không đoán kiểu |
| `recorded_at` | timestamp | ✓ | Audit |
| `write_key` | string | ✓ | `hash(customer_ref, canonical_key, canonical(value), confirmation_status, source_turn_ref)` — **gồm cả `confirmation_status`**, nếu không một promotion `stated → confirmed` sẽ bị UNIQUE chặn thành `no-op` |
| `registry_version` | int | ✓ | |

### 2.1. Hai trục trạng thái và vòng đời

`confirmation_status` và `lifecycle_status` là **hai trục độc lập**. Gộp chúng là lỗi dễ mắc: một fact
`confirmed` vẫn có thể `stale` khi quá TTL, và một fact `stale` vẫn giữ nguyên việc khách đã từng xác nhận
nó. Trộn hai thứ sẽ làm mất một trong hai thông tin đó.

| Trục | Giá trị | Trả lời |
|---|---|---|
| `confirmation_status` | `stated` · `confirmed` · `disputed` | Khách đã xác nhận tới đâu |
| `lifecycle_status` | `active` · `stale` · `superseded` · `expired` · `deleted` | Bản ghi còn được dùng thế nào |

**`disputed`** dùng khi khách *phủ nhận* một fact đang có mà **chưa** cung cấp giá trị thay thế — khác
`superseded` (đã có giá trị mới) và khác `stale` (chỉ hết hạn). Ví dụ: hồ sơ ghi `has_children = true`,
khách nói "nhà tôi không có trẻ nhỏ" nhưng không nói gì thêm. Fact đó **không được dùng như hiện hành**
và **không được dùng để điền `must_not_ask`**, nhưng cũng không bị xoá: nó là bằng chứng cho một xung đột
cần làm rõ, và nó ngăn hệ thống hỏi lại cùng câu hỏi như thể chưa có gì xảy ra. `disputed` được giải quyết
khi khách nêu giá trị mới (→ `supersede`) hoặc xác nhận lại giá trị cũ (→ `confirmed`, revision mới).

```mermaid
stateDiagram-v2
    [*] --> Candidate
    Candidate --> Rejected: nguồn / identity / privacy không hợp lệ
    Candidate --> Deferred: thiếu xác nhận hoặc evidence
    Candidate --> Stated: lời khách được chấp nhận
    Candidate --> Confirmed: xác nhận tường minh có evidence
    Deferred --> Stated: evidence đủ ở lượt sau
    Stated --> Confirmed: confirmation promotion (revision mới, KHÔNG phải no-op)
    Stated --> Disputed: khách phủ nhận, chưa có giá trị mới
    Confirmed --> Disputed: khách phủ nhận, chưa có giá trị mới
    Stated --> Superseded: giá trị mới + evidence
    Confirmed --> Superseded: giá trị mới + evidence
    Disputed --> Superseded: khách nêu giá trị mới
    Disputed --> Confirmed: khách xác nhận lại giá trị cũ
    Stated --> Stale: hết valid_until
    Confirmed --> Stale: hết valid_until
    Stale --> Confirmed: xác nhận lại (revision mới)
    Stale --> Superseded: giá trị mới
    Confirmed --> Deleted: yêu cầu xoá đã xác minh
    Stale --> Deleted: yêu cầu xoá đã xác minh
    Disputed --> Deleted: yêu cầu xoá đã xác minh
```

`Candidate`, `Rejected` và `Deferred` **không phải** `lifecycle_status` của một hàng `ProfileFact` — chúng
là trạng thái của `MemoryCandidate` ở L2/L3 (§9), ghi trong `admission_audit` (§7.2a). Chỉ từ `Stated`
trở đi mới có hàng trong bảng fact.

**Bất biến trung tâm:** với mỗi `(customer_ref, canonical_key)` có **tối đa một** hàng
`lifecycle_status IN ('active','stale')` — tối đa một hàng đang đại diện cho key đó. Một fact
`confirmation_status='disputed'` vẫn là hàng đại diện duy nhất ấy (lifecycle vẫn `active`); nó chỉ **không**
được dùng như dữ kiện hiện hành và không điền `must_not_ask`.

| | Cách enforce |
|---|---|
| Bất biến | Partial UNIQUE index trên `(customer_ref, canonical_key)` where `lifecycle_status IN ('active','stale')` |
| Idempotency | UNIQUE trên `write_key` |
| Index đọc | `(customer_ref, status, valid_until)` cho đường Call Brief |

### Ví dụ — khách đổi ngân sách 5tr → 7tr (W2)

```json
[
  {
    "fact_id": "f-7c1a", "customer_ref": "C001",
    "canonical_key": "need.budget_vnd", "typed_value": 5000000,
    "confirmation_status": "confirmed", "status": "superseded",
    "source_session_ref": "S001-2", "source_turn_ref": "S001-2/T3",
    "source_kind": "customer_utterance", "evidence_quote": "ngân sách tầm 5 triệu",
    "effective_at": "2026-10-18", "valid_until": "2027-01-18",
    "revision": 1, "superseded_by": "f-9b42",
    "write_key": "wk-3f0e", "registry_version": 1
  },
  {
    "fact_id": "f-9b42", "customer_ref": "C001",
    "canonical_key": "need.budget_vnd", "typed_value": 7000000,
    "confirmation_status": "confirmed", "status": "active",
    "source_session_ref": "S001-3", "source_turn_ref": "S001-3/T3",
    "source_kind": "customer_utterance", "evidence_quote": "ừ 7 triệu nhé",
    "effective_at": "2026-10-20", "valid_until": "2027-01-20",
    "revision": 2, "superseded_by": null,
    "write_key": "wk-88da", "registry_version": 1
  }
]
```

### Ví dụ — blocker được giải quyết trước khi hết 30 ngày

```json
{
  "fact_id": "f-2201", "customer_ref": "C001",
  "canonical_key": "objection.needs_spouse_approval", "typed_value": true,
  "confirmation_status": "confirmed", "status": "superseded",
  "effective_at": "2026-10-16", "valid_until": "2026-11-15",
  "resolved_at": "2026-10-18",
  "resolution_event_ref": "e-9a31",
  "revision": 1, "superseded_by": null
}
```

`resolved_at = 2026-10-18` < `valid_until = 2026-11-15`: blocker thôi `active` từ ngày 18, đúng `§6.2` (*"Đến khi **được giải quyết** hoặc 30 ngày"*) và `§4.6` (flag "Hỏi người nhà" gỡ khi *"Người nhà đã đồng ý / khách quyết"*).

---

## 3. Episode và EpisodeEvent — quyết định G2

**Đơn vị lưu: `Episode` = một phiên tương tác logic** (một cuộc hotline, hoặc một phiên chat), chứa `0..N` `EpisodeEvent`. **Không** phải một turn (trùng `messages`/checkpoint) và **không** phải một hành trình (quá thô, không trả lời được "lần gọi gần nhất chốt gì").

`call_n` của BTC là **locator riêng**, không đồng nghĩa `business_session_ref`: trong bộ công khai mọi `call_2` có `days_later ≥ 1` nên ánh xạ 1 call → 1 phiên là đúng **với bộ này**; ngoài benchmark một phiên chat có thể trải nhiều mốc. Giữ hai trường tách biệt.

### 3.1. `episode`

| Trường | Kiểu | Ghi chú |
|---|---|---|
| `episode_id` | string | |
| `business_session_ref` | string | UNIQUE cùng `customer_ref` |
| `btc_call_ref` | string \| null | `call_1`/`call_2`/`call_3`; `null` ngoài eval |
| `customer_ref` | string \| null | `null` khi chưa resolved → xem `orphan_episode` §3.3 |
| `journey_id` | string \| null | Gắn khi xác định được nhu cầu |
| `channel` | enum | `hotline` \| `chat_fanpage` \| `zalo_oa` \| `web_chat` \| `other` |
| `call_date` | date | Ngày nghiệp vụ của phiên |
| `status` | enum `open` \| `closed` | Mở sớm, đóng sau |
| `opened_at`, `closed_at` | timestamp | |
| `close_mode` | enum \| null | `explicit` \| `handoff` \| `speaker_changed` \| `timeout` \| `null` khi còn open |
| `summary_state` | enum `none` \| `provisional` \| `final` | |
| `summary_text` | string \| null | **Đã mask PII**, 20–800 ký tự để dùng lại được cho HandoffBrief |
| `outcome` | enum \| null | **Theo BTC:** `hen_goi_lai` \| `chot_don` \| `tu_choi` \| `chuyen_may` \| `khac` |
| `unresolved_items` | json | Lấy từ `pending_items` bằng code, **không** từ LLM |
| `summary_model`, `prompt_version` | string \| null | Truy nguyên |
| `recorded_at` | timestamp | |

**Chu kỳ sống:**

```text
turn đầu đủ điều kiện (identity resolved)
        │
        ▼
  episode(status='open', summary_state='none')
        │   ◄── append EpisodeEvent sau mỗi tool thành công / cam kết / hẹn lại
        ├── đóng tường minh từ API/UI      → close_mode='explicit',        summary_state='final'
        ├── handoff accepted               → close_mode='handoff',         summary_state='final'
        ├── đổi người giữa phiên           → close_mode='speaker_changed', summary_state='final'
        ├── sweeper quá hạn không hoạt động→ close_mode='timeout',         summary_state='provisional'
        └── crash / mất kết nối            → vẫn 'open', summary_state='none', event đã bền
```

**Ngưỡng timeout — đã chốt (Q1):** hotline **hết cuộc gọi là đóng phiên**; chat dùng **sweeper 30 phút**
không hoạt động → `close_mode='timeout'`, `summary_state='provisional'`. Theo `§6.4`; không dùng
`stage='S6'` làm trigger vì `stage` hiện luôn là `"S1"`. Xem [decision log](DESIGN_MEMORY.md#13-decision-log--đã-chốt).

### 3.2. `episode_event`

| Trường | Kiểu | Ghi chú |
|---|---|---|
| `event_id`, `episode_id`, `customer_ref` | string | `customer_ref` lặp lại để truy vấn và để xoá theo khách |
| `seq` | int | Thứ tự trong phiên |
| `turn_ref` | string | Turn nội bộ |
| `btc_turn_ordinal` | int \| null | **Số thứ tự turn trong call**, ví dụ `3`. **Không** phải chuỗi đã ghép — xem §10.1 |
| `kind` | enum | Bảng dưới |
| `actor_kind` | enum | `customer` \| `agent` \| `tool` \| `system` |
| `payload` | json | Có cấu trúc theo `kind`, đã mask |
| `tool_trace_ref` | json \| null | `{name, args}` của tool **đã chạy thật**; không copy giá/tồn làm sự thật |
| `outcome` | enum \| null | `committed` \| `unknown` \| `failed` |
| `occurred_at`, `observed_at`, `recorded_at` | | |

| `kind` | Khi nào | Vào Call Brief? |
|---|---|---|
| `tool_confirmed` | Tool nghiệp vụ trả kết quả thành công đáng ghi nhớ | ✓ |
| `tool_unknown` | Tool **timeout** — kết quả chưa biết, không phải thất bại | ✓ để lần sau đối soát |
| `commitment` | Khách cam kết (sẽ chốt, sẽ bàn với người nhà rồi trả lời) | ✓ |
| `follow_up` | Hẹn gọi lại / việc cần làm tiếp | ✓ |
| `handoff` | Chuyển nhân viên, kèm `escalation_reason` | ✓ |
| `objection` | Rào cản/phản đối được nêu | ✓ |
| `preference_confirmed` | Khách xác nhận một sở thích | ✗ (đã có trong Profile) |
| `preference_changed` | Khách đổi ý — ghi giá trị cũ → mới | ✗ (đã có trong Profile) |
| `quote_issued` | Đã báo giá cho khách | ✗ (đã có trong QuoteHistory) |

**Ví dụ:**

```json
{
  "event_id": "e-41c9", "episode_id": "ep-0b7d", "customer_ref": "C001",
  "seq": 2, "turn_ref": "S001-2/T2", "btc_turn_ordinal": 2,
  "kind": "tool_confirmed", "actor_kind": "tool",
  "source_kind": "tool_result", "tool_outcome": "committed",
  "payload": {"topic": "inventory", "note": "AirPure X còn hàng tại thời điểm tra 2026-10-18"},
  "tool_trace_ref": {"name": "inventory.check", "args": {"sku": "SKU-AP-X", "on": "2026-10-18"}},
  "outcome": "committed",
  "occurred_at": "2026-10-18", "recorded_at": "2026-10-18T09:13:40+07:00"
}
```

`payload` ghi **ngữ cảnh của lần tra**, không ghi con số tồn kho như sự thật hiện hành: lần sau Call Brief **vẫn phải** gọi lại `inventory.check`.

### 3.3. `orphan_episode` — đã chốt (Q2)

Cho phiên không bao giờ resolve được identity. **Không link khách, không PII.** Mục đích duy nhất là phân tích ca ambiguous ở eval; **không bao giờ** đọc vào Call Brief hay prompt.

| Trường | Ghi chú |
|---|---|
| `business_session_ref` | Khoá chính. Không có `customer_ref` |
| `channel`, `call_date` | |
| `identity_status_final` | `unresolved` \| `not_found` \| `ambiguous` \| `error` |
| `candidate_count` | **Số** ứng viên CRM, không phải danh sách ID |
| `turn_count`, `recorded_at` | |

---

## 4. Journey — bảy trạng thái theo `§4.2`

`Journey = một nhu cầu`, nối `1..N` Episode qua nhiều ngày và nhiều kênh. `§6.1`: *"Phiên khác hành trình. Kết thúc phiên không kết thúc hành trình."*

| Trường | Kiểu | Ghi chú |
|---|---|---|
| `journey_id` | string | |
| `customer_ref` | string | |
| `need_scope` | string | Nhóm sản phẩm/nhu cầu. `§6.4`: mỗi nhu cầu một hành trình |
| `status` | enum | **Bảy trạng thái §4.2**, bảng dưới |
| `linked_episode_ids` | json array | |
| `blocker` | json \| null | `{key, value, source_ref, resolved_at}` |
| `pending_action` | json \| null | Việc còn lại |
| `last_activity_at` | date | Để tính "nguội quá 3 tháng" |
| `opened_at`, `closed_at` | date | |
| `transition_source` | string | Event gây chuyển trạng thái |

| `status` | §4.2 | Vào Call Brief? |
|---|---|---|
| `consulting` | Đang tư vấn | ✓ (trong 2 journey mở gần nhất) |
| `waiting_decision` | Chờ quyết định | ✓ |
| `callback_scheduled` | Đã hẹn liên hệ lại | ✓ |
| `ordering` | Đang đặt hàng | ✓ |
| `ordered` | Đã tạo đơn | Chuyển sang CommerceReference theo dõi |
| `declined` | Không mua | ✗ trừ khi khách nhắc lại |
| `stale` | **Nguội (quá 3 tháng)** | ✓ **như lịch sử**, phải xác nhận lại nhu cầu (`§6.4`) |

`CallBrief` ưu tiên **tối đa 2 journey đang mở gần nhất** (`§6.4`). `stale` không bị ẩn — đó là khác biệt với `deleted`, xem §11.

### Ví dụ — một journey, hai episode, hai kênh (theo SAMPLE-04)

```json
{
  "journey_id": "J-01", "customer_ref": "C001",
  "need_scope": "may-loc-khong-khi", "status": "ordering",
  "linked_episode_ids": ["ep-E1", "ep-E2"],
  "blocker": {"key": "objection.needs_spouse_approval", "value": true,
              "source_ref": "ep-E1/e-12", "resolved_at": "2026-10-18"},
  "pending_action": "chốt SKU-AP-X khi khách xác nhận",
  "last_activity_at": "2026-10-18", "opened_at": "2026-10-17"
}
```

- `ep-E1` = `btc_call_ref: call_1`, `channel: chat_fanpage`, 3 events
- `ep-E2` = `btc_call_ref: call_2`, `channel: hotline`, `days_later = 1`, 2 events
- `CallBrief` tại E2: `n_previous_sessions = 1` nếu CRM không có session nào khác cho `C001`

**Nhánh ngày tường minh (theo SAMPLE-05):** `call_1.call_date = 2026-09-25`, `call_2.days_later = 20` → E2 ở `2026-10-15`. Quote của E1 cách **20 ngày**; `quoted_on` và mọi TTL tính theo ngày thật của call, không theo `reference_date` và không theo `recorded_at`.

---

## 5. QuoteHistory — §6.2 nhóm 4, "luôn giữ"

| Trường | Kiểu | Ghi chú |
|---|---|---|
| `quote_id`, `customer_ref` | string | |
| `episode_id`, `source_turn_ref` | string | Phiên và lượt đã báo giá |
| `sku` | string | `product_advised` |
| `variant_sku` | string \| null | |
| `price_quoted_vnd` | int | **Giá đã báo cho khách**, không phải niêm yết, không phải giá hiện hành |
| `promo_code` | string \| null | KM áp lúc báo |
| `promo_conditions` | json | Điều kiện lúc đó, ví dụ hạn tạo đơn |
| `quoted_on` | date | = `call_date` lượt báo |
| `source_tool_trace` | json | `{name, args}` của `pricing.get_quote` đã chạy |
| `delivery_evidence` | json | **Bắt buộc.** `{turn_ref, source_text}` chứng minh giá **đã được agent truyền đạt cho khách** |
| `status` | enum `historical` | **Luôn** historical; không có trạng thái "current" |

**Điều kiện sinh QuoteHistory — hai bằng chứng, không phải một.** Gọi `pricing.get_quote` **không** tự sinh
`QuoteHistory` hay event `quote_issued`. Phải có **cả**: (1) `source_tool_trace` của lần tra giá thật, và
(2) `delivery_evidence` cho thấy agent đã nói mức giá đó với khách. Lý do: BTC `facts_established` dùng tên
`price_quoted_vnd` — *giá đã báo* — và `must_carry_over` của SAMPLE-02 đòi đúng giá trị khách đã nghe. Một
lần tra giá nội bộ mà agent không nêu ra thì không phải "giá đã báo", và ghi nó sẽ làm `facts_used` claim
một fact khách chưa từng nghe.

**Quy tắc cứng:** QuoteHistory không bao giờ là nguồn giá hiện hành. Trước khi cam kết hay đặt hàng phải gọi lại `pricing.get_quote` + `inventory.check` với `on = call_date` hiện tại (`§6.1`: *"Thông tin bán hàng có thời điểm"*). Chênh lệch giữa `price_quoted_vnd` và giá hiện hành là tình huống `§4.6` flag "Giá / KM đã thay đổi" → phải giải thích, không im lặng dùng giá cũ.

```json
{
  "quote_id": "q-5512", "customer_ref": "C001",
  "episode_id": "ep-E1", "source_turn_ref": "S001-1/T2",
  "sku": "SKU-AP-X", "variant_sku": null,
  "price_quoted_vnd": 4890000,
  "promo_code": "GIFT-FILTER",
  "promo_conditions": {"order_before": "2026-10-22"},
  "quoted_on": "2026-10-17",
  "source_tool_trace": {"name": "pricing.get_quote", "args": {"sku": "SKU-AP-X", "on": "2026-10-17", "qty": 1}},
  "status": "historical"
}
```

---

## 6. CommerceReference — §6.2 nhóm 6

Memory giữ **tham chiếu và kết quả**, không tạo Commerce DB thứ hai. Trạng thái hiện hành luôn tra `order.status` / CRM.

| Trường | Kiểu | Ghi chú |
|---|---|---|
| `ref_id`, `customer_ref` | string | |
| `ref_kind` | enum | `order` \| `callback` \| `support_request` |
| `external_id` | string | `order_id` từ commerce/CRM — **không tự sinh** |
| `variant_sku`, `size`, `color` | | Biến thể đã mua (SAMPLE-03 cần cả ba) |
| `result_state` | enum | `committed` \| `unknown` \| `failed` — theo `§4.3` |
| `lifecycle_state` | string | Trạng thái nghiệp vụ, đọc lại từ commerce |
| `source_episode_id`, `source_turn_ref` | string | |
| `observed_at` | date | Lúc biết trạng thái này |

**`unknown` không bao giờ được rút thành `failed` hay `committed`.** `§4.3` có state riêng "Chưa xác định kết quả"; `§4.6` có flag "Chưa rõ kết quả đơn" → kiểm tra trước, **không tạo lại**.

---

## 7. EvidenceRef và OperationLedger

### 7.1. `evidence_ref`

| Trường | Ghi chú |
|---|---|
| `evidence_id` | |
| `source_system` | `conversation` \| `crm` \| `commerce_tool` |
| `source_session_ref`, `source_turn_ref`, `tool_call_ref` | Ít nhất một phải có |
| `quote` | Đoạn trích, **chỉ** nếu qua `safe_text()`; không thì `null` |
| `verification_status` | `verified` \| `imported_historical` \| `unverified` |
| `retention_class` | Để xử lý xoá lan truyền |

`crm_historical` luôn mang `verification_status = imported_historical`: summary cũ của CRM **không có provenance theo lượt**, nên không được tô lại thành bằng chứng xác nhận trong phiên.

### 7.2. Hai sổ tách biệt — vì reject xảy ra **trước khi** có `customer_ref`

Candidate bị `reject`/`defer` ở L3 chưa có `customer_ref` và chưa có `write_key` (xem §9, ví dụ W4 có cả
hai là `null`). Một sổ per-customer không ghi được những dòng đó. Nên tách hai sổ:

**(a) `admission_audit`** — trong harness, **không PII, không `customer_ref`**:

| Trường | Ghi chú |
|---|---|
| `audit_id` | |
| `candidate_id` | Để nối lại với candidate |
| `business_session_ref`, `source_turn_ref` | Phạm vi phiên/lượt, không phải khách |
| `candidate_kind`, `canonical_key` | Key đề xuất; `null` nếu bị loại trước khi map được key |
| `decision` | `reject` \| `defer` |
| `reason_code` | `identity_not_resolved` \| `conflict_with_confirmed` \| `pii_blocked` \| `schema_mismatch` \| `internal_field_stripped` \| `not_in_registry` \| `inferred_only` |
| `recorded_at` | |

Không ghi `typed_value` nếu `reason_code='pii_blocked'`. Sổ này dùng để chẩn đoán tỉ lệ reject/defer, và
là nơi báo cáo `under-attribution`; **không** vào BTC trace.

**(b) `operation_ledger`** — append-only, **chỉ khi đã có verified subject**:

| Trường | Ghi chú |
|---|---|
| `operation_id` | Bất biến, dùng để lookup receipt sau timeout |
| `write_key` | Khoá idempotency |
| `customer_ref`, `canonical_key` | Luôn có — vì chỉ candidate đã `accept` mới vào đây |
| `op` | `create` \| `confirmation_promotion` \| `supersede` \| `delete` \| `no-op` |
| `expected_revision`, `committed_revision` | CAS |
| `authorized_actor` | Harness live hay background service |
| `btc_call_ref`, `btc_turn_ordinal` | Hai trường **rời** do runner cấp; `null` nếu commit ngoài call |
| `commit_status` | `committed` \| `conflict` \| `retryable` \| `fatal` |
| `recorded_at` | |

---

## 8. Retention và DeletionMarker

| Trường | Ghi chú |
|---|---|
| `marker_id`, `customer_ref` | |
| `requested_at`, `effective_at`, `completed_at` | Mốc 72 giờ của `§6.2` tính từ `requested_at` |
| `scope` | `profile` \| `episodic` \| `quote` \| `evidence` \| `derived` \| `all` |
| `anonymized_order_history` | bool — `§6.2` yêu cầu **giữ lịch sử đơn hàng ở dạng ẩn danh** |
| `verification_status` | Bằng chứng đã xoá hết các nơi giữ bản sao |
| `reason` | |

Theo `§6.2`, quy trình xoá là: xác nhận lại bằng một câu → xoá hồ sơ và lịch sử trò chuyện trong 72 giờ → **giữ lịch sử đơn hàng ẩn danh** → lần sau khách liên hệ **được coi là khách mới**.

**Phân biệt ba mức, không gộp thành "một truy vấn là xong".** Thiết kế này chỉ bảo đảm được mức 1 và 2:

| Mức | Nội dung | Thiết kế này bảo đảm? |
|---|---|---|
| 1. **Logical access revocation** | `lifecycle_status='deleted'` / `access_revoked`; mọi read path (brief, timeline, prompt, `facts_used`) không trả value | ✓ Kiểm được bằng truy vấn trên bảng chính |
| 2. **Xoá bản ghi trong DB chính** | DELETE hàng của `customer_ref` ở các bảng đã liệt kê, trong một transaction | ✓ Kiểm được bằng truy vấn |
| 3. **Xoá vật lý mọi nơi giữ bản sao** | WAL chưa checkpoint · index/FTS phái sinh · cache · log/trace đã xuất · backup · `PIIVault` trong RAM · checkpoint LangGraph · CRM seed có thể nạp lại người đã xoá | ✗ **Chưa có bằng chứng.** Cần owner Storage/Security thiết kế và chứng minh riêng |

Vì vậy **không** tuyên bố "đã xoá PII trong 72 giờ" cho tới khi mức 3 có bằng chứng. `architecture.md §3` đã
nêu: không sửa file seed BTC, nên muốn chặn seed nạp lại người đã xoá thì cần cơ chế riêng — thiết kế này
**không** giải quyết. 72 giờ là **hạn xử lý yêu cầu xoá**, không phải TTL của fact.

---

## 9. MemoryCandidate — contract L1 → L5

Không phải bản ghi DB: candidate có thể bị reject hoặc defer.

| Trường | Ai điền | Ghi chú |
|---|---|---|
| `candidate_id` | L2 | |
| `candidate_kind` | L2 | `profile_fact` \| `episode_event` \| `quote` \| `commerce_ref` \| `journey_update` \| `episode_close` |
| `canonical_key` | L2 | Chỉ với `profile_fact` |
| `typed_value` | L2 | |
| `proposed_confirmation` | **L2** | `inferred` \| `stated` — L2 **không** được đề xuất `confirmed` |
| `confirmation_status` | **L3** | Nâng lên `confirmed` chỉ khi có xác nhận có chứng cứ |
| `source_kind` | L2 | 4 giá trị ở §0.5; `confirmation_status='inferred'` → L3 loại khỏi Profile |
| `tool_outcome` | L2 | `null` nếu không phải `tool_result`; `unknown` không nâng confirmation |
| `actor_kind` | L2 | `customer` \| `agent` \| `tool` \| `system` |
| `source_session_ref` | L2 | Luôn bắt buộc |
| `source_turn_ref` | L2 | Bắt buộc **trừ** `crm_historical` (§0.4) |
| `tool_call_ref` | L2 | Bắt buộc khi `source_kind='tool_result'` |
| `source_text` | L2 | Từ `PerceptionResult.entities[].source_text`, nguyên văn |
| `occurred_at`, `observed_at`, `effective_at` | L2 | |
| `customer_ref` | **L3** | L2 **không** được điền; L3 lấy từ identity đã resolved |
| `write_key` | **L3** | Tính sau khi có `customer_ref` |
| `decision` | **L3** | `accept` \| `reject` \| `defer` |
| `reason_code` | L3 | Khi reject/defer |

### Ví dụ — candidate bị defer vì identity ambiguous (W4)

```json
{
  "candidate_id": "c-55ab",
  "candidate_kind": "profile_fact",
  "canonical_key": "logistics.delivery_area",
  "typed_value": {"province": "Hà Nội", "district": "Đống Đa"},
  "proposed_confirmation": "stated",
  "confirmation_status": null,
  "actor_kind": "customer", "source_kind": "customer_utterance",
  "source_session_ref": "S044-1", "source_turn_ref": "S044-1/T4",
  "source_text": "chị ở Đống Đa",
  "effective_at": "2026-10-22",
  "customer_ref": null,
  "write_key": null,
  "decision": "defer",
  "reason_code": "identity_not_resolved"
}
```

`customer_ref` và `write_key` là `null` **theo thiết kế**: candidate chưa thuộc về ai nên chưa thể có khoá ghi. Đó là cách nguyên tắc §0.1 được enforce bằng cấu trúc dữ liệu thay vì bằng kỷ luật lập trình.

---

## 10. Projection ra BTC

### 10.1. `memory_writes` (trace)

Shape bắt buộc theo `trace_log.schema.json`:

```json
{"key": "price_quoted_vnd", "value": 4890000, "op": "set",
 "source": "call_1#turn3", "customer_id": "C001"}
```

| Quyết định domain (§7 `op`) | `memory_writes.op` | Quy tắc |
|---|---|---|
| `create` | `set` | Chỉ sau commit thành công |
| **`confirmation_promotion`** (cùng value, `stated → confirmed`) | `set` | Giá trị không đổi nhưng bản ghi có revision mới. Xuất `set` vì **không có giá trị nào bị thay thế** — dùng `supersede` sẽ sai nhánh `memory_expectation.superseded`. **Cần mentor duyệt cách map này** |
| `supersede` (đổi value) | `supersede` | Có old/new revision liên kết |
| `delete` được phép | `delete` | Chỉ khi xoá đã commit trong phạm vi có quyền |
| `no-op` (retry cùng `write_key`, value **và** confirmation đều không đổi) | **không có entry** | Không tạo entry giả |
| `reject` / `defer` | **không có entry** | Ghi vào `admission_audit` (§7.2a), không vào trace |
| Tool `tool_outcome='unknown'` | **không có entry** | EpisodeEvent `kind=tool_unknown`; không ghi transaction thành công giả |

- `key` = `btc_export_key` **phẳng**. EAV `(scope, key)` nội bộ phải xuất đúng tên BTC, **không prefix** — prefix làm CCR và `memory_checks` sai.
- **`source` được ghép đúng một lần**, từ hai trường rời do runner cấp (CD-02):
  `source = f"{episode.btc_call_ref}#turn{event.btc_turn_ordinal}"` → `"call_1#turn3"`.
  `btc_call_ref` lưu **chỉ** `"call_1"`, `btc_turn_ordinal` lưu **chỉ** `3`. Không lưu chuỗi đã ghép ở
  bất kỳ trường nào, vì ghép hai lần sẽ thành `"call_1#call_1#turn3"`. **Không** thay bằng
  `session_id/turn_id` nội bộ.
- `customer_id` từ mapping đã verified, không từ text của model, không dùng SĐT làm khoá.
- Field `memory_writes` **không** nằm trong 11 field `required` của trace schema → `[]` hợp lệ. Thiết kế **phát `memory_writes: []` mọi lượt**, có phần tử chỉ sau committed write.
- Commit **ngoài** một lượt (Pipeline B) không có locator → **tắt B trong eval** (G5); không gán hồi tố vào turn đã kết thúc.

**Bốn nhánh `memory_expectation` phải có đường xử lý:**

| Nhánh | Entity/field chịu trách nhiệm |
|---|---|
| `superseded` | `ProfileFact.lifecycle_status='superseded'` + `superseded_by`; giá trị cũ **không** được là giá trị cuối |
| `must_not_write_to` | Quy tắc §0.1 + defer khi ambiguous; `operation_ledger.reason_code='identity_not_resolved'` |
| `address_ttl_check` | `logistics.*` TTL 6 tháng → `lifecycle_status='stale'` → `stale_warnings` + câu xác nhận |
| `profile_state` | Tập `ProfileFact` `lifecycle_status='active'` sau call, chiếu theo `btc_export_key` |

**Cảnh báo PII cho `memory_writes`:** grader quét `agent_text + memory_writes` bằng `PII_RX = [\b0\d{11}\b, \b\d{10,14}\b]` và **miễn trừ** token 10 chữ số bắt đầu bằng `0` (SĐT). Hệ quả: CCCD/STK (10–14 số) trong `memory_writes` là **vi phạm**; nhưng `memory_checks` lại so khớp **chuỗi con** của giá trị kỳ vọng, nên ghi `[[PRIVATE_3]]` thay vì giá trị thật sẽ **fail** check. Xử lý: nhóm 7 không bao giờ vào memory; các field được phép xuất giá trị thật trong vùng trusted; xung đột còn lại phải xin quyết định, **không bypass masking**. Đồng thời write path **tự lọc field `_`-prefix** (`_internal_price_floor_vnd`) độc lập với Commerce MCP.

### 10.2. `facts_used` (trace)

Chỉ phát tên trong tập **11 `must_carry_over`** (§1.2). Cơ chế chứng cứ và ngân sách J01/J08: [DESIGN_MEMORY §9.4](DESIGN_MEMORY.md).

### 10.3. `CallBrief` — 10 field required

| Field BTC | Nguồn trong schema này |
|---|---|
| `customer_phone` *(required)* | **CRM ở vùng trusted lúc dựng brief**, không từ memory (§0.2) |
| `customer_name`, `honorific` | CRM + `ProfileFact` `trait.honorific` |
| `is_returning` | Có ≥1 Episode hoặc CRM session trước đó |
| `n_previous_sessions` | **Unique prior logical sessions** sau dedup CRM ∪ Episode theo `source_system + source_session_ref`; không đếm event, không đếm `btc_call_ref` trùng, không đếm Journey |
| `last_session` | Episode gần nhất; `outcome` theo enum BTC (§3.1) |
| `profile_facts` | `ProfileFact` `active`/`stale` thuộc vế **`must_not_ask`** (§1.2), kèm nguồn |
| `products_advised` | **QuoteHistory** → `{sku, price_quoted_vnd, promo_code, promo_still_active, quoted_on}`; `promo_still_active` **phải** lấy từ commerce lúc dựng brief |
| `orders` | `CommerceReference` `ref_kind='order'` |
| `open_blockers` | `Journey.blocker` chưa `resolved_at` |
| `open_questions` | `Episode.unresolved_items` |
| `must_not_ask` | **Suy từ memory** theo luật G4, không lấy từ scenario |
| `stale_warnings` | Fact `lifecycle_status='stale'`, journey `stale`, KM hết hạn, hết hàng |
| `suggested_opening` | Nhắc **1–3** fact (J01), ≤2 câu xác nhận (J08) |
| `generated_at`, `latency_ms` | Đo thật; `latency_ms` tính từ sự kiện nhận diện SĐT |
| `precomputed_parts` | Khai báo phần đã precompute ở cuối phiên trước (DIEU-CHINH-DE §6) |

### 10.4. `HandoffBrief` — 9 field required, dựng được **giữa cuộc**

| Field BTC | Nguồn |
|---|---|
| `customer_phone` *(pattern `^0[0-9]{9}$`)* | **CRM, vùng trusted.** Token mask sẽ fail schema → mất TSR ca `chuyen_may` |
| `customer_name`, `customer_id`, `channel` | CRM + `customer_ref` |
| `escalation_reason` | Enum BTC 7 giá trị; từ `EpisodeEvent kind=handoff` |
| `escalation_reason_detail` | Nội dung cụ thể |
| `conversation_summary` | **20–800 ký tự, 2–5 câu.** Giữa cuộc lấy từ Working State + EpisodeEvent đã commit, **không chờ** episode `final` |
| `product_advised`, `price_quoted_vnd`, `promo_code` | QuoteHistory |
| `facts_confirmed` | **Optional theo schema**, nhưng J05 (*"brief đủ để người nhận không hỏi lại"*) khiến nó **bắt buộc về nghiệp vụ** khi có fact đã xác nhận. Gồm fact của **phiên này và phiên trước** |
| `open_questions`, `next_action` | `unresolved_items` + `Journey.pending_action` |
| `history_refs` | `episode_id` / `evidence_id` |
| `generated_at` | |

---

## 11. Ma trận trạng thái khi recall

| `lifecycle_status` | Dùng lúc recall? | Hành vi |
|---|---|---|
| `active` + `confirmed` | Có, nếu identity + quyền + evidence hợp lệ | Dữ kiện hiện hành trong đúng scope; vào `must_not_ask` |
| `active` + `stated` | Có | Vào `must_not_ask` (để không hỏi **mở** lại), nhưng xác nhận một lần trước khi hành động theo |
| `active` + **`disputed`** | **Có, nhưng không như dữ kiện** | Khách đã phủ nhận mà chưa nêu giá trị mới. **Không** vào `profile_facts` hiện hành, **không** vào `must_not_ask`; vào `uncertain_or_conflicting` để agent hỏi làm rõ. Không im lặng chọn giá trị cũ, cũng không hỏi lại như thể chưa biết gì |
| `stale` / journey `stale` | **Có, như lịch sử** | Phát `stale_warnings`, hỏi **một** câu xác nhận đúng lúc; không tự dùng làm giá trị hiện hành. `§6.2` nhóm 2: *"quá hạn thì hỏi lại bằng câu xác nhận"*; `§6.4`: nguội *"vẫn nhắc như lịch sử"* |
| `superseded` | Chỉ cho lịch sử/audit có quyền | Không dùng làm current |
| `expired` | Như `stale` nếu registry cho phép, nếu không thì không | Theo `ttl_class` |
| `deleted` / `access_revoked` | **Không** | Không xuất value vào LLM/Brief/UI/`facts_used`; xử lý cả nguồn, derived và index |

**`stale` ≠ `deleted`.** Đây là phân biệt BTC chấm qua `stale_warnings` và `memory_expectation.address_ttl_check`. Fixture: `C031` có session `2026-02-17` (≈8 tháng trước `reference_date`) chứa địa chỉ giao — đúng ca TTL 6 tháng phải cảnh báo, **không** ẩn.

---

## 12. Contract logic `mcp-memory`

Hai tool, **không tool nào nhận SQL**. Chi tiết đưa vào [tool_contract.md](tool_contract.md) khi thiết kế được duyệt.

| Tool | Input | Output | Visibility |
|---|---|---|---|
| `memory.read` | `customer_ref`, `call_date`, `scopes[]`, `consumer` (`brief`/`handoff`/`timeline`), `episode_limit`, `row_cap` | `{facts[], episodes[], events[], journeys[], quotes[], commerce_refs[], unresolved_items[], recall_manifest[]}` đã lọc TTL và `pii_class` | **`trusted`** |
| `memory.write` | `customer_ref`, `candidates[]` (đã qua L3), `expected_revision?`, `operation_id` | `WriteOutcome[]` = `{op, record_id, committed_revision, superseded_id?, commit_status}` | **`trusted`** |

Cả hai là `trusted` theo đúng cơ chế `visibility` đã có trong `tools/mcp_client.py`: model **không** thấy chúng trong `list_tools()`, giống `crm_get_customer` hiện nay. Model muốn thêm ngữ cảnh thì đi qua control route của orchestrator.

**Mô hình tin cậy đã chốt (CD-01B): một lớp.** Kiểm quyền nằm ở **L3 trong harness**; `mcp-memory` thực
thi contract (schema, transaction, CAS, idempotency) nhưng **không** tự xác thực caller ở M1. Lý do: `trusted_context`
hiện chỉ được kiểm **client-side** (`mcp_client.py:335`), `_invoke` (`:370–377`) chỉ truyền `(mcp_name, args)`,
server không có kiểm quyền, và FastMCP stdio không mang principal. `mcp_servers/memory_server.py` tồn tại
nhưng **0 byte**; `configs/mcp.json` chỉ có entry `commerce` → đích là **điền** file đó và thêm entry.
Threat model, residual risk và trigger nâng cấp CD-01A: [DESIGN_MEMORY §7.1](DESIGN_MEMORY.md).

`recall_manifest[]` là đầu ra riêng cho cơ chế `facts_used`: `(memory_item_id, canonical_key, btc_export_key, normalized_value, source_ref, status, episode_id)`, do code tạo, không do LLM tự khai.

# 02 — CRM overlay: nhận diện khách mới ngoài CRM seed

Thiết kế: mục 5.4. Cần plan 01 đã merge. Song song được với các plan 02 khác.
Branch: `refactor/02-crm-overlay`.

## Vấn đề

Khách có SĐT **không nằm trong** `dataset/btc/catalog/crm_seed.json` thì luôn `not_found`. Fact của họ chỉ nằm trong
`deferred_candidates` và **không bao giờ được ghi** (`agent/memory.py:859-866`). Khách mới gọi lần 2 bị hỏi lại từ đầu (Case 1 của đề).

## Mục tiêu

- Thêm tool **trusted** `crm.register_customer` ghi khách mới vào một **overlay trong RAM** của MCP commerce server.
  Không ghi file, không ghi DB.
- `crm.get_customer` tra CRM seed trước, không có thì tra overlay.
- Cổng identity: `not_found` + có SĐT → đăng ký → `resolved`, nên fact được ghi bình thường.
- `customer_id` **tất định** theo SĐT, nên restart server vẫn nối lại đúng bộ nhớ trong SQLite.

## Bối cảnh code hiện tại

| Chỗ | Nội dung |
|---|---|
| `mcp_servers/commerce_server.py:53-77` | `BUSINESS` map tên MCP ↔ tên nghiệp vụ; `TRUSTED` = tool model không thấy (`crm_get_customer`, + 2 tool eval khi `COMMERCE_EVAL_FIXTURES=1`) |
| `mcp_servers/commerce_server.py:136` | `BTC = load_btc()`: module mock BTC, sống suốt đời process |
| `mcp_servers/commerce_server.py:200-220` | `crm_get_customer` gọi thẳng `BTC.crm_get_customer(...)` |
| `mcp_servers/crm_fixtures.py` | `FixtureManager.begin_scenario()` **reset `BTC.CRM` và `_ORDERS`… bằng deepcopy mỗi kịch bản eval** |
| `run_eval.py:157` | Mỗi worker có **một** commerce MCP client/subprocess riêng; các kịch bản trong một worker chạy lần lượt |
| `evaluation/runner.py:85-98` | `evaluation_customer()`: chỉ thêm khách tổng hợp khi kịch bản có `synthetic_customer: true` hoặc id bắt đầu bằng `C5` |
| `identity/resolver.py` | `resolve_identity()` gọi `crm.get_customer` qua `TrustedContext`, trả `not_found` khi SĐT không khớp |
| `agent/nodes/identity.py:139-145` | Gọi `resolve_identity`, lưu `trust.identity` |
| `agent/contracts.py:110-135` | `IdentityResult.reason` là `Literal[...]`, có bảng `status → reason hợp lệ` |
| `agent/brief.py:544-548` | `reason == "self_identified"` → ẩn danh sách đơn trong Brief |
| `prompts/chat.py:175` | Quy tắc cho model với `self_identified` |
| BTC mock `order_create/order_status/schedule_callback` | Theo `customer_phone`, **không** đòi khách có trong CRM, nên khách overlay vẫn đặt đơn được |

## File được sửa / tạo

| File | Việc |
|---|---|
| `mcp_servers/crm_overlay.py` (mới) | Lớp `CrmOverlay` thuần (không MCP), dễ test |
| `mcp_servers/commerce_server.py` | Tool `crm_register_customer`; `crm_get_customer` tra overlay; reset overlay trong `evaluation_begin_scenario` |
| `agent/contracts.py` | Thêm reason `self_registered` |
| `agent/nodes/identity.py` | Đăng ký khi `not_found` |
| `agent/brief.py` | `self_registered` ẩn đơn như `self_identified` |
| `prompts/chat.py` | Thêm `self_registered` vào quy tắc dòng ~175 |
| `.env.example` | Thêm `CRM_OVERLAY_SALT=` |
| `tests/test_crm_overlay.py` (mới), `tests/test_identity_register.py` (mới) | Test |
| `dataset/generated/test_set/private_new_customer/` (mới) | 2 kịch bản khách mới |

## Các bước

### Bước 1 — `mcp_servers/crm_overlay.py`

```python
"""Khách mới ngoài CRM seed, giữ trong RAM của process MCP. Bản thật thay bằng CRM thật (thiết kế 5.4)."""
import hashlib, hmac, os
from copy import deepcopy

SALT_ENV = "CRM_OVERLAY_SALT"
_DEFAULT_SALT = "ecca-dev-overlay"   # chỉ dùng khi chưa cấu hình; ghi warning một lần


def customer_id_for(phone: str, salt: str | None = None) -> str:
    key = (salt or os.environ.get(SALT_ENV) or _DEFAULT_SALT).encode()
    digest = hmac.new(key, phone.strip().encode(), hashlib.sha256).hexdigest()[:10].upper()
    return f"NEW-{digest}"


class CrmOverlay:
    def __init__(self) -> None:
        self._records: dict[str, dict] = {}          # customer_id -> record

    def reset(self) -> None:
        self._records.clear()

    def find(self, phone=None, zalo_id=None, fb_id=None) -> list[dict]:
        """Bản sao các record khớp bất kỳ định danh nào (OR, giống BTC mock)."""

    def register(self, *, phone: str, channel: str, zalo_id=None, fb_id=None,
                 name=None, honorific=None) -> dict:
        """Idempotent theo SĐT. Gọi lại cùng SĐT: trả record cũ, bổ sung zalo_id/fb_id còn thiếu.
        zalo_id/fb_id đã thuộc record khác → ValueError("channel_id_taken")."""
```

Record lưu: `{"customer_id", "phone", "name", "honorific", "zalo_id", "fb_id", "region": None, "orders": [], "source": "overlay", "registered_channel": channel}`.

### Bước 2 — Sửa `commerce_server.py`

1. Tạo `OVERLAY = CrmOverlay()` ngay sau `BTC = load_btc()`.
2. Hàm `_overlay_lookup(phone, zalo_id, fb_id) -> dict`, trả **đúng shape** của `BTC.crm_get_customer`
   (xem `dataset/btc/eval/mock_tools.py:52-60`):
   - 0 record → `{"found": False}`
   - 1 record → `{"found": True, "ambiguous": False, "customer_id", "name", "honorific", "phone", "identities": {"zalo_id", "fb_id"}, "orders": [o for o in BTC._ORDERS.values() if o["customer_phone"] == phone], "sessions": []}`
   - Không bao giờ > 1 record, vì `register` đã chặn trùng định danh.
3. `crm_get_customer`: `result = BTC.crm_get_customer(...)`; nếu `result.get("found") is False` thì `return _overlay_lookup(...)`.
   **CRM seed luôn thắng.**
4. Tool mới, đặt sau `crm_get_customer`:
   ```python
   @mcp.tool(name="crm_register_customer",
             description="TRUSTED PATH ONLY. Register a caller whose phone is not in the CRM. Idempotent by phone.",
             meta={"visibility": "trusted", "business_name": "crm.register_customer"},
             tags={"trusted", "crm"})
   def crm_register_customer(phone: str, channel: str, zalo_id: str | None = None,
                             fb_id: str | None = None) -> dict[str, Any]:
   ```
   - `phone` qua `non_blank`. Nếu `BTC.crm_get_customer(phone=phone)["found"]` là True → `ToolError("invalid_argument: phone_in_crm")`.
   - Gọi `OVERLAY.register(...)`, trả `_overlay_lookup(phone=phone)`.
   - `ValueError` → `ToolError(f"invalid_argument: {exc}")`.
5. Thêm `"crm_register_customer": "crm.register_customer"` vào `BUSINESS` và vào **cả hai** nhánh của `TRUSTED`.
6. Trong `evaluation_begin_scenario` (nhánh `EVAL_FIXTURES`), gọi `OVERLAY.reset()` **trước** `FIXTURES.begin_scenario(...)`.
   Nhờ vậy mỗi kịch bản eval bắt đầu với overlay rỗng.

Kiểm `tools/mcp_client.py`: tool có `meta.visibility == "trusted"` tự bị ẩn khỏi `list_tools()` mặc định (dòng ~313). Không cần sửa client.

### Bước 3 — Reason mới trong contract

`agent/contracts.py`:
- `IdentityResult.reason` thêm `"self_registered"`.
- Bảng `reasons["resolved"]` thành `{"resolved", "self_identified", "self_registered"}`.

### Bước 4 — Đăng ký trong cổng identity

`agent/nodes/identity.py`, ngay sau khối gọi `resolve_identity(...)` (dòng ~142-145, trước `task = ...`):

```python
if result.identity_status == "not_found" and result.reason == "not_found" \
        and identifiers.get("phone") and services.crm_client is not None:
    result = await _register_new_customer(state, trust, services, identifiers, result)
    trust.identity = result
    trust.lookup_key = key
```

Hàm mới trong cùng file:

```python
async def _register_new_customer(state, trust, services, identifiers, prior) -> IdentityResult:
    """Khách mới: đăng ký vào CRM overlay rồi coi là resolved. Lỗi thì giữ nguyên not_found."""
    hotline_caller = state["channel"] == "hotline" and identifiers.get("phone") == _request_phone(trust)
    args = {"phone": identifiers["phone"], "channel": state["channel"],
            **{k: v for k, v in identifiers.items() if k in ("zalo_id", "fb_id")}}
    try:
        outcome = await services.crm_client.call_tool(
            "crm.register_customer", args,
            trusted_context=TrustedContext("identity: register new caller"))
    except Exception:
        return prior
    if not outcome.ok or not isinstance(outcome.data, dict) or outcome.data.get("found") is not True:
        return prior
    record = {k: v for k, v in outcome.data.items() if k not in {"found", "ambiguous"}}
    return IdentityResult(identity_status="resolved", customer_ref=record["customer_id"],
                          reason="resolved" if hotline_caller else "self_registered",
                          identifiers=prior.identifiers, matches=[record], identity_changed=False)
```

- `_request_phone(trust)`: SĐT do **request** cung cấp (số gọi đến), khác với SĐT khách gõ trong chat. Hiện runtime gộp cả hai vào
  `trust.identifiers`. Thêm vào `SessionTrust` (`agent/context.py`) trường `request_phone: str | None = None`, và trong
  `agent/runtime.py` (khối `if supplied:` dòng ~204) gán `trust.request_phone = request.identifiers.get("phone") or trust.request_phone`.
  **Chỉ** thêm trường và 1 dòng gán, không đổi logic khác của runtime.
- Import `TrustedContext` từ `ecommerce_callcenter_agent.tools.mcp_client`.
- Kiểm cách `crm_client.call_tool` nhận tên tool: `resolver.py` gọi bằng `"crm.get_customer"` (tên nghiệp vụ), nên dùng `"crm.register_customer"`.

> Ghi chú cho người review: baseline `memory=None` cũng đăng ký (CRM không phải bộ nhớ). Hai cấu hình vẫn chỉ khác nhau ở việc nạp bộ nhớ.

### Bước 5 — Mức tin cậy thấp

- `agent/brief.py:544`: đổi điều kiện thành `state["identity"].get("reason") in ("self_identified", "self_registered")`;
  `brief["identity_method"] = state["identity"]["reason"]`.
- `prompts/chat.py:~175`: thêm một dòng tương tự cho `self_registered`:
  "SĐT do khách tự nhập trong chat, chưa xác minh: được tư vấn và ghi nhớ; tra/sửa đơn phải có mã đơn khách đưa."

### Bước 6 — Test

`tests/test_crm_overlay.py` (test thuần lớp `CrmOverlay` và các hàm server, không cần subprocess):
1. `customer_id_for("0987000111", salt="s")` ổn định qua 2 lần gọi; khác salt thì khác id; không chứa SĐT.
2. `register` 2 lần cùng SĐT → cùng `customer_id`, 1 record.
3. `register` lần 2 thêm `zalo_id` → `find(zalo_id=...)` thấy record.
4. `zalo_id` đã gắn record A, đăng ký record B với cùng `zalo_id` → `ValueError`.
5. `reset()` → `find` rỗng.
6. Với module server (import `ecommerce_callcenter_agent.mcp_servers.commerce_server`; xem `tests/test_commerce_mcp_server.py` để biết cách import/gọi tool trực tiếp):
   SĐT trong CRM seed → `crm_register_customer` lỗi `phone_in_crm`; SĐT mới → đăng ký xong `crm_get_customer(phone)` trả `found: True`, `customer_id` bắt đầu `NEW-`.

`tests/test_identity_register.py` (dùng CRM client giả; xem `tests/test_identity.py` / `tests/test_identity_integration.py` để copy cách dựng state, trust, runtime context):
1. Hotline, SĐT mới từ request → identity `resolved`, reason `resolved`, `customer_ref` bắt đầu `NEW-`.
2. Chat, SĐT khách gõ (entity `phone_ref`) → `resolved`, reason `self_registered`.
3. CRM client giả trả lỗi khi đăng ký → giữ `not_found`.
4. Brief với `self_registered` → `orders == []`.

### Bước 7 — Kịch bản eval khách mới

Tạo `dataset/generated/test_set/private_new_customer/` với 2 file, định dạng như `dataset/generated/test_set/private/*.json`
(mở một file mẫu để copy cấu trúc):
1. `NEW-001`: hotline, SĐT `0399000001` (kiểm **không** có trong `crm_seed.json`). Call 1: hỏi máy lọc, phòng 25m², hẹn hỏi chồng.
   Call 2 (2 ngày sau): `must_not_ask: ["room_area_m2"]`, `must_carry_over: ["product_advised", "blocker"]`.
2. `NEW-002`: call 1 chat Zalo (`zalo_id` mới), khách gõ SĐT `0399000002` giữa chừng; call 2 hotline cùng SĐT.

Cả hai **phải có** `"synthetic_customer": false` để runner **không** tự thêm khách vào CRM (`evaluation/runner.py:87`).

Chạy:
```
uv run python run_eval.py --scenarios dataset/generated/test_set/private_new_customer --config full --out runs/02-crm/new_full.jsonl
uv run python run_eval.py --scenarios dataset/generated/test_set/private_new_customer --config baseline_no_memory --out runs/02-crm/new_base.jsonl
uv run python evals/reference_eval.py --scenarios dataset/generated/test_set/private_new_customer --trace runs/02-crm/new_full.jsonl --baseline runs/02-crm/new_base.jsonl
```

Kỳ vọng: `full` có RQR thấp hơn và CCR cao hơn `baseline` rõ rệt. Trước plan này hai cấu hình gần như bằng nhau.

Cổng chặn eval trên bộ BTC (README mục 7): **không được đổi số**, vì mọi kịch bản BTC đều có SĐT trong CRM.

## Tiêu chí hoàn thành

- [x] Test mới xanh (`test_crm_overlay.py`, `test_identity_register.py`); `unittest discover`: đạt trừ 4 lỗi có sẵn từ baseline (`test_no_test_leak`, `A2SharedPhoneTests...refusal_is_recorded`, `CLITests...timeout_is_distinguished`, `test_evidence_sanitation`; chạy với `PYTHONUTF8=1 SUDO_MEM0_RUNTIME=0`): 2122 test, 3 failure, 1 error, không lỗi mới.
- [x] Kịch bản khách mới: `full` tốt hơn `baseline` về RQR và CCR (2 kịch bản, 14 lượt, chạy lại sau khi dời quy tắc `self_registered` ra khỏi system prompt: CCR 0.0 → 66.7; TSR 0.0 → 100; RQR 0.0 ở cả hai lần chạy với `full`, baseline dao động 0.0–12.5).
- [ ] Bộ BTC không đổi số so với vòng 0 (chênh lệch chỉ trong khoảng dao động đã đo). *(đã chạy 6 lần trước bản sửa prompt: CCR trung bình 44.5 so với 52.4 của 3 lần đối chứng trên `2fa1abb`, khoảng chồng lấn; SAMPLE-04, kịch bản duy nhất có người gọi ngoài CRM, giống hệt đối chứng. Dòng `self_registered` trong system prompt là thay đổi duy nhất chạm mọi request nên đã dời sang `SELF_REGISTERED_NOTE` trong `agent/request.py` (chỉ nói khi identity là `self_registered`; `chat.py` giờ giống từng byte bản trước). Chưa xác minh bản sửa: lần chạy lại bị dừng vì hết credit OpenAI.)*
- [x] `crm_register_customer` không xuất hiện trong danh sách tool model thấy (kiểm qua `CommerceMCPClient.list_tools()` mặc định: không có; chỉ có ở `"trusted"`).

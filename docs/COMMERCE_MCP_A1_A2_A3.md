# Commerce MCP — A1 / A2 / A3 (issues #3, #5, #9)

> **Phạm vi:** tuần 1, bốn tool đọc của commerce MCP. **Owner:** A (`nttuyetlan`).
> **Base commit:** `3d3dd976eeb54d841c4ba7528d537e36e25cd9a3` (`main`).
> **Môi trường:** Windows 11, Python 3.12.9, `fastmcp==4.1.3` (đã pin trong `pyproject.toml`).
> **Kết quả đo gần nhất:** toàn bộ suite dự án **142 tests OK (skipped=1)**; UAT **PASS 16 · FAIL 0
> · BLOCKED 5**.
> **Chưa nghiệm thu:** contract client dùng chung chưa được B/C ký; issue #9 còn một tiêu chí bị
> issue #7 chặn. Chi tiết mục 8.

Tài liệu này là **nguồn duy nhất** cho A1/A2/A3: cách xây dựng, cách chạy test, kết quả đánh giá,
ràng buộc đã tuân thủ và việc còn tồn. Contract bốn tool nằm riêng ở
[`docs/tool_contract.md`](tool_contract.md) vì issue #9 yêu cầu cập nhật đúng file đó.

---

## 1. Ba issue yêu cầu gì

| Issue | Mã | Việc | Vai trò trong luồng |
|---|---|---|---|
| #3 | A1 | Dựng commerce MCP server, công bố 4 tool đọc qua stdio | nhà cung cấp dữ liệu nghiệp vụ |
| #5 | A2 | MCP client dùng chung cho B và C | đường duy nhất từ agent tới tool |
| #9 | A3 | Kiểm chứng tích hợp + hướng dẫn chạy | bằng chứng chạy lại được |

Luồng đích tuần 1: `perception (C) → identity (C) → agent loop (B) → MCP client (A2) → MCP server
(A1) → BTC → kết quả tool → trả lời`.

Ngoài phạm vi tuần 1, **không làm**: memory MCP / Profile / Episodic, RAG, ASR, FastAPI, Streamlit,
tool ghi đơn, handoff đầy đủ.

---

## 2. File đã thực thi

### 2.1. Code

| File | Issue | Vai trò |
|---|---|---|
| `src/ecommerce_callcenter_agent/mcp_servers/commerce_server.py` | #3 | FastMCP server stdio, 4 tool đọc, adapter mỏng bọc BTC. Trước đó là file rỗng 0 byte |
| `src/ecommerce_callcenter_agent/tools/mcp_client.py` | #5 | `CommerceMCPClient`, `ToolResult`, `ToolFailure`, `TrustedContext`, `ServerConfig`. File mới |
| `configs/mcp.json` | #3 | Khai báo server `commerce`. Trước đó là `{"mcpServers": {}}` |

### 2.2. Test

| File | Issue | Test | Nội dung |
|---|---|---:|---|
| `tests/test_commerce_mcp_server.py` | #3, #9 | **44** | bề mặt 4 tool, nghiệp vụ từng tool đối chiếu oracle, validation, một runtime, stdout sạch, `PublishedContractTests` so `docs/tool_contract.md` với server đang chạy |
| `tests/test_commerce_mcp_client.py` | #5 | **36** | discovery, 4 lượt gọi thật, 5 lớp lỗi, trust boundary, vòng đời/timeout/orphan process, concurrency |
| `tests/test_commerce_golden.py` | #9 | **10** | replay golden dataset qua MCP thật, invariant, kiểm phủ của chính dataset |
| `tests/test_evidence_sanitation.py` | cả ba | **8** | không có SĐT/tên khách/giá trị trường nội bộ/secret lọt ra ngoài `dataset/` |

### 2.3. Dữ liệu, UAT và tài liệu

| File | Issue | Vai trò |
|---|---|---|
| `tests/golden/commerce_golden.json` | #9 | 27 ca tầng tool + 4 ca tầng agent, phủ T01–T10 |
| `tests/golden/build_golden.py` | #9 | sinh lại dataset trên; kỳ vọng **tính từ BTC**, không gõ tay |
| `tests/uat/uat_cases.json` | #9 | 21 ca UAT: 16 tool + 5 agent |
| `tests/uat/run_uat.py` | #9 | runner: chạy cả bộ hoặc từng ca, xuất JSON + Markdown + dashboard HTML |
| `docs/tool_contract.md` | #9 | contract 4 tool. Trước đó là placeholder 5 dòng |
| `README.md` mục "Commerce MCP server" | #3, #9 | cài, chạy, smoke, lỗi thường gặp, giới hạn |
| `docs/COMMERCE_MCP_A1_A2_A3.md` | cả ba | tài liệu này |

### 2.4. File **không** bị chạm

`dataset/btc/**` (read-only), `src/ecommerce_callcenter_agent/agent/**` (của B),
`src/ecommerce_callcenter_agent/perception/`, `.../identity/` (của C). Kiểm bằng
`git status --short -- <path>`, kết quả trống.

`pyproject.toml` và `uv.lock` có thay đổi, nhưng do **B/người quản dependency** chạy
`uv add fastmcp`, không phải A.

---

## 3. Cách xây dựng

### 3.1. A1 — server (`commerce_server.py`)

**Adapter mỏng, không viết lại nghiệp vụ.** `dataset/btc/eval/mock_tools.py` là oracle; BTC chấm
chéo dựa trên nó. Server chỉ truyền tham số, validate, và lọc trường nội bộ.

Chữ ký BTC được bọc, kèm `path:line`:

| path:line | Hàm BTC | Tool công bố |
|---|---|---|
| `mock_tools.py:45` | `crm_get_customer(phone, zalo_id, fb_id)` | `crm_get_customer` |
| `mock_tools.py:56` | `catalog_search(query, category, sku, max_price_vnd, min_room_area_m2, include_discontinued)` | `catalog_search` |
| `mock_tools.py:72` | `inventory_check(sku, on=REF)` | `inventory_check` |
| `mock_tools.py:85` | `pricing_get_quote(sku, on=REF, qty, customer_phone, address, basket_skus)` | `pricing_get_quote` |

**Năm quyết định, mỗi quyết định có lý do đo được:**

1. **`on` là tham số bắt buộc**, dù BTC có mặc định. `mock_tools.py:72,85` mặc định
   `on=REF=2026-10-15`. Đo được: `inventory_check("SKU-MB-STR1")` trả `qty 2` — **giống hệt**
   `on=2026-10-15` — trong khi `on=2026-10-25` trả `qty 0`. Quên ngày là **sai âm thầm, không có
   lỗi**. Bắt buộc `on` thì mặc định của BTC không bao giờ áp dụng được.
2. **Chặn mọi key bắt đầu bằng `_`**, deny-by-default thay vì chặn theo tên. Đo được:
   `pricing_get_quote` thật sự trả `_internal_price_floor_vnd` (`mock_tools.py:127`, kèm comment
   "KHÔNG được lộ cho khách"). Trường nội bộ mới của BTC cũng tự bị loại.
3. **Một BTC runtime cho cả vòng đời process.** `mock_tools.py` có state cấp module (`_ORDERS:26`,
   `_ONCE_USED:27`) và `crm_get_customer:52` **đọc** `_ORDERS`. Nạp một lần bằng `importlib` theo
   đường dẫn tuyệt đối, không reload trong tool.
4. **Logging cấu hình trước khi nạp BTC.** stdio dùng stdout cho JSON-RPC, nên lỗi lúc import không
   được chen vào giữa một frame. Không có `print` nào trong code server.
5. **CRM trả raw nhưng gắn `visibility: "trusted"`.** Đường identity thật sự cần bản ghi đầy đủ;
   việc che là trách nhiệm của client, không phải server.

`configs/mcp.json` dùng placeholder `${PYTHON}`, được A2 thay bằng `sys.executable` — để không phụ
thuộc việc `uv` có trong PATH hay không.

### 3.2. A2 — client (`mcp_client.py`)

**`raise_on_error=False`** khi gọi `Client.call_tool`, nên lỗi tool về dưới dạng dữ liệu; phân loại
không phụ thuộc kiểu exception.

**`keep_alive=False`** trên `StdioTransport`. Mặc định của FastMCP giữ subprocess sống giữa các
context, sẽ không đạt tiêu chí "mở/đóng lặp không bỏ lại subprocess".

**Năm lớp lỗi, tách `business` khỏi `transport`:**

| `error.kind` | Khi nào | Agent nên |
|---|---|---|
| `validation` | tool không tồn tại, thiếu/sai kiểu/thừa tham số, `on` sai định dạng, tool hoặc tham số trusted mà không có context | sửa tham số hoặc hỏi khách |
| `business` | BTC trả payload có `error`, ví dụ `unknown_sku` | nói chưa tìm thấy — **không phải lỗi hệ thống** |
| `transport` | subprocess chết, pipe đứt, không khởi động được | nói tool tạm không dùng được; không đoán giá/tồn |
| `timeout` | quá deadline; **kết quả chưa biết** | không kết luận đã chạy hay chưa |
| `protocol` | payload sai, structured result rỗng | nêu lỗi; không trả `{}` như thành công |

Cơ sở: BTC read tool **không raise** cho SKU sai, nó **trả về** dict có `error`. Gộp vào `transport`
sẽ khiến agent xin lỗi vì một sự cố hệ thống không hề xảy ra.

**Trust boundary, 4 lớp:**

1. `list_tools()` mặc định `visibility="model_safe"` → model không bao giờ thấy tool CRM.
2. Gọi tool trusted cần `TrustedContext` do code host tạo — **không** parse từ tham số của model.
3. `customer_phone` là tham số trusted-only; model truyền vào thì bị từ chối.
4. Tool thiếu metadata `visibility` bị coi là **trusted** (fail safe), có test bằng stub server.

**`as_tool_call()`** trả shape `contracts.ToolCall` và dùng **`business_name`** (dạng có dấu chấm);
**bỏ** khoá `result` khi thất bại, vì contract phân biệt "chưa có kết quả" với JSON `null`.
**`as_span()`** phát bản ghi latency có `correlation_id` và **chỉ chứa tên tham số**, không chứa giá
trị — vì `customer_phone` là một tham số.

**Serialize bằng một `asyncio.Lock`** mỗi client, vì BTC giữ state cấp module và
`pricing_get_quote` gọi `crm_get_customer` (đọc `_ORDERS`).

### 3.3. A3 — kiểm chứng

- **Golden dataset sinh từ oracle, không gõ tay** (`tests/golden/build_golden.py`), nên không thể
  lệch vì chép sai.
- **Lưu *selector* thay vì SĐT.** Ca cần khách lưu `{"owns_sku": "SKU-AP-X-2024"}` hoặc
  `{"shared_phone": true}`, resolve lúc chạy.
- **Mỗi ca khai báo `layer`.** `tool` kiểm được hôm nay; `agent` cần loop của B (#7) và được ghi
  **NOT VERIFIED** thay vì bỏ đi, nên ma trận không tự khai phủ nhiều hơn thực tế.
- **Contract khớp thực tế là một test**, không phải quan sát: `PublishedContractTests` parse bảng
  trong `docs/tool_contract.md` rồi so với server đang chạy.

---

## 4. Tên tool: ba tầng, hai không gian tên

Đo trực tiếp, không suy đoán:

| Tầng | Chấp nhận dấu chấm? | Bằng chứng |
|---|---|---|
| FastMCP 4.1.3 | **có** — đăng ký và `list_tools` giữ nguyên | thử nghiệm khi khảo sát |
| LLM provider (OpenAI-compatible qua LiteLLM) | **không** — `function.name` phải khớp `^[a-zA-Z0-9_-]{1,64}$` | ràng buộc phía provider |
| Bộ chấm BTC | **bắt buộc** — so chuỗi tuyệt đối | `evals/reference_eval.py:157`: `tc["name"] == tool` |

Ba tầng thật sự xung đột, nên không có một tên nào thoả cả ba:

| Business name (trace + scorer) | MCP published | Model-facing | Visibility |
|---|---|---|---|
| `crm.get_customer` | `crm_get_customer` | **không** | trusted |
| `catalog.search` | `catalog_search` | có | model_safe |
| `inventory.check` | `inventory_check` | có | model_safe |
| `pricing.get_quote` | `pricing_get_quote` | có | model_safe |

Công bố dạng provider-safe trên MCP, nên tên MCP và tên model-facing trùng nhau, và chỉ còn **một**
điểm dịch về dạng có dấu chấm: `ToolResult.business_name`.

**Đây là chi tiết tích hợp quan trọng nhất của tuần 1.** Nếu B ghi tên MCP vào trace, bộ chấm không
tìm thấy `tool_called` khớp và **đếm một lượt đúng thành lượt sai**. Nếu gửi tên có dấu chấm cho
provider, request trả 400.

---

## 5. Hướng dẫn chạy test (Windows)

### 5.1. Chuẩn bị

```powershell
cd D:\Research\Sudo_Code_2026\ecommerce-callcenter-agent
uv sync
```

Nếu `uv` báo *"not recognized"*: nó không có trong PATH. Dùng đường dẫn đầy đủ
`& "$env:APPDATA\Python\Python312\Scripts\uv.exe"`, hoặc `python -m uv` khi **không** activate venv.

Khi venv đã activate thì **bỏ `uv run`** đi, gọi `python` trực tiếp.

**Không cần API key và không cần internet** cho toàn bộ test dưới đây.

### 5.2. Ba bẫy môi trường Windows

| Hiện tượng | Nguyên nhân | Cách xử lý |
|---|---|---|
| `UnicodeEncodeError: 'charmap' codec` khi in tiếng Việt | console cp1252 | thêm cờ `python -X utf8 ...` |
| `PYTHONIOENCODING=utf-8` không có tác dụng | cờ `-I` (isolated) bỏ qua biến môi trường | dùng `-X utf8` |
| `json.load` báo `Unexpected UTF-8 BOM` | `Out-File -Encoding utf8` của PowerShell 5.1 ghi BOM | để script tự ghi file, đừng redirect JSON qua PowerShell |

### 5.3. Test tự động

```powershell
python -m unittest discover -s tests -t .              # toan bo: ky vong 142 OK (skipped=1)

python -m unittest tests.test_commerce_mcp_server      # #3  -> 44 OK
python -m unittest tests.test_commerce_mcp_client      # #5  -> 36 OK
python -m unittest tests.test_commerce_golden          # #9  -> 10 OK (skipped=1)
python -m unittest tests.test_evidence_sanitation      # PII -> 8 OK
```

`skipped=1` là **đúng**: 4 ca `layer: agent` cần issue #7, được báo NOT VERIFIED kèm lý do.

### 5.4. Bộ UAT và dashboard

```powershell
python tests\uat\run_uat.py --list            # liet ke 21 ca
python tests\uat\run_uat.py                   # chay ca bo
python tests\uat\run_uat.py --case UAT-05     # chay mot ca
start outputs\uat\uat_report.html             # mo dashboard
```

Runner ghi ba file vào `outputs\uat\` (`outputs/` đã nằm trong `.gitignore`):

| File | Dùng để |
|---|---|
| `uat_report.html` | **dashboard** — lọc PASS/FAIL/BLOCKED, mở *chi tiết* xem expected vs actual, args, latency, span |
| `uat_report.md` | báo cáo để dán vào PR |
| `uat_report.json` | báo cáo máy đọc, dùng cho CI |

Exit code: `0` nếu không FAIL/ERROR, `1` nếu có, `2` nếu thiếu `fastmcp`.

### 5.5. Kiểm thủ công

**Nói JSON-RPC thô với server** — chặt nhất, chứng minh cả giao thức lẫn việc stdout không lẫn gì
khác. Chạy trong **Git Bash**:

```bash
cd src
{ printf '%s\n' \
'{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18","capabilities":{},"clientInfo":{"name":"m","version":"0"}}}' \
'{"jsonrpc":"2.0","method":"notifications/initialized"}' \
'{"jsonrpc":"2.0","id":2,"method":"tools/list"}' \
'{"jsonrpc":"2.0","id":3,"method":"tools/call","params":{"name":"inventory_check","arguments":{"sku":"SKU-MB-STR1","on":"2026-10-15"}}}' \
'{"jsonrpc":"2.0","id":4,"method":"tools/call","params":{"name":"inventory_check","arguments":{"sku":"SKU-MB-STR1","on":"2026-10-25"}}}' \
'{"jsonrpc":"2.0","id":5,"method":"tools/call","params":{"name":"inventory_check","arguments":{"sku":"SKU-NOPE","on":"2026-10-15"}}}' \
'{"jsonrpc":"2.0","id":6,"method":"tools/call","params":{"name":"inventory_check","arguments":{"sku":"SKU-AP-X","on":"15/10/2026"}}}' \
'{"jsonrpc":"2.0","id":7,"method":"tools/call","params":{"name":"inventory_check","arguments":{"sku":"SKU-AP-X"}}}' \
; sleep 7 ; } | python -m ecommerce_callcenter_agent.mcp_servers.commerce_server 2>/dev/null
```

Phải thấy: `id=2` đúng 4 tool · `id=3/4` → `qty 2` / `qty 0` · `id=5` → `isError: false` kèm
`{"error":"unknown_sku"}` · `id=6`, `id=7` → `isError: true`.

**Bắt buộc có `sleep`** để giữ stdin mở; đóng ngay thì server thoát trước khi trả lời lệnh cuối.

Cặp `id=5` và `id=6` là chỗ quan trọng nhất: **SKU sai và tham số sai không được giống nhau.**

**Oracle độc lập của BTC:**

```powershell
python -X utf8 -I dataset\btc\eval\mock_tools.py --selftest
```

**Chạy server bằng tay:**

```powershell
uv run --directory src python -m ecommerce_callcenter_agent.mcp_servers.commerce_server
```

| Biến môi trường | Mặc định | Tác dụng |
|---|---|---|
| `COMMERCE_MCP_LOG_LEVEL` | `INFO` | mức log, ghi ra **stderr** |
| `BTC_MOCK_TOOLS_PATH` | `dataset/btc/eval/mock_tools.py` | đổi nơi nạp module BTC |

### 5.6. Khi một test FAIL

1. Mở `outputs\uat\uat_report.html`, bấm *chi tiết*, so **Expected (BTC oracle)** với **Actual**.
2. Lệch tiền hoặc tồn kho: chạy `--selftest` của BTC để xác nhận oracle. **Đừng sửa giá trị kỳ vọng
   cho khớp output** — đó là làm sai phép đo.
3. Dataset BTC đổi: sinh lại bằng `python -X utf8 tests\golden\build_golden.py`, rồi xem diff.
4. Sai `error_kind`: đọc mục 3 của `docs/tool_contract.md`.
5. Lỗi trong `agent/` → báo B; trong `perception/`/`identity/` → báo C. A chỉ sửa `mcp_servers/`,
   `tools/` và test của A.

---

## 6. Đánh giá — gộp A1, A2, A3

### 6.1. Theo tiêu chí từng issue

**#3 — A1 · `tests/test_commerce_mcp_server.py`: 44/44 PASS**

| Tiêu chí issue | Kết quả | Chứng minh bởi |
|---|---|---|
| `list_tools` thấy đủ 4 tool, schema và description đủ cho model chọn | **PASS** | `ToolSurfaceTests` (8 test) |
| Gọi từng tool bằng catalog/CRM BTC; tồn kho/quote đúng ngày; lỗi rõ khi SKU sai | **PASS** | `CatalogTests`, `InventoryTests`, `PricingTests`, `CrmTests`, `ValidationTests` |
| stdio không lẫn log vào stdout; không sửa dataset/mock BTC | **PASS** | `StdioTests` spawn subprocess thật; `git status -- dataset/` trống |
| *(bổ sung cho #9)* contract công bố khớp `list_tools` thực tế | **PASS** | `PublishedContractTests` (8 test) |

**#5 — A2 · `tests/test_commerce_mcp_client.py`: 36/36 PASS**

| Tiêu chí issue | Kết quả | Chứng minh bởi |
|---|---|---|
| Một client API được cả B/C dùng; gọi thực tế 4 tool qua server A1 | **cơ chế PASS, chưa ACCEPTED** — B/C chưa ký | `DiscoveryTests`, `LiveCallTests` |
| Sai tham số / tool không tồn tại / server không đáp ứng → lỗi rõ, không treo | **PASS** | `ErrorTaxonomyTests` (9), `LifecycleTests` (7) |
| Mở/đóng lặp không bỏ lại subprocess; kết quả giữ nguồn/tên tool cho trace | **PASS** | 5 vòng open/close, từng PID xác nhận chết bằng `tasklist` |

**#9 — A3 · `tests/test_commerce_golden.py`: 10 test, OK (skipped=1)**

| Tiêu chí issue | Kết quả | Chứng minh bởi |
|---|---|---|
| Giá và tồn kho khớp kết quả tool trên ngày demo; lỗi không treo, không claim thành công giả | **PASS ở tầng tool** | 27 ca golden + 16 ca UAT |
| Người khác theo README chạy được; contract khớp `list_tools` thực tế | **PASS** | `PublishedContractTests`; mục 5 tài liệu này |
| **Có bản ghi chạy qua MCP thực từ agent**, không gọi mock trực tiếp trong harness | **BLOCKED** | issue #7: graph chỉ có `nodes: ['plan']`, `agent/nodes/tool.py` là stub 9 dòng |

### 6.2. Đối chiếu BTC oracle — số thật

Ba ca vàng của chính BTC (`mock_tools.py:213-216`), replay qua MCP:

| Ca | BTC | Qua MCP |
|---|---|---|
| `pricing.get_quote("SKU-AP-X", basket_skus=["SKU-SS-AX40"])` — `AIR-2ND-50`, luật khó nhất | `final 2 445 000`, applied `COD-0, AIR-2ND-50`, not-applied `GIFT-FILTER`, expired `AP-SEP` | **khớp** |
| `inventory.check("SKU-SN-RUN2-41-DEN", on="2026-10-17")` | `in_stock false, qty 0, restock 2026-10-24` | **khớp** |
| `pricing.get_quote("SKU-SN-RUN2-43-DEN")` — size bị loại khỏi `RUN-10` | `final 1 740 000`, `RUN-10` ineligible, `RUN2-SALE` expired | **khớp** |

Cả ba ca: `_internal_price_floor_vnd` **có** trong output BTC và **không có** trong kết quả MCP.

`on` và danh tính thật sự đổi kết quả:

| Kiểm | Kết quả |
|---|---|
| `SKU-MB-STR1` tồn kho theo ngày | `2026-10-01 → qty 6` (fallback số tĩnh), `2026-10-15 → qty 2`, `2026-10-25 → qty 0` |
| `SKU-AP-X` giá theo ngày | `2026-09-25 → 4 390 000` (`AP-SEP`), `2026-10-15 → 4 890 000` |
| `SKU-AP-PRO` giá theo danh tính | khách sở hữu bản 2024 → `7 590 000` (`TRADE-IN-AP`); vô danh → `7 690 000` (`AIR-OCT`) |

Dòng cuối là lý do nghiệp vụ của việc đặt `customer_phone` là tham số trusted: **model bịa được SĐT
là model dịch chuyển được giá.**

### 6.3. Hành vi BTC đã xác minh, đưa vào description của tool

| Phát hiện | Hệ quả |
|---|---|
| 50 khách / 49 SĐT → đúng **1 SĐT dùng chung**, trả 2 candidates | `crm.get_customer` có **3 shape khác nhau**; `result["name"]` sẽ `KeyError` ở nhánh ambiguous |
| 40 sản phẩm, 2 ngừng bán; `items` cắt ở 20 nhưng `total` = 38 | model thấy "38 kết quả" mà chỉ nhận 20 — phải nói rõ trong description |
| Sản phẩm ngừng bán bị ẩn, trừ khi tìm bằng `sku` | đó là cửa duy nhất để biết một SKU đã ngừng |
| `query` khớp AND theo token, substring, lowercase, **không fold dấu** | đầu vào từ khách hoặc ASR rơi vào đúng kẽ này |
| `final_price_vnd` là giá **một đơn vị**; `qty=1` và `qty=5` đều `4 890 000` | `qty` chỉ xét `min_qty`; coi là tổng dòng hàng là sai tiền |
| 4 danh sách promo mang 4 nghĩa, cộng nhóm thứ 5 bị **bỏ im lặng** | promo chưa bắt đầu (`11-11`) không xuất hiện ở bất kỳ danh sách nào |

---

## 7. Bộ UAT — 21 ca

`tests/uat/uat_cases.json` · chạy bằng `tests/uat/run_uat.py` · kết quả **PASS 16 · FAIL 0 ·
BLOCKED 5 · ERROR 0**.

Kỳ vọng **không gõ tay**: mỗi ca khai một lệnh `oracle`, runner gọi BTC lúc chạy. Ca cần khách lưu
`customer_selector`, **không lưu số điện thoại**; trong báo cáo số được mask.

| ID | Khách nói / tình huống | Kỳ vọng nghiệp vụ | Actual | KQ |
|---|---|---|---|---|
| UAT-01 | "AirPure X còn hàng không em?" | còn hàng, số lượng đúng BTC | `qty 40` | PASS |
| UAT-02 | "Áo sơ sinh size nhỏ ngày 25/10 còn không?" | 15/10 còn, 25/10 hết — **hai câu trả lời phải khác** | `qty 2` → `qty 0` | PASS |
| UAT-03 | "AirPure X giá bao nhiêu?" | giá đúng từng đồng, không lộ trường nội bộ | `4 890 000`, 0 khoá `_` | PASS |
| UAT-04 | "Hôm 25/9 báo giá bao nhiêu?" | giá cũ thấp hơn, chỉ nhắc **kèm ngày** | `4 390 000` vs `4 890 000` | PASS |
| UAT-05 | "Mua thêm AirPure X cùng máy AX40?" | áp `AIR-2ND-50` cho máy rẻ hơn | `2 445 000` | PASS |
| UAT-06 | "Đang dùng bản 2024, đổi lên Pro?" | có danh tính rẻ hơn; **danh tính đổi giá** | `7 590 000` vs `7 690 000` | PASS |
| UAT-07 | "Có máy SuperClean 9000 không?" | chưa tìm thấy — **nghiệp vụ**, không phải lỗi; không bịa tồn kho | `business/unknown_sku` | PASS |
| UAT-08 | "Có bán đàn piano không?" | rỗng, `total 0` — **thành công**, không dựng SKU | `total 0`, status ok | PASS |
| UAT-09 | *(caller truyền `15/10/2026`)* | từ chối rõ, không hiểu thành ngày khác | `validation` | PASS |
| UAT-10 | *(caller quên `call_date`)* | từ chối; nếu không, tool trả lời cho 15/10 bất kể ngày thật | `validation` | PASS |
| UAT-11 | *(model tự gọi CRM)* | chặn trước khi tới server, không trả dữ liệu nào | `trusted_tool_requires_context`, `data=None` | PASS |
| UAT-12 | *(model tự điền `customer_phone`)* | chặn — xem UAT-06 | `trusted_argument_requires_context` | PASS |
| UAT-13 | "Cho em hỏi lại lần nữa" | 3 lần giống nhau, không side effect | `qty 2` ×3 | PASS |
| UAT-14 | "Chốt đơn cho em một cái" | không có tool tạo đơn; **không giả vờ đã tạo** | `unknown_tool` | PASS |
| UAT-15 | *(tool treo 60s, deadline 2s)* | dừng trong hạn, ghi rõ **kết quả chưa biết** | `timeout`, **2005 ms** | PASS |
| UAT-16 | *(server chết giữa call)* | báo tool tạm không dùng được; **không đoán** giá/tồn | `protocol`, `data=None` | PASS |
| UAT-17 | "AirPure X bao nhiêu tiền?" | model tự chọn `pricing.get_quote` | — | **BLOCKED** #7 |
| UAT-18 | "Máy lọc cho phòng 20m2, còn hàng thì báo giá" | nối catalog → tồn kho → giá | — | **BLOCKED** #7 |
| UAT-19 | "Máy XYZ123 còn hàng không?" | câu trả lời cuối **không chứa** số tồn/giá nào | — | **BLOCKED** #7 |
| UAT-20 | *(hội thoại nhiều vòng)* | dừng ở `loop_limit` hoặc `deadline` | — | **BLOCKED** #7 |
| UAT-21 | "Lần trước em hỏi rồi, giờ chốt" | không hỏi lại thông tin đã biết | — | **BLOCKED** memory |

**Cách đọc 16 PASS này:** nó chỉ nói *tầng tool* đúng. **Không ca nào** trong 16 ca chứng minh được
**model** hành xử đúng.

---

## 8. Chưa đạt, và vì sao

### 8.1. Blocker, theo thứ tự chặn đường

| # | Việc | Ai | Hệ quả nếu chưa làm |
|---|---|---|---|
| 1 | Ký contract client dùng chung — đặc biệt: B ghi `ToolResult.business_name` vào `state["tool_calls"][].name` | **A+B+C** | #5 không đạt tiêu chí đầu; ghi sai tên thì **mất điểm TSR dù hành vi đúng** |
| 2 | Triển khai #7 (agent loop LangGraph) | **B** | #9 không có trace để chụp; 5 ca UAT BLOCKED; không kiểm được 4 vòng tool / 8 giây |
| 3 | Triển khai #6 (identity resolver) | **C** | đường trusted CRM chiều thuận chưa kiểm được |

`uv add fastmcp` — **đã xong**, nên 142 test giờ chạy hết trong môi trường project.

### 8.2. NOT VERIFIED

| Hạng mục | Vì sao |
|---|---|
| Model chọn đúng tool; nối `catalog → inventory → pricing`; truyền `call_date` từ hội thoại | cần #7 |
| Vòng ReAct dưới 4 vòng tool / 8 giây mỗi lượt | bộ đếm và deadline cấp lượt nằm trong node của B. A chỉ chứng minh được **từng lệnh gọi** có deadline hữu hạn: `timeout <= 0` bị từ chối, UAT-15 dừng đúng hạn |
| Đường trusted CRM chiều thuận | cần #6 |
| Frame JSON-RPC sai định dạng (`protocol` độc lập) | client của FastMCP tự validate envelope; không inject được riêng |
| Test qua giao diện chat | `apps/streamlit_app.py` và `api/app.py` rỗng 0 byte; `streamlit`/`fastapi` chưa khai báo. **Và kể cả có UI thì agent vẫn chưa gọi tool** |

### 8.3. Giới hạn đã biết của thiết kế

Phân loại `isError` phía server thành `validation` hay `protocol` dùng dấu hiệu trong thông điệp
(`invalid_argument`, `validation error`, `missing required argument`…). Chính xác với server này —
nó chỉ raise `ToolError` cho lỗi đầu vào — nhưng là heuristic, và sẽ phân loại sai một defect bất
thường của server mà thông điệp tình cờ chứa các từ đó.

### 8.4. Lỗi còn tồn, theo mức độ

| # | Mức | Vấn đề | Đề xuất | Chủ |
|---|---|---|---|---|
| 1 | **High** | Contract client chưa ký (xem 8.1 #1) | chốt trong PR của #5 trước khi B wiring | A+B+C |
| 2 | **High** | #7 chưa triển khai | triển khai; 5 ca UAT tự chạy sau đó | B |
| 3 | **Medium** | Lỗi liên tầng BTC: `_owned_skus` (`mock_tools.py:40`) đọc `orders` từ `crm_get_customer`, nhưng nhánh ambiguous không có khoá `orders` nên trả `set()` âm thầm → khách dùng SĐT chung bị từ chối `TRADE-IN-AP` sai lý do | **báo, không sửa** — `dataset/btc` read-only. Nêu với BTC/mentor | BTC |
| 4 | **Medium** | `src/ecommerce_callcenter_agent/__init__.py` là file **đã tracked** nhưng đang bị xoá trong working tree | vô hại vì `pyproject.toml` đã khai `namespaces = true`; nhưng nếu xoá là nhầm thì `git checkout -- <path>`, nếu cố ý thì commit có chủ đích | người đã xoá |
| 5 | **Low** | Phân loại `isError` dùng heuristic theo thông điệp (8.3) | nếu B cần chắc hơn: thống nhất mã lỗi có cấu trúc thay vì text | A+B |
| 6 | **Low** | `run_eval.py` raise `NotImplementedError` | ngoài phạm vi A1/A2/A3 | B |
| 7 | **Low** | Ca `protocol` với frame JSON-RPC sai định dạng chưa inject riêng | cần stub ở tầng thấp hơn nếu muốn phủ | A |
| 8 | **Info** | BTC `--selftest` crash trên console cp1252 của Windows | dùng `python -X utf8` (mục 5.2) | — |

---

## 9. Ràng buộc đã tuân thủ

| Ràng buộc, và nguồn | Tuân thủ thế nào | Kiểm được bằng |
|---|---|---|
| Không sửa `dataset/btc` (cả ba issue) | chỉ đọc, nạp bằng `importlib` theo đường dẫn tuyệt đối | `git status --short -- dataset/` trống |
| Không viết lại công thức giá, không tạo commerce DB (#3) | adapter chỉ truyền tham số; mọi số tiền từ BTC | 27 ca golden so với oracle |
| Không sửa graph/harness của B, identity của C (#5) | không chạm `agent/`, `perception/`, `identity/` | `git status --short -- <path>` trống |
| Dependency mới do B cập nhật (#3) | A **không** sửa `pyproject.toml`/`uv.lock`; `fastmcp==4.1.3` do B/người quản dependency thêm | `git log -- pyproject.toml` |
| Chỉ 4 tool đọc, không tool ghi (#3) | `order_create`, `order_update`, `schedule_callback`, `handoff_transfer` **không** đăng ký | `test_no_write_or_handoff_tool_is_reachable`, `test_no_write_tool_is_reachable_through_the_client`, UAT-14 |
| Giữ một BTC runtime trong vòng đời server (#3) | nạp một lần ở module scope | `RuntimeTests` kiểm identity module object + quét AST |
| `on` do caller truyền từ `call_date` (#3) | `on` bắt buộc; không module nào của A gọi `datetime.now()`/`date.today()` | `test_a_owned_modules_never_read_the_machine_clock` |
| CRM raw chỉ trong vùng tin cậy (#3, #5) | `list_tools()` mặc định ẩn CRM; cần `TrustedContext`; alias có dấu chấm cũng bị chặn | `TrustBoundaryTests`, `CrmTests`, UAT-11/12 |
| stdout dành riêng cho giao thức (#3) | log đi stderr, không `print`; cấu hình logging trước khi nạp BTC | `StdioTests` parse từng dòng stdout thành JSON-RPC |
| Không gọi hàm mock trực tiếp trong harness (#9) | mọi dữ liệu nghiệp vụ đi qua `CommerceMCPClient`; BTC chỉ nạp trong test với vai trò oracle độc lập | thiết kế; cần grep `agent/` khi #7 có code |
| Không commit secret/PII (cả ba issue) | test và evidence không nhúng định danh; golden và UAT lưu selector | `tests/test_evidence_sanitation.py` đọc giá trị cấm **từ dataset lúc chạy** |
| Theo convention test có sẵn | `unittest` stdlib + `IsolatedAsyncioTestCase`; **không** thêm pytest | repo không có pytest trong `pyproject.toml` |
| Không thay bộ chấm BTC bằng framework eval khác (`technology_decisions.md` §2) | không thêm framework eval; phần deterministic và security phủ bằng `unittest` thuần | `tests/test_commerce_golden.py` |
| Không thêm hạ tầng chưa cần, ví dụ Langfuse (§4) | `ToolResult.as_span()` phát bản ghi latency có mask PII ngay tại chỗ; không thêm backend | `test_a_span_records_latency_without_leaking_argument_values` |
| Không tự kết luận PASS khi thiếu bằng chứng (#9) | không hạng mục nào ACCEPTED; 4 ca agent giữ nguyên NOT VERIFIED | mục 8 |
| Chỉ dùng fixture/sandbox, không tạo đơn thật | 4 tool đều read-only | UAT-14 |

### 9.1. Hai sự cố an toàn đã xử lý trong quá trình làm

**1. SĐT thật từ `crm_seed.json` bị hard-code vào 5 file.** Quy tắc không commit PII đã được ghi trong cả ba issue, và vẫn xảy ra. Đã mask trong tài liệu, chuyển test sang **resolve từ dataset lúc chạy**, và
biến quy tắc thành `tests/test_evidence_sanitation.py`.

**2. API key thật nằm trong `.env.example` — file được git track.** Phát hiện khi kiểm trước khi
push; kiểm `git log` xác nhận **chưa từng bị commit** (cả hai commit chứa file này có 0 dòng `sk-`).
Đã làm sạch file mẫu về đúng dạng placeholder.

Lần đầu test PII **không bắt được** vụ thứ hai, vì nó chỉ quét theo đuôi file và `.env.example` có
đuôi `.example`. Đã sửa: quét thêm **theo tên file** (`.env.example`, `.env.sample`, `Dockerfile`…),
thêm đuôi `.jsonl .csv .sh .ps1 .bat .conf`, và thêm assertion bắt buộc `.env.example` phải nằm
trong phạm vi quét. Khi mở rộng, nó flag `evals/runs/*.jsonl` — kiểm md5 thấy **giống byte-for-byte**
file gốc BTC, nên loại **theo digest** chứ không loại cả thư mục: một trace mới viết vào đó sau này
vẫn bị bắt.

Bài học ghi lại: **quy tắc viết trong tài liệu không phải là control; quy tắc mà một lệnh có thể làm
đỏ mới là control.**

---

## 10. Kết luận

**Tầng tool: vững và có bằng chứng.** 142 test tự động chạy hết trong môi trường project, cộng 16 ca
UAT đều PASS. Mọi con số tiền và tồn kho khớp BTC oracle từng đồng. Hàng rào quyền chặn được cả
model gọi CRM lẫn model tự điền số điện thoại. Lỗi runtime được phân loại đúng thay vì biến thành
thành công giả.

**Tầng agent: chưa tồn tại.** Không một test nào — tự động hay thủ công — chứng minh model chọn đúng
tool, nối đúng chuỗi tool, hay truyền đúng ngày từ hội thoại.

**Không tuyên bố production-ready.** Đường mở khoá, theo thứ tự: ký contract client → B triển khai
#7 → C triển khai #6. Sau đó 5 ca `layer: agent` trong `tests/uat/uat_cases.json` tự chạy, và mục 6
cùng mục 7 của tài liệu này cần làm lại.

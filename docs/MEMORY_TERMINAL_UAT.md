# Nghiệm thu bộ nhớ bằng tay — terminal

> Dành cho người kiểm thử: **ông tự gõ tiếng Việt, agent thật trả lời.** Không script, không
> mock, không benchmark. 812 test xanh **không** đồng nghĩa nghiệm thu đạt.

## Chạy

```powershell
.\.venv\Scripts\Activate.ps1

# Cuộc gọi đầu, DB riêng cho UAT (nằm ngoài git)
python -X utf8 scripts\chat_memory.py --db runs\terminal-uat\uat.db

# Điều kiện đối chứng: cùng graph, cùng tool, KHÔNG bộ nhớ
python -X utf8 scripts\chat_memory.py --db runs\terminal-uat\uat.db --baseline

# Terminal thứ hai: xem DB thay đổi theo thời gian thực
python -X utf8 scripts\watch_memory.py --db runs\terminal-uat\uat.db
```

Cần credentials trong `.env` và MCP server `commerce`. Bản không cần cả hai:
`scripts/demo_memory.py`.

## Lệnh

| Lệnh | Cho ông thấy |
|---|---|
| `<câu tiếng Việt>` | Gửi thẳng vào `AgentRuntime` thật |
| `/status` | Chế độ · phiên · ngày nghiệp vụ · định danh · bộ nhớ/commerce có không. **Không in SĐT** |
| `/working` | Bộ nhớ trong phiên, **đúng projection model được thấy** — không scope key, không evidence |
| `/memory` | Profile · Episodic · Journey · QuoteHistory của khách **đã chốt định danh** |
| `/trace` | Lượt vừa rồi: tool nào chạy, ghi gì, **fact nào agent thực sự nói ra** |
| `/brief` | Call brief — đúng thứ cuộc gọi sau nhận được |
| `/newcall` | Phiên mới, Working rỗng, ngày +1, **SQLite giữ nguyên** |
| `/close` | Đóng cuộc gọi qua lifecycle API thật, chọn outcome, duyệt tóm tắt |
| `/db` · `/help` · `/quit` | File SQLite · danh sách lệnh · thoát không đóng cuộc |

Lệnh gõ sai **không** được gửi cho model — guard nằm sau mọi lệnh thật, vì đặt trước nó từng
ăn luôn `/close`.

## Ba phép thử quan trọng nhất

**Xuyên phiên** — gõ vài lượt, `/close`, rồi `/newcall`. Call brief của phiên mới phải có
`is_returning: true` và `must_not_ask`.

**Restart thật** — `/quit`, rồi chạy **tiến trình mới** với cùng `--db`. Checkpointer là
in-memory, nên Working **phải** rỗng; mọi thứ phiên mới biết đều từ SQLite. Working mất là
**đúng thiết kế**, không phải lỗi.

**Đối chứng** — cùng câu hỏi với `--baseline`. Không call brief, `/memory` từ chối, agent phải
hỏi lại những điều phiên trước đã biết.

## Ma trận UAT

Ông đánh PASS/FAIL. Tách hai loại:

- **System PASS** — trạng thái bộ nhớ, tool, receipt, quyền, giá đều đúng.
- **Conversational PASS** — câu trả lời tự nhiên, có dùng bộ nhớ, không hỏi lại vô ích.

Recall đúng mà agent không nói ra thì **owner là Prompt/Respond**, không sửa Memory.

| ID | Thử gì | Kỳ vọng | Xem bằng |
|---|---|---|---|
| U01 | Nói nhu cầu, màu, diện tích | slot `stated`/`confirmed` đúng evidence, không tự nâng | `/working` |
| U02 | Agent hỏi đóng → lượt sau "đúng rồi" | xác nhận muộn lên Profile | `/working` `/memory` |
| U03 | "thôi lấy trắng" rồi đổi SKU | không hai giá trị active cùng scope; quote cũ `stale` | `/working` |
| U04 | Có báo giá, rồi đổi qty/ngày | **không** dùng giá cũ làm giá hiện hành | `/working` `/trace` |
| U05 | Agent tra giá nhưng **chưa nói ra** | **không** tạo QuoteHistory | `/memory` |
| U06 | Cuộc A chốt fact → `/newcall` | recall đúng, agent không hỏi mở lại | `/brief` `/memory` |
| U07 | `/quit` → tiến trình mới, cùng DB | Working rỗng; Profile/Episodic/Journey đọc lại được | `/status` `/memory` |
| U08 | SĐT dùng chung → `ambiguous` | `/memory` **từ chối**; Working của người đang nói vẫn an toàn | `/memory` |
| U09 | Đổi người giữa phiên | Working riêng reset, không rò, không link nhầm khách | `/working` |
| U10 | Hội thoại dài + nhiều tool | tóm tắt trước khi cắt; pending/cart/confirmed không mất | `/working` |
| U11 | Hẹn gọi lại → phiên khác | cùng Journey đúng nhu cầu; **không** tự nhận đã hẹn được lịch | `/memory` |
| U12 | full vs `--baseline` | baseline không đọc/ghi history; identity + commerce vẫn chạy | `/status` `/memory` |
| U13 | Tool timeout / model lỗi / retry | không success giả, không commit trùng, terminal không sập | `/trace` |
| U14 | `/status` `/memory` khi chưa resolve | không lộ SĐT, prompt thô, secret, bộ nhớ riêng | `/status` `/memory` |
| U15 | Nhắc sản phẩm cụ thể rồi nhắc tên loại chung | giữ fact cụ thể (PR-14); chỉ đổi thật mới supersede | `/memory` |

## Những gì đã tự chạy được một lượt thật

Một lượt qua `AgentRuntime` thật, `--session uat-a --date 2026-10-15`:

| | |
|---|---|
| Định danh | `resolved` → `C001` |
| Tool đã gọi | `catalog.search` · `pricing.get_quote` · `inventory.check` |
| Đã ghi | `trait.room_area_m2` (Profile) · quote (QuoteHistory) · 3 episode event |
| Journey | `product:SKU-AP-X` · `consulting` · 1 cuộc |
| `facts_used` | `room_area_m2`, `price_quoted_vnd` — **bộ nhớ được dùng thật** |
| Độ trễ | tổng 7 526 ms · đọc **0.2 ms** · ghi **7.0 ms** |

## Giới hạn, và ai sở hữu

| Giới hạn | Owner |
|---|---|
| `/mode` đổi full↔baseline **trong tiến trình** — chưa có. Phải khởi động lại với `--baseline` | — (chủ ý: mode là cấu hình của host, không đổi giữa phiên) |
| `/date` tự do — chưa có. `/newcall` tự +1 ngày | — |
| `/report` xuất phiếu UAT — chưa có. Dùng `<db>.turns.jsonl` | — |
| RQR **không đo được** — `AgentResponse` thiếu `questions[]`/`claims[]` (CD-03) | contract agent |
| TSR **bị chặn cấu trúc** — không có `order.create` | commerce |
| Journey không tới được `ordered` / `callback_scheduled` | commerce |
| Vài candidate hiện `refused` với `reason: null` trong `/trace` — khó đọc, không sai dữ liệu | memory (nhỏ) |

## Trước khi gõ

- `--db` trỏ vào `runs/terminal-uat/` — **ngoài git**, dùng dữ liệu giả. Đừng chạy trên DB thật.
- Không commit transcript, `.db`, SĐT, token. `runs/` đã nằm trong `.gitignore`.
- `/newcall` **không** xoá Profile/Episodic. `/quit` **không** đóng cuộc gọi — chỉ `/close`.
- `/close` chưa gõ thì episode vẫn **đang mở**, và cuộc sau sẽ không thấy nó trong brief.

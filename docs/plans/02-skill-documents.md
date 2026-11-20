# 02 — Viết bộ skill theo domain (chỉ tài liệu + registry)

Thiết kế: mục 18.5.7. Song song được với các plan 02 khác.
Branch: `refactor/02-skill-documents`.

## Mục tiêu

Tạo 8 skill mới dạng `SKILL.md` theo đúng khung đang có, và cho registry nạp được chúng.
**Không** đổi selector, render hay prompt. Selector vẫn chỉ chọn `order-completion`, nên hành vi hệ thống không đổi.
Việc chọn skill theo stage để ở plan 05.

## Bối cảnh code hiện tại

| Chỗ | Nội dung |
|---|---|
| `skills/order-completion/SKILL.md` | Mẫu duy nhất: frontmatter `name` + `description`, thân Markdown có các mục `##`, viết tiếng Anh |
| `skills/registry.py` | `ALLOWED = ("order-completion",)`; `_parse` bắt buộc frontmatter đúng regex, `name` trùng tên thư mục, có `description`, thân không rỗng, **≤ 4000 ký tự** (`MAX_BODY_CHARS`); `load()` raise nếu skill hỏng |
| `skills/render.py` | `SKILL_BUDGET_TOKENS = 320`, chỉ render các mục trong `_SECTIONS` (hiện chỉ cho `order-completion`) |
| `tests/skills/test_skill_registry.py`, `test_skill_contract.py` | Test hợp đồng skill |
| `dataset/btc/policy/playbook-telesale.md` | PB-01 → PB-11 (nguồn nội dung) |
| `docs/archive/stage_map.md` | Stage S1–S6, H1, flow FL01–FL10 |

## File được tạo / sửa

| File | Việc |
|---|---|
| `skills/returning-opening/SKILL.md` | Mới |
| `skills/needs-discovery/SKILL.md` | Mới |
| `skills/product-advice/SKILL.md` | Mới |
| `skills/objection-handling/SKILL.md` | Mới |
| `skills/callback-scheduling/SKILL.md` | Mới |
| `skills/price-change/SKILL.md` | Mới |
| `skills/after-sales-support/SKILL.md` | Mới |
| `skills/handoff/SKILL.md` | Mới |
| `skills/registry.py` | Thêm 8 tên vào `ALLOWED` |
| `tests/skills/test_skill_domain_set.py` (mới) | Test |

## Quy tắc viết mỗi skill (bắt buộc)

1. **Ngôn ngữ:** tiếng Anh, giống `order-completion` (prompt hệ thống hỗn hợp; giữ một ngôn ngữ cho skill để digest ổn định).
   Câu mẫu nói với khách viết bằng tiếng Việt trong ngoặc kép.
2. **Frontmatter:**
   ```
   ---
   name: <đúng tên thư mục>
   description: >
     Use when ... Not for ...
   ---
   ```
3. **Thân** gồm đúng các mục, theo thứ tự:
   - Một đoạn mở đầu không tiêu đề: `Guidance, not authorisation: identity, stock, pricing and every write are decided by tools and code.`
   - `## Steps` — danh sách đánh số, mỗi bước một hành động.
   - `## Do not` — gạch đầu dòng.
   - `## Stop when` — gạch đầu dòng.
4. **Không chứa số liệu** (giá, %, số ngày, hạn KM). Viết "the promotion's end date from the pricing tool", không viết "16/03".
5. **Không** lặp lại quy tắc chung đã có trong `CHAT_SYSTEM_PROMPT` (không bịa giá, PII…). Chỉ viết điều riêng của tình huống.
6. Mỗi thân **≤ 1500 ký tự**, để sau này render vừa ngân sách 320 token.

## Nội dung từng skill

Dàn ý chi tiết ở **thiết kế mục 18.5.7** (phần "Nội dung từng skill"). Chuyển từng gạch đầu dòng ở đó thành `Steps` / `Do not` / `Stop when`.
Bảng dưới là phần `description` và các ý **bắt buộc phải có**:

| Skill | `description` (Use when … Not for …) | Ý bắt buộc |
|---|---|---|
| `returning-opening` | Use when a returning customer opens a call and the brief has unfinished business. Not for new customers or after-sales requests. | Greet by stored name/honorific; one continuation sentence with at most two items (product + open blocker), dated past price; end with one question about the blocker; if the brief contradicts what the caller says, ask one identity confirmation question; stale price/promo is never stated as today's |
| `needs-discovery` | Use when a required slot for the product category is still missing. Not when the customer already named a product or asked a price. | Ask one missing slot per turn; skip slots in must_not_ask; known slot → confirmation question only, at most once per call; budget is optional |
| `product-advice` | Use when advising on products after needs are known. Not for objections, ordering or after-sales. | 1–2 products, each with one reason tied to a customer fact; figures only from tool results in context; variant surcharge → quote the variant price; unknown in documents → say so, note it, promise follow-up (PB-05); end with an open question, no pressure |
| `objection-handling` | Use when the customer objects to price or compares with a competitor. Not for deferrals. | Acknowledge in one sentence; value items present in documents; current promotion if any; never confirm/deny competitor price, never disparage; no discount beyond programmes; bulk order → manager review (PB-02/PB-04); optionally one cheaper alternative that still fits the customer's slots |
| `callback-scheduling` | Use when the customer needs to consult family or think it over, or asks to be called back. Not when they decline. | Respect the deferral; ask a concrete day and time window; only with a concrete time call `schedule.callback`; vague "later" → record as no fixed time, do not schedule; holiday → nearest working day; mention promotion end once if still active; after three sessions without purchase do not propose proactive callbacks (PB-11) |
| `price-change` | Use when the price, promotion or stock differs from what was told before, or a promotion has expired. Not for first-time quotes. | State old info with its date and current info from tools; expired promotion → short apology, no promise to honour it, current programme if any, exception request → handoff; out of stock → public restock date or successor/equivalent SKU; cross-channel price difference → acknowledge, explain time-bound promotions, do not blame (PB-10) |
| `after-sales-support` | Use for order status, complaints, returns or exchanges before a concrete action is chosen. Not for new purchases. | Identify the order by the customer's order id or `order.status` on the verified phone; low-trust identity (self_identified/self_registered) → order id required; check policy version by order date; concrete change → switch to order-completion; complaint → short apology, straight to the point, at most one confirmation question; no new sales pitch |
| `handoff` | Use when a transfer to a human is required or allowed. Not when tools or policy can answer. | One sentence on why; never answer out-of-scope medical/child-safety content (PB-06); asked if human or bot → honest AI answer and offer a human (PB-07); `handoff.transfer` with a complete brief; say "transferred" only after the tool succeeds; on failure apologise and offer `schedule.callback`; never transfer twice in a call |

## Bước

1. Tạo 8 thư mục và file `SKILL.md` theo quy tắc trên.
2. `skills/registry.py`: đổi `ALLOWED` thành tuple gồm `"order-completion"` và 8 tên mới, **sắp xếp theo alphabet**.
3. Đọc `skills/runtime.py`: `skills()` nạp mọi skill trong `ALLOWED`. Đổi `ALLOWED` thì runtime nạp thêm nhưng `select()` vẫn chỉ trả
   `SKILL_ID = "order-completion"`. Xác nhận không có chỗ nào lặp qua mọi skill để chèn vào prompt
   (`grep -rn "skills()" src`). Nếu có thì dừng và ghi vào PR.
4. Test `tests/skills/test_skill_domain_set.py`:
   - `registry.load()` trả đủ 9 skill, không raise.
   - Mỗi skill mới: có đủ 3 mục `## Steps`, `## Do not`, `## Stop when`; thân ≤ 1500 ký tự; câu mở đầu chứa `not authorisation`.
   - Không skill nào chứa chữ số đi kèm đơn vị tiền/ngày/% (regex `\d[\d.,]*\s*(đ|vnd|%|ngày|day|days)` → không khớp).
   - Mỗi `description` chứa cả `Use when` và `Not`.
5. Chạy test skill hiện có để chắc không vỡ:
   ```
   uv run python -m unittest discover -s tests/skills
   uv run python -m unittest discover -s tests
   ```

## Tiêu chí hoàn thành

- [x] 9 skill nạp được, test xanh (`tests/skills`: 80 test; `unittest discover` (`PYTHONUTF8=1 SUDO_MEM0_RUNTIME=0`): 2317 test, chỉ còn 4 lỗi có sẵn từ baseline (`test_no_test_leak`, `A2SharedPhoneTests...refusal_is_recorded`, `CLITests...timeout_is_distinguished`, `test_evidence_sanitation`), không lỗi mới).
- [ ] Chạy `run_eval.py` với `SUDO_SKILL_RUNTIME=shadow` trên 1 kịch bản không lỗi (selector vẫn như cũ). *(chưa đo: cần chạy eval thật với OpenAI, tài khoản đang hết credit)*
- [x] Không đổi selector/render/prompt (đúng khi làm plan này: chỉ thêm tài liệu và `ALLOWED`; plan 05 sau đó mở rộng selector/render theo kế hoạch của nó).

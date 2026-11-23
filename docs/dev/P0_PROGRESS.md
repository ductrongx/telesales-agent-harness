# P0: tiến độ và việc còn lại (ghi 2026-11-23, dừng vì hết token)

Kế hoạch gốc: `C:\Users\nguye\.claude\plans\th-c-hi-n-l-p-k-noble-tiger-of-5f0b71c4-69f6-42ff-a098-6b84ecc15d76.md`
(9 bước: hiểu bằng Jev, quyết bằng code, host làm việc rõ ràng, LLM chỉ nói).

**Chưa commit gì.** HEAD vẫn là `2023967`. Có 34 file đã sửa + file mới (liệt kê ở cuối). Theo yêu cầu
trước đó: `dataset/generated/test_set/private_v2/` và `__MACOSX/` **không** đưa vào commit.

## Nguyên tắc đã chốt với người dùng
- Regex chỉ cho cấu trúc (tiền, ngày giờ, SĐT, SKU, mã đơn); ý định chỉ đọc từ `perception/intent.py` (Jev).
- Không vá bằng câu chữ của bộ test; test dùng câu tự viết hoặc reading giả. Không cờ bật/tắt, một kiến trúc.
- Jev lỗi/timeout ⇒ **an toàn**: host không ghi gì, guard không cho tạo đơn, model quyết chuyển máy.
- Cổng đo: **public** mỗi bước; **private_v2** ở bước 3, 5, 6 và lần cuối. OpenAI chỉ còn ~5 USD
  (một lần chạy public ≈ 0,75 USD, private_v2 ≈ 0,8 USD mỗi nhánh): **chỉ chạy bench khi thật cần**.

## ĐÃ LÀM (code + unit test của riêng phần đó đã qua)

**Nền (trước kế hoạch):** `perception/intent.py` (Jev, 11→12 câu hỏi, đọc 1 lần/lượt, lưu `state["intents"]`),
nối vào `turn_kind.classify_turn`, `handoff_rules` (`_verdict_from_readings`), `stage._read_signals`,
`skills/selector.select`. Đã gỡ vá theo dataset (`_DECIDES`, câu BTC trong `STYLE_REMINDER`).

**Bước 1 — đồng ý đơn đọc từ Jev:**
- `agent/checkout.py`: `_consent` và `consent_refusal` đọc `reading_at(state, index)`; xoá `only_asks`,
  `waits_on_answer`, `latest_customer_words`, các regex đồng ý.
- `perception/intent.py`: `reading_at`, `reading_for_turn` (tìm theo turn_id, dự phòng câu khách cuối),
  `set_offline_reader`, `configured()`.
- Test dùng reader offline `tests/intent_fixture.py` (đăng ký trong `tests/__init__.py`, key Jev để rỗng).
  Các luật regex cũ chuyển vào đây như test double.

**Bước 2 — trích ngày giờ:**
- `perception/datetimes.py`: `callback_slot(text, call_date) -> Slot | Ambiguous | None` (8/9 giờ không buổi ⇒ Ambiguous,
  khung giờ "3 tới 5 giờ" ⇒ không phải một mốc, giờ trơn không ngày ⇒ hôm nay, tên "chị Mai" không phải "mai").
- `agent/request.py`: `customer_time` trong `application_data`; `prompts/chat.py` hướng dẫn dùng `customer_time.at`.
- `scripts/eval/callback_slots.py`: đo (không gọi model) so với nhãn hẹn gọi lại.
  Kết quả: private_v2 35 nhãn ⇒ 32 khớp, 2 ambiguous, 1 none, **0 sai**; public 2 nhãn ⇒ 1 khớp, 1 ambiguous.
  Rủi ro dương tính giả: 1 lượt public, 2 lượt private_v2 không nhãn nhưng vẫn ra một mốc.
- `tests/test_callback_datetime.py` (13 test, đã thử với 4 ngày gọi khác nhau).
- **Lệch so với kế hoạch:** chưa tách `audio_dates.py` thành parser dùng chung; `datetimes.py` đang import
  các regex từ `audio_dates` (không đổi hành vi audio).

**Bước 3 — host tự hẹn gọi lại:**
- `intent.py`: câu `callback_agreed`. `agent/nodes/orchestrator.py`: `HOST_WRITE`, `_callback_moment`,
  `_callback_note`, `_host_callback` (điều kiện: `callback_agreed ≥ 0,7`, `revokes < 0,3`, `asks < 0,7`, đúng một Slot
  từ lời khách hoặc lời đề xuất của agent, đã định danh, không continuation, không chuyển máy bắt buộc, chưa có
  lịch thành công trong cuộc, một lần/lượt).
- `observe.py`: `host_write` không tính vòng model. `nodes/tool.py`: guard `callback_already_scheduled`.
  Prompt: lượt host đã đặt lịch thì không gọi lại tool, báo `callback_at` kết quả (+ `moved_from`).
- `tests/test_orchestrator_host_writes.py` (9 test gồm cả bước 5).

**Bước 4 — Jev sớm / ngắt tạm / làm nóng:**
- `runtime.py` tạo task `read_intent` ngay đầu lượt (`context.intent_task`, văn bản đã che PII), `working_node` chỉ await.
- `intent.py`: timeout 0,6 s; ngắt tạm (3 lỗi/30 s ⇒ bỏ qua 60 s); `warm_up()` (một lần/tiến trình) gọi ở
  `api/services.py` và `evaluation/runner.py`. Test breaker trong `tests/test_intent_reading.py`.

**Bước 5 — host tự tạo đơn (code xong):**
- `checkout.order_args_from_view`, `orchestrator._host_order` (điều kiện: `acts_now ≥ 0,7`, `order_topic=dat_moi`,
  `checkout_view` = ready, qty 1, không `price_changed_since_heard`, qua `assemble_order_create` + `order_refusal`,
  chưa có đơn thành công trong cuộc). Prompt: lượt host đã tạo đơn thì không gọi lại, đọc lại đơn theo kết quả.

**Bước 6 — gắn giá với sản phẩm (code xong):**
- `agent/verifier.py`: `bind_prices`, `bound_reply` (ghi `price_bound` vào timeline). Gọi ở 3 đường:
  `streaming.handle` (trước `check_sentence`), `respond.finalize_reply`, bản nháp trong `nodes/agent.py`.
- `tests/test_bind_prices.py` (9 test qua).

## CHƯA LÀM

**Chưa xác nhận (làm đầu tiên):**
1. Chạy lại **toàn bộ unit test**: `uv run python -X utf8 -m unittest discover -s tests -t .` (mốc trước đó 2.340 xanh).
   Hai lượt chạy nền lúc dừng (`runs/unit_step1.log`, một lượt test liên quan stream/verifier) **chưa có kết quả**;
   các bước 2–6 chưa từng chạy cả bộ. Nghi ngờ nhất: test stream/respond/verifier sau `bind_prices`, và test
   gọi `classify_turn`/`handoff_verdict` không qua `tests/__init__` (reading offline).
2. Chưa chạy `scripts/dev/check_test_leak.py` sau các thay đổi mới.
3. **Chưa chạy benchmark nào** sau các bước này (hết ngân sách). Chưa đo: TSR/HR, số vòng model/lượt, TTFT
   (Jev chạy song song trong runtime từ bước 4), tỉ lệ timeout/breaker, host đặt lịch/đơn có lệch nhãn không.

**Còn dở trong các bước đã làm:**
- Bước 3: `callback_in_past` chưa so cả giờ (hiện chỉ so ngày); chưa thử trên private_v2 cổng "0 lịch host lệch nhãn".
- Bước 5: `order_summary` trong `application_data` (để câu đọc lại đơn có nguồn cho verifier) **chưa làm**;
  chưa kiểm SAMPLE-01 (lời "lên đơn" là lượt cuối) ngoài unit test.
- Bước 6: chưa soát tay mẫu để chắc `bind_prices` không sửa nhầm câu so sánh; chưa đo HR trước/sau.

**Bước 7 — gợi ý sản phẩm bằng code (chưa bắt đầu):** `request.py` thêm `shop_suggestion` từ
`advisor.recommendation` + `advice_check` (cập nhật docstring `advisor.py` và comment request.py:~173);
`prefetch._alternatives_search`: `max_price_vnd = budget × advisor.BUDGET_TOLERANCE`; prompt gợi ý theo `shop_suggestion`.

**Bước 8 — prefetch + skill theo ý định (chưa bắt đầu):** `prefetch.py` dùng `order_topic` / `asks` / `objection`;
`skills/selector.py` chọn theo reading lượt hiện tại trước, stage dự phòng; xoá regex kích hoạt tương ứng.

**Bước 9 — dọn regex đoán ý + tài liệu (chưa bắt đầu):** xoá lexicon đoán ý còn lại ở `turn_kind.py`
(`_ORDER_INTENT`, `_DEFERRAL`, `_OBJECTION`, `_QUESTION_WORD`, `consents_to_order`, `revokes_order`...),
`handoff_rules.py`, `stage.py`, `selector.py` (giữ `_ACK_VOCAB`, mã đơn, tiền, ngày); cập nhật
`docs/ARCHITECTURE.md` (lớp hiểu ý, `host_write`) và `BENCHMARK.md` (bảng trước/sau từng bước).
Lưu ý: `tests/intent_fixture.py` đang tái dùng các regex trong `turn_kind.py`/`handoff_rules.py`; khi xoá phải
chuyển hẳn chúng vào fixture.

**Ngoài phạm vi đợt này (P2):** skill do frontend thêm + Jev chọn; rubric LLM-judge J01–J12 trong CI;
định tuyến model theo ý định; giám sát khi chạy thật; checkpoint bền.

## Gợi ý chạy tiếp (tiết kiệm ngân sách)
1. Chạy cả bộ unit test, sửa lỗi (miễn phí).
2. Làm bước 7, 8, 9 + các việc dở ở trên (miễn phí, chỉ code + test).
3. Chỉ sau đó chạy bench: `uv run python -X utf8 scripts/eval/bench.py --set public --runs 1 --model handover --out runs/p0/final`
   (~0,75 USD) rồi `--set private_v2 --runs 1` có Jev (~0,8 USD). Nếu muốn tách tác động của Jev thì chạy
   thêm nhánh `TYPESAFE_API_KEY=` (cùng chi phí). Tổng ~2,4 USD cho cả hai nhánh private_v2 + public có Jev.

## Lưu ý vận hành
- `.env` có `TYPESAFE_API_KEY` (đã gitignore, không commit). Key đã lộ trong chat ⇒ **thu hồi và tạo key mới** trên console TypeSafe.
- Jev đo thật từ máy này: p50 ≈ 0,22 s, p95 ≈ 0,24 s; ổn định khi diễn đạt lại 88–94% (nhãn "xin gặp người" thấp hơn).
- Bộ diễn đạt lại và script đo nằm ở thư mục scratchpad của phiên (có thể mất): `paraphrase_gen.py`,
  `paraphrase_check.py`, `rule_stability.py`, `jev_stability.py`, `jev_latency.py`. Nếu cần dùng lâu dài, tạo lại
  trong `scripts/eval/` (kế hoạch ghi rõ).
- Memory đã lưu: `no-dataset-fitted-rules` (không vá theo từ trong ca test).

## File thay đổi chưa commit
Mới (untracked): `src/.../perception/intent.py`, `src/.../perception/datetimes.py`, `scripts/eval/callback_slots.py`,
`tests/intent_fixture.py`, `tests/test_intent_reading.py`, `tests/test_callback_datetime.py`,
`tests/test_orchestrator_host_writes.py`, `tests/test_bind_prices.py`.
Đã sửa (tracked): `agent/checkout.py`, `agent/handoff_rules.py`, `agent/turn_kind.py`, `agent/stage.py`,
`agent/request.py`, `agent/runtime.py`, `agent/context.py`, `agent/state.py`, `agent/verifier.py`, `agent/streaming.py`,
`agent/nodes/{working,orchestrator,observe,tool,respond,agent}.py`, `api/services.py`, `evaluation/runner.py`,
`skills/selector.py`, `skills/product-advice/SKILL.md`, `prompts/chat.py`, `tests/__init__.py`, và các test cũ
đã chỉnh (`test_checkout.py`, `test_agent_fixes_20261117.py`, `test_system_fixes_20261117.py`,
`test_identity_integration.py`, `test_round_continuation.py`) cùng `fontend/*` (sửa nhãn + `message_delta`, từ trước).

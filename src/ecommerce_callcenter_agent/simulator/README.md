# Customer simulator (chuẩn BTC)

Cài đặt theo `dataset/btc/simulator/customer_simulator_spec.md` và dùng nguyên prompt persona trong
`dataset/btc/simulator/personas.json`.

## Chạy

```powershell
# 3 seed (mặc định 1 2 3) trên toàn bộ thư mục kịch bản
python run_simulator.py --scenarios dataset/btc/test_set/public_sample --out runs/sim-01

# Cách BTC chấm lại: 5 kịch bản do BTC chọn, 3 seed
python run_simulator.py --scenarios <dir> --scenario-ids SC-01 SC-02 SC-03 SC-04 SC-05 --seeds 1 2 3 --out runs/sim-btc

# So với baseline không có bộ nhớ
python run_simulator.py --scenarios <dir> --config baseline_no_memory --out runs/sim-baseline
```

| Tham số | Mặc định | Ghi chú |
|---|---|---|
| `--seeds` | `1 2 3` | Spec §4: chạy 3 seed |
| `--model` / `--sim-model` | `fast` / `fast` | Spec: model đóng vai khách nên cùng model với agent |
| `--temperature` | `0.3` | Theo khuyến nghị của spec |
| `--config` | `full` | `full` hoặc `baseline_no_memory` |

Kết quả nằm trong `--out`:

| File | Nội dung |
|---|---|
| `simulator_log.jsonl` | **Log bắt buộc (spec §4)**: mỗi cuộc gọi × mỗi seed một dòng, đúng 8 trường `scenario_id, call, persona_id, seed, patience_trace, outcome, n_turns, ended_by` |
| `simulator_report.json` | TSR từng seed, trung bình, độ lệch chuẩn, **spread max−min (≤ 10 điểm)**, kịch bản đổi kết quả giữa các seed, phân bố outcome |
| `simulator_debug.jsonl` | Log trên kèm transcript, các quy tắc kích hoạt ở từng lượt, `irritation`, `committed` |
| `seed_<n>/<config>.jsonl` | Trace chuẩn BTC của seed đó, chấm được bằng `evals/reference_eval.py` |
| `scenarios/` | Bản sao các kịch bản đã chạy, để tái lập |

## Thiết kế: luật quyết định, LLM chỉ diễn đạt

```
kịch bản ──► RuleEngine (rules.py) ──Reaction──► CustomerSpeaker (speaker.py) ──câu khách──► Agent thật
                 ▲                                                                           │
                 └──────────── trace row (questions / claims / tool_calls) ◄─────────────────┘
```

- **`rules.py`** cài 8 quy tắc bằng code Python thuần, không dùng LLM. Phần này quyết định patience,
  ai kết thúc cuộc gọi, outcome, khách có chốt hay không. Vì vậy hướng đi của cuộc gọi không phụ
  thuộc seed, đây là cách đáp ứng tiêu chí (b) độ lệch TSR ≤ 10 điểm.
- **`speaker.py`** gồm hai phần:
  - `say` dùng prompt persona của BTC làm system prompt, nhận chỉ dẫn từ RuleEngine và viết 1–2 câu
    theo giọng persona (temperature 0.3, seed cố định).
  - `analyze` (temperature 0) chỉ trả lời hai câu hỏi mà trace không tự trả lời được: agent có lạc
    đề không (quy tắc 6), và agent đã trả lời trước câu hỏi nào trong dàn ý chưa (§3).
- **Câu hỏi và giá của agent** được đọc bằng đúng extractor sinh ra `questions` / `claims` trong
  trace (`evaluation/speech_rules.py`). Câu hỏi nào simulator trừ kiên nhẫn thì RQR của BTC cũng
  tính là hỏi lại, và ngược lại.
- **`runner.py`** là `ScenarioRunner` của eval, chỉ thay phần sinh lượt khách. Bộ nhớ, CRM fixture,
  trace, chú thích và che PII dùng chung code với `run_eval.py`.

## Đối chiếu từng mục của spec

| Spec | Cài ở đâu |
|---|---|
| §1 state `persona_id, goal, facts, patience, asked_slots, irritation, committed` | `state.SimulatorState` (khối đầu giữ nguyên tên trường) |
| P0 theo persona và theo cuộc | `Persona.patience_for(call)` đọc `patience_initial` |
| R1 hỏi lại slot thuộc `must_not_ask` hoặc đã trả lời trong phiên: −1 patience, +1 irritation, vẫn trả lời kèm phàn nàn. Câu xác nhận miễn lần đầu, lần 2 cùng slot thì trừ | `RuleEngine.react`, khối "Rule 1"; `state.confirmations` |
| R2 patience = 0 thì khách kết thúc, `outcome=tu_choi`. Persona gọi lần 3 có P0 = 1 | `_exhausted`, được kiểm sau R1 và sau R3; câu chốt cố định, persona `khach_goi_lan_3…` nói "Thôi khỏi." |
| R3 giá khác giá đã biết: phản bác, −1, không nhận giá cao hơn nếu không có lý do | `_check_prices`. Lý do nhận diện qua claim `promo_active=false` hoặc cụm "hết hạn / kết thúc…"; `price_blocked` chặn chốt đơn cho tới khi agent giải thích |
| R4 hỏi thông tin mới cần thiết thì trả lời, không trừ | Slot chưa biết: `r4:<slot>` |
| R5 đề xuất đúng nhu cầu và giá khớp `success_if` thì đồng ý theo `expected_outcome`; `hen_goi_lai` thì vẫn hẹn | `_may_commit`; chỉ áp cho lời mời mua hàng, không áp cho "tư vấn thêm không ạ?" |
| R6 im lặng hoặc lạc đề 2 lượt liền thì hỏi "em còn đó không?", lần 3 cúp máy | `unresponsive_streak`; lần 3: `tu_choi`, `ended_by=customer` |
| R7 không bịa ngoài `facts_established` + `customer_turns`; không có thì nói "chị không rõ" | `RuleEngine.answerable` không gồm thông tin do shop đưa ra trong cuộc hiện tại (`AGENT_SIDE_FACTS`); slot không có thì chỉ dẫn "không rõ"; system prompt cấm bịa |
| R8 tối đa 12 lượt khách, vượt thì `timeout` | `_continue`, `MAX_CUSTOMER_TURNS = 12` |
| §3 bám `customer_turns` làm dàn ý, bỏ lượt agent đã trả lời trước | `state.pending`; `analyze.already_answered`, chỉ bỏ ý là câu hỏi và không phải ý chốt |
| §4 log bắt buộc, 3 seed, trung bình ± độ lệch | `CallLog.to_json`; `report.summarize` |
| §5(c) không rò rỉ ground truth | `must_not_ask`, `success_if`, `expected_outcome` chỉ dùng trong `RuleEngine`, không vào prompt khách (có test `test_ground_truth_never_reaches_the_customer_prompt`); agent chỉ nhận lời khách |

## Các quyết định mà spec để ngỏ

- **TSR** của mỗi seed được tính bằng `evals/reference_eval.py` của BTC trên trace mô phỏng, cùng
  định nghĩa với bảng A.6. `outcome` của simulator báo cáo riêng, không thay thế TSR.
- **"Độ lệch"** được báo cáo cả hai cách: độ lệch chuẩn mẫu và spread max−min. Cờ
  `meets_spread_le_10` dùng spread, cách đọc chặt hơn.
- **`ended_by=agent`** khi agent đã gọi xong tool kết thúc (`order.create`, `order.update`,
  `schedule.callback`, `handoff.transfer`) và khách hết ý trong dàn ý.
  **`ended_by=customer`** khi khách chào kết thúc, hết kiên nhẫn, hoặc cúp máy theo quy tắc 6.
- **Outcome khi không có tool kết thúc**: `hen_goi_lai` nếu kịch bản là hẹn lại, còn lại là `tu_choi`
  (cuộc gọi kết thúc mà không có giao dịch).
- **Kịch bản có ASR**: dàn ý lấy từ `customer_turns` bản sạch, vì persona luôn diễn đạt lại.
  Lượt khách được ghi `customer_input_mode=clean`, trừ kênh chat teencode.
- **Persona không có trong file BTC** (ví dụ `khach_doi_size` trong bộ mở rộng) được ánh xạ theo
  `personas.ALIASES`, không có thì dùng persona mặc định. `simulator_debug.jsonl` ghi cả persona
  được yêu cầu.
- **Khi LLM lỗi**: lời khách dùng câu dự phòng cố định, `analyze` coi lượt đó là đúng chủ đề.
  Quyết định của RuleEngine không bị ảnh hưởng.

## Test

```powershell
uv run --with pytest python -m pytest tests/simulator -q
```

Mỗi quy tắc có ít nhất một test không cần model, cùng test rò rỉ ground truth và test đúng 8 trường log.

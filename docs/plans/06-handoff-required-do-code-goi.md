# 06 — Handoff `required`: code gọi `handoff.transfer`, LLM viết câu báo khách

Thiết kế: mục 11.5. Cần plan 05 đã merge. Branch: `refactor/06-handoff-by-code`.

## Vấn đề

Khi verdict là `required` (PB-06 y tế/an toàn trẻ em, PB-07 khách đòi gặp người, khách chấp nhận lời mời chuyển, hỏi lại việc
chưa giải quyết), hiện **model phải tự gọi** `handoff_transfer`. Nếu không gọi, orchestrator thêm `REQUIRED_RETRY` và cho model viết lại
một lần; vẫn có thể không gọi. Hệ quả: tốn thêm một lần gọi LLM, và TSR ca `chuyen_may` không chắc chắn.

## Mục tiêu

- Verdict `required` và chưa chuyển trong phiên → **code phát lời gọi** `handoff_transfer` với brief do code dựng.
- Model chỉ viết câu báo khách, dựa trên kết quả tool (ok hay lỗi).
- Bỏ đường `REQUIRED_RETRY` cho ca này; bỏ ngoại lệ "tắt stream khi required" ở `agent/streaming.py: stream_allowed`.

## Bối cảnh code hiện tại

| Chỗ | Nội dung |
|---|---|
| `agent/handoff_rules.py:182` `handoff_verdict(state)` | `{"verdict": "required", "reasons": ["customer_asked" \| "customer_accepted_offer" \| "safety_PB06" \| "repeat_unresolved"]}` |
| `agent/handoff_rules.py:267` `handoff_sent(state)` | Đã chuyển trong phiên chưa |
| `agent/nodes/orchestrator.py` | `verdict == "required"` → thêm `REQUIRED_RETRY` vào feedback viết lại |
| `agent/nodes/tool.py:243` `_complete_brief(state, brief)` | Host điền `product_advised`, `price_quoted_vnd`, `facts_confirmed`, `history_refs`, `generated_at` |
| `agent/nodes/tool.py:~468-520` | Host chèn `customer_phone`/`customer_name` đã xác minh vào brief |
| `agent/nodes/tool.py:~680` | Brief thiếu trường bắt buộc → từ chối `handoff_brief_incomplete` |
| `dataset/btc/schemas/handoff_brief.schema.json` | Bắt buộc: `customer_phone, customer_name, escalation_reason, conversation_summary, product_advised, price_quoted_vnd, open_questions, next_action, generated_at`. `escalation_reason` ∈ `cau_hoi_y_te, ngoai_pham_vi_tai_lieu, khach_yeu_cau_gap_nguoi, khieu_nai_nghiem_trong, loi_he_thong, khach_mat_kien_nhan, khac` |
| `agent/streaming.py: stream_allowed` (plan 03) | Đang trả `False` khi verdict `required` |
| `memory/episode_summary.py: summarize_session` (plan 02-w2) | Tóm tắt template của phiên |
| `agent/prefetch.py` (plan 05) | Mẫu phát tool call do host tạo với `origin` |

## File được sửa / tạo

| File | Việc |
|---|---|
| `agent/handoff_brief.py` (mới) | `build_required_brief(state, verdict) -> dict` thuần |
| `agent/nodes/orchestrator.py` | Phát lời gọi `handoff_transfer` do host tạo; bỏ `REQUIRED_RETRY` |
| `agent/nodes/observe.py` | Không tính vòng tool cho `origin == "harness_handoff"` (giống prefetch) |
| `agent/streaming.py` | Bỏ điều kiện required trong `stream_allowed` |
| `prompts/chat.py` | Một câu: tool `handoff_transfer` có thể đã do hệ thống gọi; khi đó báo khách theo kết quả |
| `tests/test_handoff_by_code.py` (mới) | Test |

## Các bước

### Bước 1 — `agent/handoff_brief.py`

```python
REASON_MAP = {
    "safety_PB06": "cau_hoi_y_te",
    "customer_asked": "khach_yeu_cau_gap_nguoi",
    "customer_accepted_offer": "khach_yeu_cau_gap_nguoi",
    "repeat_unresolved": "ngoai_pham_vi_tai_lieu",
}

def build_required_brief(state: dict, verdict: dict) -> dict:
    """Brief cho ca chuyển máy bắt buộc. customer_phone/customer_name để host tool node chèn."""
```

- `escalation_reason`: `REASON_MAP[verdict["reasons"][0]]`, không có thì `"khac"`.
- `escalation_reason_detail`: các mã `reasons` nối bằng dấu phẩy.
- `conversation_summary`: `summarize_session(state).text`; lỗi thì lời khách cuối cùng (`current_customer_message(state)`), cắt 300 ký tự.
- `open_questions`: `[current_customer_message(state)]` nếu là câu hỏi (`"?"` hoặc `classify_turn(state)["kind"] == "question"`), ngược lại `[]`.
- `next_action`: theo lý do:
  - `cau_hoi_y_te`: `"Tư vấn viên chuyên môn trả lời câu hỏi an toàn/y tế của khách rồi tiếp tục tư vấn sản phẩm."`
  - `khach_yeu_cau_gap_nguoi`: `"Nhân viên liên hệ lại khách và tiếp tục từ bước đang dở."`
  - còn lại: `"Nhân viên xem câu hỏi còn mở và liên hệ lại khách."`
- **Không** đặt `product_advised`, `price_quoted_vnd`, `generated_at`: `_complete_brief` trong tool node tự điền.
- `channel`: `state["channel"]`.

### Bước 2 — Orchestrator

Trong `orchestrator_node`, sau nhánh prefetch (plan 05) và **trước** khi dựng request:

```python
verdict = classify_turn(state, continuation=context.final_continuation)["handoff"]
already = any(m for m in state["messages"] if isinstance(m, AIMessage)
              and m.additional_kwargs.get("origin") == "harness_handoff"
              and m.additional_kwargs.get("turn_id") == state["turn_id"])
if verdict["verdict"] == "required" and not handoff_sent(state) and not already and context.crm_client is not None:
    call = {"id": f"call_{uuid4().hex}", "name": "handoff_transfer",
            "args": {"brief": build_required_brief(state, verdict)}}
    # trả AIMessage(tool_calls=[call], additional_kwargs={"origin": "harness_handoff", "turn_id": ..., "visibility": ...})
    # orchestration next_action "tools", giữ budget_started_at — giống hệt nhánh prefetch
```

- Khối feedback (dòng ~265-270): **xóa** nhánh `REQUIRED_RETRY`. Giữ nhánh `FOLLOWUP_RETRY` (ca `allowed`).
- Nếu `REQUIRED_RETRY` không còn được import ở đâu thì xóa import; **giữ** hằng trong `handoff_rules.py` (test cũ có thể dùng).
- Cập nhật docstring của `orchestrator_node`: thêm ngoại lệ "host gọi tool đọc khi prefetch (plan 05) và gọi `handoff_transfer`
  khi verdict là required (thiết kế 11.5)".

Tool node xử lý lời gọi này như lời gọi của model: chèn SĐT/tên đã xác minh, `_complete_brief`, kiểm brief đủ trường, chặn trùng,
ghi `handoff_notice`. Kiểm `PRIVATE_TOOLS` (`tool.py:117`) có chứa `handoff_transfer`: khách chưa định danh thì sao? Thiết kế 6.1
ghi "handoff không bao giờ bị chặn vì định danh". Đọc logic chặn private tool và xác nhận handoff đi được khi `unresolved`. Nếu bị chặn
thì dừng và hỏi trong PR.

### Bước 3 — Câu báo khách

Sau observe, orchestrator chạy lại: `handoff_sent(state)` giờ là True (nếu ok), nên không phát lại. Model thấy cặp tool call/kết quả
như chính nó đã gọi và viết câu báo khách. Guard `strip_unsent_transfer_claim` (`agent/persona.py`) đã chặn câu "đã chuyển" khi tool
không ok.

Model trả rỗng hoặc lỗi → đường cũ "Dạ em cần kiểm tra thêm…" vẫn chạy. Thêm template riêng **chỉ khi** tool ok: trong
`orchestrator.py`, nếu message model rỗng sau lần gọi lại và tool `handoff_transfer` lượt này ok thì dùng
`"Dạ em đã chuyển yêu cầu của mình cho nhân viên phụ trách, nhân viên sẽ liên hệ lại mình sớm ạ."`

`prompts/chat.py`: thêm một dòng ở phần nói về chuyển máy:
"Nếu lịch sử đã có kết quả handoff_transfer ở lượt này, chỉ báo khách theo đúng kết quả đó (đã chuyển hoặc chưa chuyển được); không trả lời phần câu hỏi y tế/an toàn."

### Bước 4 — Stream

`agent/streaming.py: stream_allowed`: xóa điều kiện `verdict == "required"`. Lượt required giờ đi: host gọi tool → model viết câu
báo (được stream).

### Bước 5 — Test (`tests/test_handoff_by_code.py`)

Runtime + LLM giả + commerce client giả (theo `tests/test_handoff_flow.py`):
1. Khách: "bé nhà chị 6 tháng dùng máy này có an toàn không, có ảnh hưởng thuốc không" (khớp `safety_question`).
   → trace `tool_calls` có `handoff.transfer` **trước** lần gọi LLM đầu tiên; brief có `escalation_reason == "cau_hoi_y_te"`;
   LLM giả được gọi đúng **1 lần**.
2. Khách "cho chị gặp nhân viên" → `khach_yeu_cau_gap_nguoi`.
3. Commerce giả trả lỗi cho `handoff.transfer` → câu trả lời **không** chứa "đã chuyển".
4. Đã chuyển ở lượt trước → lượt này không chuyển lại.
5. Verdict `allowed` (khiếu nại) → code **không** tự gọi; model quyết như cũ.
6. Brief đi ra (args của tool call sau khi host xử lý) thỏa `handoff_brief.schema.json` (validate bằng `jsonschema`).

```
uv run python -m unittest tests.test_handoff_by_code tests.test_handoff_flow tests.test_handoff_rules tests.test_handoff_brief_history
uv run python -m unittest discover -s tests
```

### Bước 6 — Cổng chặn eval

Ngoài cổng chặn chung, chạy riêng các kịch bản có `expected_outcome: "chuyen_may"`
(`grep -l chuyen_may dataset/btc/test_set/public_sample/*.json dataset/generated/test_set/*/*.json`).
Bảng PR: TSR của nhóm này trước/sau, **tỷ lệ chuyển máy thừa** (lượt chuyển ở kịch bản không có `chuyen_may`), số lần gọi LLM TB
cho lượt chuyển máy.

## Tiêu chí hoàn thành

- [x] Test xanh (`tests/test_handoff_by_code.py`: 14 test; đã cập nhật kỳ vọng của `test_handoff_flow` và 2 test của `test_commerce_host_boundary` sang đường mới; `unittest discover` (`PYTHONUTF8=1 SUDO_MEM0_RUNTIME=0`): 2317 test, chỉ còn 4 lỗi có sẵn từ baseline (`test_no_test_leak`, `A2SharedPhoneTests...refusal_is_recorded`, `CLITests...timeout_is_distinguished`, `test_evidence_sanitation`), không lỗi mới). Có một thay đổi so với plan: lời gọi do host phát (`harness_handoff`) được miễn ngân sách mềm của plan 04, vì chuyển máy bắt buộc là việc an toàn.
- [ ] TSR ca `chuyen_may` không tụt (kỳ vọng tăng); tỷ lệ chuyển máy thừa không tăng. *(chưa đo: cần chạy eval thật với OpenAI, tài khoản đang hết credit)*
- [x] Lượt chuyển máy bắt buộc chỉ còn 1 lần gọi LLM (test: câu hỏi an toàn cho trẻ → 1 lần gọi model, tool `handoff.transfer` chạy trước nó).

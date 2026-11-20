# 02 — Prompt caching: giữ prefix prompt ổn định

Thiết kế: mục 18.4. Cần `01-do-baseline-vong-0` (đã có đo `cached_input_tokens`).
Song song được với các plan 02 khác. Branch: `refactor/02-prompt-caching`.

## Mục tiêu

Tăng tỷ lệ token được cache ở lượt ≥ 2 của một phiên (mục tiêu ≥ 50%), giảm TTFT, **không đổi nội dung** prompt model thấy.

## Bối cảnh code hiện tại

| Chỗ | Nội dung |
|---|---|
| `agent/request.py:218-231` | Thứ tự: `CHAT_SYSTEM_PROMPT` → lịch sử (`plan.messages`) → turn note → data block → skill. **Đã đúng**: phần tĩnh đầu, phần động cuối |
| `agent/nodes/orchestrator.py:215-220` | Exemplar block chèn vào **vị trí 1** (`messages.insert(1, ...)`), tức ngay sau system prompt, **trước** lịch sử. Exemplar đổi theo lượt → phá cache toàn bộ lịch sử phía sau |
| `agent/nodes/orchestrator.py:221-233` | Danh sách tool: `control_tools()` + `crm_client.list_tools()` + `rag_client.list_tools()`, gọi **mỗi vòng**. Thứ tự tool theo thứ tự server trả |
| `agent/nodes/tool.py:558-560` | `list_tools()` gọi lại mỗi lần vào node tool |
| `agent/budget.py:112-130` `_fit_to_budget` | Vượt ngân sách thì bỏ **từng block cũ nhất** mỗi lượt → đầu lịch sử đổi mỗi lượt → mất cache phần lịch sử |
| `llm/client.py: acompletion` | Truyền thẳng kwargs cho LiteLLM Router |

OpenAI cache theo **prefix chính xác** từ 1024 token; đổi một ký tự ở đầu là mất cache của mọi thứ phía sau.

## File được sửa

| File | Việc |
|---|---|
| `agent/nodes/orchestrator.py` | Chỉ 2 chỗ: vị trí exemplar block; sắp xếp + cache danh sách tool |
| `agent/nodes/tool.py` | Chỉ chỗ gọi `list_tools()` ở đầu `tool_node` |
| `tools/mcp_client.py` | Cache kết quả `list_tools()` trong client (nếu chưa có) |
| `agent/budget.py` | Bỏ block theo cụm |
| `tests/test_prompt_cache_prefix.py` (mới) | Test |

## Các bước

### Bước 1 — Kiểm `CHAT_SYSTEM_PROMPT` không có dữ liệu động

`grep -n "format\|{" src/ecommerce_callcenter_agent/prompts/chat.py`. `CHAT_SYSTEM_PROMPT` phải là hằng chuỗi cố định
(không `.format`, không ngày, không tên). Nếu đúng như vậy thì không sửa; ghi kết luận vào PR.

### Bước 2 — Dời exemplar block ra sau lịch sử

Ở `orchestrator.py`, thay `messages.insert(1, {"role": "system", "content": exemplar_block})` bằng chèn **ngay trước data block**
(message cuối cùng có nội dung bắt đầu bằng `DATA_BLOCK_HEADER`). Viết hàm nhỏ trong `orchestrator.py`:

```python
def _insert_before_data_block(messages: list[dict], block: dict) -> None:
    """Exemplar đổi theo lượt nên phải nằm sau lịch sử, không phá cache prefix."""
    from ecommerce_callcenter_agent.agent.request import DATA_BLOCK_HEADER  # kiểm tên hằng thật trong request.py
    for index in range(len(messages) - 1, -1, -1):
        content = messages[index].get("content")
        if messages[index].get("role") == "system" and isinstance(content, str) \
                and content.startswith(DATA_BLOCK_HEADER):
            messages.insert(index, block)
            return
    messages.append(block)
```

**Rủi ro hành vi:** model thấy exemplar ở vị trí khác. Đây là lý do plan có cổng chặn eval (bước 6).

### Bước 3 — Danh sách tool ổn định và cache theo client

1. `tools/mcp_client.py`: nếu `CommerceMCPClient.list_tools()` đang gọi server mỗi lần, cache kết quả theo `visibility` trong
   thuộc tính instance (`self._tool_cache: dict[str, list] = {}`); xóa cache khi `aclose()`. Đọc hàm trước: nếu đã có cache thì bỏ qua bước này.
2. `orchestrator.py`: sau khi gom `tools`, sắp xếp **phần tool MCP** theo tên: giữ `control_tools()` ở đầu theo thứ tự cố định, rồi
   `sorted(mcp_tools, key=lambda t: t["function"]["name"])`.
3. `tool.py: tool_node`: không cần đổi nếu bước 1 đã cache trong client.

### Bước 4 — Bỏ lịch sử theo cụm

Trong `agent/budget.py`, `_fit_to_budget`:

- Thêm hằng `DROP_CHUNK_BLOCKS = 4`.
- Khi `measure(kept) > budget`: thay vì bỏ 1 block mỗi vòng lặp, bỏ `min(DROP_CHUNK_BLOCKS, keep_from)` block mỗi lần,
  lặp tới khi vừa ngân sách hoặc `keep_from == 0`.
- Giữ nguyên: không bao giờ bỏ block được bảo vệ (`keep_from`), luôn bỏ **nguyên block**, trả `trimmed` đúng id đã bỏ.

Lý do: bỏ 4 block một lần thì prefix lịch sử đứng yên khoảng 4 lượt thay vì đổi mỗi lượt.
Kiểm `tests/test_context_budget.py`: nếu có test assert đúng số block bị bỏ thì cập nhật kỳ vọng và ghi lý do trong PR.

### Bước 5 — (Tùy chọn) `prompt_cache_key`

Chỉ làm nếu LiteLLM bản đang dùng chấp nhận tham số này cho deployment OpenAI (thử bằng một lời gọi thật; lỗi thì bỏ qua):
trong `orchestrator.py`, thêm `prompt_cache_key=state["session_id"]` vào `kwargs` của `acompletion`. Không làm được thì ghi lý do vào PR.

### Bước 6 — Test và đo

`tests/test_prompt_cache_prefix.py`:
1. Dựng `state` 2 lượt liên tiếp của cùng phiên (copy fixture từ `tests/test_orchestration.py` hoặc `tests/test_harness.py`),
   gọi `build_request` cho lượt 1 và lượt 2 (lượt 2 = lượt 1 + 1 cặp human/ai mới).
   Assert: `messages_turn2[: len(prefix)] == prefix`, với `prefix` = mọi message của lượt 1 **trừ** turn note, data block, skill và exemplar.
2. Test `_insert_before_data_block`: exemplar nằm ngay trước data block.
3. Test `_fit_to_budget`: với ngân sách nhỏ, số block bị bỏ là bội của 4 (trừ khi chạm `keep_from`).

Cổng chặn eval (README mục 7) trên bộ BTC. Thêm vào bảng PR: `cached_ratio` trước/sau (lấy từ `UsageMeter.snapshot()`),
TTFT p50/p95 trước/sau.

## Tiêu chí hoàn thành

- [x] Test mới xanh (`tests/test_prompt_cache_prefix.py`); `unittest discover`: đạt trừ 4 lỗi có sẵn từ baseline (`test_no_test_leak`, `A2SharedPhoneTests...refusal_is_recorded`, `CLITests...timeout_is_distinguished`, `test_evidence_sanitation`; chạy với `PYTHONUTF8=1 SUDO_MEM0_RUNTIME=0`): 2122 test, 3 failure, 1 error, không lỗi mới.
- [ ] `cached_ratio` tăng so với vòng 0. *(đo trên 6 lần BTC: 80.98% so với 80.6% vòng 0 và 81.87% của đối chứng; đã ≈ 80% từ trước nên gần như không còn chỗ tăng, và đường chạy BTC không đi qua phần đã sửa. Cân nhắc đổi tiêu chí thành "không tụt".)*
- [ ] RQR/CCR/TSR/HR không tụt so với vòng 0. *(xem mục BTC của plan 02-crm-overlay: RQR 0–16.7, CCR 33.3–52.4, TSR 14.3, HR trong khoảng cũ; CCR hơi thấp hơn vòng 0, chưa kết luận do mẫu nhỏ và hết credit trước khi chạy lại sau bản sửa.)*

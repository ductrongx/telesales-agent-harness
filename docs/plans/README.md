# Bộ spec plan refactor v6

Nguồn thiết kế: [THIET-KE-KIEN-TRUC-HARNESS-MEMORY.md](../../THIET-KE-KIEN-TRUC-HARNESS-MEMORY.md) (v6, mục 17–18).
Mỗi file là **một việc tự đứng được**, viết đủ chi tiết để một model nhỏ làm theo.

## Quy ước đặt tên

`{số}-{tên}.md`

- **Cùng số = làm song song được.** Các plan cùng số không sửa chung file nào.
- **Số tăng dần = làm theo thứ tự.** Plan số N chỉ bắt đầu khi **mọi** plan số N−1 đã merge.
- Plan có nhãn **(LÀM SAU)** thì không thuộc đợt đầu.

## Thứ tự và phụ thuộc

```
01-audio-offline-tach-luong-rieng ──┐
01-do-baseline-vong-0 ──────────────┤
                                    ▼
02-prompt-caching ──────────────────┐
02-crm-overlay-khach-moi ───────────┤
02-stage-reducer-module ────────────┤
02-skill-documents ─────────────────┤
02-w2-tom-tat-template ─────────────┤
                                    ▼
03-stream-guard-theo-cau
                                    ▼
04-ngan-sach-thoi-gian-vong-tool ───┐
04-perceive-luat-extractor-song-song┤
                                    ▼
05-noi-stage-prefetch-skill
                                    ▼
06-handoff-required-do-code-goi

07-audio-nap-bo-nho (LÀM SAU, cần 01 + 04-perceive)
```

| Plan | File chính bị sửa | Mục thiết kế |
|---|---|---|
| 01-audio-offline-tach-luong-rieng | `audio/*`, `perception/pipeline.py`, `perception/extract.py`, `api/audio.py`, `scripts/run_asr_eval.py` | 18.6 |
| 01-do-baseline-vong-0 | `llm/usage.py`, `docs/evidence/` | 17 bước 0 |
| 02-prompt-caching | `agent/budget.py`, `agent/nodes/orchestrator.py` (chỉ phần tool list), `agent/nodes/tool.py` (chỉ `list_tools`), `tools/mcp_client.py` (cache `list_tools`) | 18.4 |
| 02-crm-overlay-khach-moi | `mcp_servers/crm_overlay.py` (mới), `mcp_servers/commerce_server.py`, `agent/nodes/identity.py`, `agent/contracts.py`, `agent/context.py`, `agent/runtime.py` (1 dòng), `agent/brief.py`, `prompts/chat.py` | 5.4 |
| 02-stage-reducer-module | `agent/stage.py` (mới) | 18.5 |
| 02-skill-documents | `skills/<tên>/SKILL.md` (mới), `skills/registry.py` | 18.5.7 |
| 02-w2-tom-tat-template | `memory/episode_summary.py` (mới), `agent/memory.py` (chỉ `close_session`) | 8 |
| 03-stream-guard-theo-cau | `agent/streaming.py` (mới), `agent/nodes/orchestrator.py`, `agent/nodes/respond.py`, `agent/runtime.py`, `chat/service.py`, `evaluation/runner.py` | 18.2 |
| 04-ngan-sach-thoi-gian-vong-tool | `guardrails/action.py`, `agent/state.py`, `agent/nodes/orchestrator.py`, `agent/nodes/tool.py` | 18.3 |
| 04-perceive-luat-extractor-song-song | `perception/extract.py`, `perception/pipeline.py`, `agent/runtime.py`, `agent/memory.py`, `scripts/dev/compare_perceive_modes.py` (mới) | 18.1, 6.4 |
| 05-noi-stage-prefetch-skill | `agent/state.py`, `agent/nodes/stage.py` (mới), `agent/harness.py`, `agent/nodes/respond.py`, `agent/prefetch.py` (mới), `agent/nodes/orchestrator.py`, `agent/nodes/observe.py`, `agent/request.py`, `agent/runtime.py` (1 dòng), `skills/selector.py`, `skills/runtime.py`, `skills/render.py` | 18.5, 6.4 |
| 06-handoff-required-do-code-goi | `agent/handoff_brief.py` (mới), `agent/nodes/orchestrator.py`, `agent/nodes/observe.py`, `agent/streaming.py`, `prompts/chat.py` | 11.5 |
| 07-audio-nap-bo-nho (LÀM SAU) | `audio/*`, `api/audio.py`, `memory/recording_ingest.py` (mới), `api/services.py` | 18.6.1–18.6.2 |

> Lưu ý: 04-ngan-sach và 04-perceive cùng số vì không sửa chung file. 04-ngan-sach sửa `action.py`/`state.py`/`orchestrator.py`/`tool.py`;
> 04-perceive sửa `perception/*`/`runtime.py`/`agent/memory.py`.

## Quy tắc chung cho mọi plan (model làm phải tuân theo)

1. **Đọc hết mục "Bối cảnh code" trước khi sửa.** Số dòng chỉ là gợi ý (tại commit `5289f1b`), luôn tìm lại bằng tên hàm.
2. **Không sửa file ngoài danh sách "File được sửa"** của plan. Cần sửa thêm thì dừng lại và ghi vào phần "Câu hỏi mở" của PR.
3. **Không sửa `dataset/btc/**`.** Đó là dữ liệu và logic tham chiếu của BTC.
4. **Không đổi schema trace BTC** (`evaluation/trace.py: TraceRow`). Số liệu nội bộ ghi vào `capture_trace` hoặc file audit.
5. Mỗi plan tạo **branch riêng**: `refactor/{số}-{tên}`. Commit nhỏ theo từng bước.
6. Chạy test bằng `uv run python -m unittest ...` (repo dùng `unittest`, không có pytest).
7. **Cổng chặn** (mục 17 thiết kế). Plan có ghi "Cổng chặn eval" thì phải chạy:

   ```
   uv run python run_eval.py --scenarios dataset/btc/test_set/public_sample --config full --out runs/{plan}/full.jsonl
   uv run python run_eval.py --scenarios dataset/btc/test_set/public_sample --config baseline_no_memory --out runs/{plan}/baseline.jsonl
   uv run python evals/reference_eval.py --scenarios dataset/btc/test_set/public_sample --trace runs/{plan}/full.jsonl --baseline runs/{plan}/baseline.jsonl
   uv run python scripts/eval/trace_latency.py runs/{plan}/full.jsonl --skip 3
   ```

   rồi so với số trong `docs/evidence/baseline-v0/` (tạo ở plan 01-do-baseline). RQR, CCR, TSR, HR **không được tụt**.
   Ghi bảng so sánh vào mô tả PR.
8. Không thêm dòng `Co-Authored-By` vào commit.

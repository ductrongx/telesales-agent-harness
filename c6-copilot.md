# C.6 Copilot: gợi ý câu trả lời cho nhân viên

> Đề C.6 M2: "gợi ý câu trả lời cho nhân viên (chế độ copilot) · cảnh báo khi agent sắp cam kết sai". Trạng thái 2026-11-25: **đã làm bản đầu** (chat), thử trên trình duyệt với `gpt-4.1-mini`.

## Làm gì

Một cuộc gọi có hai chế độ, đổi bằng công tắc ở đầu khung chat:

| Chế độ | Ai trả lời khách | Tool ghi (tạo đơn, đặt lịch…) |
|---|---|---|
| Tự động (mặc định, như hiện nay) | Agent | Agent tự gọi |
| Copilot | **Nhân viên**; agent chỉ soạn gợi ý | Agent **đề xuất**, nhân viên duyệt mới chạy |

Luồng một lượt ở chế độ copilot:

1. Khách nói. Agent chạy đúng các bước như tự động (nhận diện, RAG, route, tool tra cứu, guard) nhưng **không gửi**.
2. Nhân viên thấy gợi ý kèm căn cứ (tool đã tra, đoạn tài liệu) và có thể: **Gửi nguyên văn**, **Sửa rồi gửi**, **Soạn lại** (ngắn hơn / mềm hơn / ghi yêu cầu), hoặc **Tự viết**.
3. Nếu agent muốn tạo đơn, đổi đơn, đặt lịch gọi lại, chuyển máy hay xóa dữ liệu thì dừng lại thành **thẻ đề xuất thao tác** (tên thao tác + tham số). Nhân viên **Duyệt** thì tool mới chạy rồi agent soạn câu tiếp theo; **Không duyệt** (kèm lý do) thì agent soạn câu khác.
4. Câu nhân viên viết hoặc sửa được kiểm trước khi gửi. Có lỗi thì hiện cảnh báo, muốn gửi phải bấm "Vẫn gửi".

## Quyết định thiết kế

- **Tool ghi không chạy khi soạn.** Nếu chạy thì đơn hàng và lịch đã có trên hệ thống trước khi nhân viên đồng ý. Danh sách: `order__create`, `order__update`, `schedule__callback`, `handoff__transfer`, `privacy__delete_data`. Tool đọc chạy bình thường.
- **Dừng bằng `interrupt()` của LangGraph**, ở một node `confirm` đặt ngay trước `tools`. Chỉ tồn tại trong một graph riêng của copilot (cùng checkpointer), nên graph tự động và `run_eval` **không đổi**. Trạng thái chờ nằm trong checkpoint, không mất khi gateway khởi động lại.
- **Soạn trên chính cuộc gọi, không nhân bản cuộc.** Kết quả tool (ví dụ báo giá) phải nằm trong lịch sử, nếu không cuối cuộc memory không ghi được giá đã báo và cuộc sau mất ngữ cảnh. Câu gợi ý là `AIMessage` đánh dấu đang chờ; khi gửi thì thay nội dung cùng id.
- **Bước observe chạy trên câu thật sự đã gửi**, không chạy trên gợi ý. Trace, memory, số đo vì thế đúng với điều khách nghe.
- **Câu nhân viên viết tay không được làm căn cứ cho số tiền** (`guard.grounded` bỏ qua), để một giá sai đã gửi không thành hợp lệ ở lượt sau.
- **Đang chờ gửi thì chưa nhận lượt khách mới** (409). Kết thúc cuộc thì bỏ câu đang chờ.
- **Chỉ áp dụng cho chat ở bản đầu.** Voice vẫn tự động.

## Hiện thực trong repo này (2026-12-02)

Repo dùng `agent/harness.py`, `api/`, `chat/`, `frontend/` thay cho `core/`, `gateway/`, `ui/` ở bảng dưới:

| File | Việc |
|---|---|
| `src/.../agent/copilot.py` (mới) | `WRITE_TOOLS`, node `confirm` (`interrupt()`), thẻ đề xuất, `validate_edits`, `check_reply` (giá/%/ngày không căn cứ, freeship, bảo hành, lộ nội bộ, nói đã làm khi chưa làm, giá/tồn kho chưa xác minh, COD > 10 triệu, hỏi lại điều đã biết) |
| `src/.../agent/harness.py` | `build_graph(checkpointer, copilot=True)` chèn `confirm` giữa `dispatch` và `tool`; mặc định không đổi |
| `src/.../agent/runtime.py` | `copilot_graph` (cùng checkpointer), `copilot_suggest / resume / send / discard / pending_actions`; memory chỉ ghi khi gửi, trên câu đã gửi |
| `src/.../chat/copilot.py` (mới) | `CopilotMixin` của `ChatService`: chế độ, soạn, duyệt, `revise`, `rewrite`, `check`, `send` (422 khi chưa xác nhận), feedback, thống kê theo nhân viên |
| `src/.../chat/store.py` | Bảng phụ `copilot_modes`, `copilot_feedback` (tạo khi dùng lần đầu; phiên bản schema chat giữ nguyên 7) |
| `src/.../api/copilot.py` (mới) | Các route dưới đây (ẩn khỏi OpenAPI vì danh sách operation M1 bị ghim) + `GET /staff/copilot/stats` |
| `frontend/assets/copilot.js` (mới) | Khung Copilot trong cột ngữ cảnh hội thoại Workspace: công tắc, thẻ gợi ý, thẻ duyệt thao tác, cảnh báo, Vẫn gửi, Sửa giúp, đổi giọng, Hoàn tác |
| `tests/test_copilot.py`, `tests/test_api_copilot.py`, `frontend/tests/copilot.test.cjs` | Test bằng model giả |

Khác bản gốc: route nằm dưới `/conversations/{id}/...` (thêm `POST .../copilot/discard`); `PUT .../mode` nhận cả `POST`. Tin khách gửi từ trang chat khi đang copilot được lưu, agent soạn gợi ý, tin ở trạng thái `processing` (202) cho tới khi nhân viên gửi; đang chờ thì tin mới bị 409. `/voice` (mở cuộc, lượt thoại) trả 409 khi đang copilot.

## Code (thiết kế gốc)

| File | Việc |
|---|---|
| `core/agent/copilot.py` (mới) | Node `confirm`, danh sách tool ghi, dạng hiển thị của đề xuất thao tác, nhãn cảnh báo tiếng Việt |
| `core/agent/graph.py` | `build_graph(copilot=True)` chèn `confirm` trước `tools` |
| `core/agent/guard.py` | `grounded` bỏ câu của nhân viên |
| `core/assist/` | Dữ kiện chính sách BTC + luật cam kết (chuyển từ `feat/bonus-assist`) |
| `app.py` | `CallAgent.suggest` (soạn), `rewrite` (soạn lại), `decide` (duyệt / không duyệt), `check_reply`, `send_reply`, `pending` |
| `gateway/copilot_routes.py` (mới) | Bọc các hàm trên, không có logic AI |
| `gateway/ui_store.py` | Lưu chế độ của cuộc (`ui_calls.mode`) |
| `ui/components/copilot/` (mới) | Thẻ gợi ý, thẻ đề xuất thao tác, cảnh báo; công tắc ở header khung chat |

| Method | Path | Body → trả về |
|---|---|---|
| PUT | `/calls/{id}/mode` | `{mode: auto \| copilot}` |
| GET | `/calls/{id}/copilot` | → `{mode, pending}` |
| POST | `/calls/{id}/copilot/suggest` | `{text}` → gợi ý hoặc đề xuất thao tác |
| POST | `/calls/{id}/copilot/rewrite` | `{hint}` → gợi ý mới |
| POST | `/calls/{id}/copilot/decide` | `{approve, reason?, edits?}` → gợi ý tiếp theo; `edits` = {id thao tác: {tham số: giá trị}}, sai → 409 `bad_edit` |
| POST | `/calls/{id}/copilot/revise` | `{text, hint?}` → `{text, findings}`; không `hint` = sửa theo cảnh báo, có `hint` = đổi giọng; không lưu gì |
| POST | `/calls/{id}/copilot/check` | `{text}` → `{findings}` |
| POST | `/calls/{id}/copilot/send` | `{text, acknowledged?}` → dòng lượt; có lỗi mà chưa xác nhận → 422 |

Khi ở chế độ copilot, `/turns` và `/voice/turn` trả 409 để hai chế độ không chạy lẫn.

## Cảnh báo trước khi gửi

`check_reply` gộp hai lớp: `guard.problems` (giá không có căn cứ, lộ nội bộ, nói đã đặt lịch khi chưa đặt, sai bảo hành, sai freeship, hỏi lại điều đã biết…) và luật chính sách cho câu nhân viên `core/assist/staff.py` (giảm giá ngoài chương trình, khuyến mãi hết hạn / sắp tới / cộng dồn / thiếu điều kiện, quà quy tiền, COD, đổi trả, hoàn tiền, giờ hẹn…) kèm mã mục và trích đoạn. Không gọi model, dưới 1 ms mỗi câu. `core/assist/commitments.py` giữ luật cũ cho lời agent (C.5 reflection dùng), không đổi.

## Sửa câu đang gõ (`revise`)

Một lần gọi model không kèm tool, khoảng 1,3 giây; chưa đạt thì thử thêm một lần. Không đụng bản nháp, lịch sử hay checkpoint, nên chỉ ô soạn thay đổi và có **Hoàn tác**.

- **Sửa giúp:** đưa cho model câu đang gõ, từng cảnh báo kèm căn cứ, kết quả tool và tài liệu của lượt. Câu sửa được kiểm lại; không giảm được cảnh báo nào thì báo "chưa sửa được câu này".
- **Đổi giọng:** không đưa dữ kiện (để không chêm thông tin). Câu mới phải giữ đúng mọi con số và không có lỗi mới, nếu không thì bỏ.
- SĐT, địa chỉ đi qua vault trước khi tới model.

Đây là câu gợi ý, nhân viên vẫn đọc lại rồi mới gửi. Luật chưa bắt được chỗ sai nào thì `revise` cũng không sửa chỗ đó (R7).

## Feedback

Mỗi lượt ghi `copilot: {suggested, edited, author, acknowledged, kind, assists, actions}`: gợi ý được dùng nguyên văn, bị sửa hay bị bỏ; đã dùng sửa giúp / đổi giọng mấy lần; thao tác được duyệt, sửa hay từ chối. `author` là người đang đăng nhập (kể cả khi `AUTH_REQUIRED=false`), chưa đăng nhập thì trống. Nút 👍 / 👎 hiện có vẫn dùng. Đây là nguồn feedback "nhân viên trên từng gợi ý" mà đề nêu ở C.5.

## Việc và tiêu chí xong

- [x] Node `confirm` + `build_graph(copilot=True)`
- [x] Hàm trong `CallAgent` và route gateway
- [x] UI: công tắc, thẻ gợi ý, duyệt thao tác, cảnh báo
- [x] Test (`tests/test_copilot.py`, `tests/test_gateway_copilot.py`) bằng model giả: gợi ý không gửi gì cho khách; `order__create` dừng chờ và **chưa có đơn** cho tới khi duyệt; không duyệt thì không có đơn; sửa rồi gửi thì lịch sử giữ câu đã sửa và kết quả tool; câu sai giá bị 422; quay về tự động vẫn chạy
- [x] Test cũ của luồng tự động không đổi; `ruff`, `pnpm lint`, `pnpm build` sạch
- [x] Thử trên trình duyệt với model thật: hỏi giá → sửa câu sai chính sách (3 cảnh báo, chặn Gửi) → soạn lại → gửi; hẹn gọi lại → duyệt → gửi
- [x] Thử luồng chốt đơn bằng model thật (25/11, [copilot-alerts.md](../../eval/reports/2026-11-25/copilot-alerts.md)): duyệt / từ chối / hẹn lịch đúng
- [x] Đo cảnh báo (25/11): bắt 53/83 câu sai, đúng luật 45; khuyến mãi đúng luật 11/25; 7/7 câu nói đúng về % giảm bị báo nhầm
- [x] Sửa luật cảnh báo (S1 + S2, 25/11, `core/assist/staff.py`): bộ mù 25 → 59/107 câu sai, báo nhầm 12 → 6/75

## Còn lại, để xem xét (chốt 2026-11-25: giữ luật hiện tại, không gắn model)

| # | Việc | Vì sao | Đụng vào | Trạng thái |
|---|---|---|---|---|
| R1 | Lớp model kiểm câu, chỉ cảnh báo nhẹ, không chặn gửi | Luật chỉ bắt 59/107 câu bộ mù (nói vòng 31/70); thử `gpt-4.1-mini` bắt 91/107, gộp với luật 98/107. Đổi lại báo nhầm 6 → 14/75, thêm khoảng 0,9 s và 0,0007 USD mỗi câu | `core/agent/copilot.py` | Để đó, xem xét sau |
| R2 | **Khách đổi địa chỉ ngay trong câu chốt: đơn lên địa chỉ cũ, lời trả lời nói địa chỉ mới** | Địa chỉ nói trong lượt chỉ thành mã `[ADDRESS_n]` ở bước observe **sau** câu trả lời; prompt chỉ dặn "truyền token" nên model dùng mã cũ hoặc tự đặt mã | `core/agent/{tools,pii,prompts}.py` | **Đã sửa 25/11** (người dùng cho phép), số và phần còn thiếu ở mục "R2: đã sửa gì". Copilot chặn thêm ở thẻ |
| R3 | Sửa **câu nhân viên đang gõ** theo cảnh báo | Nút **Sửa giúp** hiện khi có cảnh báo | `CallAgent.revise`, `/copilot/revise`, UI | **Xong 25/11** |
| R4 | Đổi ngữ điệu trên chính câu đó | 4 nút giọng sửa câu trong ô, giữ đủ con số; "Soạn câu khác" vẫn là soạn lại từ đầu | như R3 | **Xong 25/11** |
| R5 | Sửa tham số ngay trên thẻ thao tác (B3) | Số lượng, thanh toán, địa chỉ, giờ hẹn, ghi chú. Sản phẩm và giá chỉ đọc | node `confirm`, `decide(edits)`, UI | **Xong 25/11** |
| R6 | Thống kê dùng gợi ý theo nhân viên (B4) | Thẻ "Copilot theo nhân viên" ở Dashboard, tab Vận hành | `core/backoffice/ops/copilot.py`, UI | **Xong 25/11** |
| R7 | Các câu luật còn sót và báo nhầm ở bộ mù | Sót nhiều: phí đổi 1/4, hoàn tiền 2/6, bảo hành 2/6, y tế 2/5. Báo nhầm 6: "đã dừng rồi", "COD giới hạn dưới 10 triệu", "shop hỗ trợ toàn bộ phí"… Gặp thêm khi thử UI: giá sai trùng ngân sách khách trong Call Brief (4.500.000đ) không bị báo; "đổi trả 60 ngày thoải mái" không bị báo | `core/assist/staff.py` | Nếu sửa thì phải sinh bộ mù mới để báo số |
| R8 | Bộ câu do người thật gõ | Bộ hiện tại do Claude và model viết | `eval/testsets/copilot_alerts/` | Cần team |
| R9 | Observer DeepSeek hết số dư thì địa chỉ không vào vault: thẻ hiện `[ADDRESS_1]`, tạo đơn báo lỗi | Gặp khi thử 25/11; chạy observer OpenAI thì hết | `.env` / nạp DeepSeek | Người làm |

Bộ câu (chỉ để đo, sản phẩm không đọc): `alerts` và `heldout` **đã dùng để sửa luật**; `blind` sinh sau khi khóa luật, chấm một lần. Chạy: `PYTHONPATH=. python -m eval.runners.copilot_alerts --set blind`.

## R2: đã sửa gì (25/11)

| Lần | Lỗi lộ ra | Sửa |
|---|---|---|
| 1 | Dùng mã cũ, tự đặt mã, ghi chữ "địa chỉ cũ", coi "gần hồ Đống Đa" là địa chỉ | Dặn lại ở mô tả tham số và prompt; `order__create` đối chiếu với lời khách, trả lỗi kèm câu khách để model gọi lại ngay; `address_changed` nhắc một lần mỗi lượt |
| 2 | Do lần 1: tạo đơn ngay lượt 2, 6 → 13 cuộc | Mô tả tool: đọc lại đơn trước |
| 3 | Nhắc nhầm khi khách chỉ nhắc tên quận | Chỉ nhắc khi có số nhà hoặc chữ giao / đổi |
| 4 | Do lần 1: khách xác nhận tắt thì mất số nhà; mã lồng trong mã | `_full_address`; `pii.restore / speak` mở mã lồng |
| 5 | Do lần 2: hỏi cách thanh toán mãi | Mô tả tool: khách không nói thì COD, như playbook |
| 6 | Đơn dính lời dẫn "mà ship qua công ty…" | Đưa nguyên câu khách, dặn lấy phần địa chỉ; bỏ phần cắt chữ bằng luật |

Bản cuối, `gpt-4.1-mini` cho agent và observer, judge tắt, chạy trong bộ nhớ (`--no-db`), bản cũ là commit `74dad03`:

| Bộ | Bản cũ | Bản cuối |
|---|---|---|
| `dev`, 30 cuộc (dùng để sửa) | 24 đúng, 3 sai, 3 tạo sớm | 26 đúng, **0 sai**, 4 tạo sớm |
| `blind`, 30 cuộc (viết trước khi sửa, đã xem khi sửa) | 25 đúng, 4 sai, 1 tạo sớm | **30 đúng** |
| `heldout2`, 60 cuộc (GPT-4.1 sinh, đã xem sau lần 4) | 26 đúng, 25 cụt, 4 sai, 5 không ra đơn | **53 đúng, 2 cụt, 0 sai**, 5 không ra đơn |

`heldout2` ở lần chấm đầu (sau lần 4, chưa xem): 49 đúng, 4 cụt, 1 sai, 6 không ra đơn; bản cũ cùng lượt 33 đúng, 22 cụt, 3 sai, 2 không ra đơn (chạy có Postgres). Số này sạch hơn số bản cuối. Cùng bản cũ mà hai lượt lệch 33 và 26 đúng: đọc kèm độ dao động này. "Cụt" = đúng chỗ nhưng thiếu số nhà hoặc phường.

Chạy lại: `PYTHONPATH=. python -m eval.runners.address_cases --set heldout2 --no-db`. Bộ ca: `eval/testsets/address/cases.json`; kết quả thô: `eval/runs/2026-11-25-address/`.

## Còn thiếu và thiếu sót (ghi 2026-11-25, dừng sửa)

**Chưa kiểm**

| # | Thiếu | Vì sao cần |
|---|---|---|
| T1 | Chạy lại **toàn bộ test** sau khi sửa R2 (lần gần nhất 1033 đạt là trước R2; sau đó chỉ 50 test graph, 66 test graph + copilot ở bản trước lần 6) | Cần Docker; phải xong trước khi commit |
| T2 | `pnpm build` sau khi sửa trang Khách hàng (chỉ mới thử trên trình duyệt) | Trước khi commit |
| T3 | Chạy lại `public` hoặc `dev` để xem R2 có làm hỏng chỗ khác (TSR, CCR, RQR) | Agent đã khác bản đo chính thức `private_v2`; số báo cáo là của bản trước R2 |
| T4 | Đo với Postgres, bộ nhớ và RAG bật cho R2 | Bản cuối mới đo trong bộ nhớ, không RAG |
| T5 | Bật judge (`HARNESS_JUDGE`) với luồng tạo đơn mới | Mọi lượt đo đều tắt |
| T6 | "Sửa giúp" và đổi giọng **chưa có bộ chấm** | Mới xem 11 câu, một khách, một sản phẩm; không biết tỉ lệ đúng |

**Lỗi biết mà chưa sửa**

| # | Lỗi | Ghi chú |
|---|---|---|
| L1 | Tạo đơn khi khách chưa xác nhận (`early`): 4/30 ở `dev`, chủ yếu khách cũ nói "giao địa chỉ cũ, trả khi nhận" | Có từ trước R2. Khách đổi ý sau khi đơn đã tạo thì `order__update` không nhận địa chỉ mới |
| L2 | Vòng xác nhận dài, không ra đơn 5/60 | Agent hỏi lại cách thanh toán nhiều lần |
| L3 | Địa chỉ cụt còn 2/60: "Chuẩn Lương Thế Vinh" | `_full_address` không nhận vì dính chữ thừa |
| L4 | Địa chỉ chép nguyên văn nằm thô trong tham số tool và kết quả tool ở checkpoint | Observe chỉ che tin khách và lời agent. Có từ trước, nay gặp nhiều hơn |
| L5 | Gốc của R2 còn nguyên: địa chỉ chỉ vào vault sau câu trả lời | Bắt ngay trong lượt thì thêm một lần gọi model trước khi trả lời |
| L6 | Luật cảnh báo còn sót: giá sai trùng ngân sách khách trong Call Brief, "đổi trả 60 ngày", câu nói vòng (31/70) | R7; "Sửa giúp" cũng không sửa chỗ luật không bắt |
| L7 | "Sửa giúp" có lúc chêm quà tặng có thật, có lúc chỉ giảm bớt lỗi chứ chưa hết | Nhân viên đọc lại; lỗi còn thì vẫn chặn gửi |
| L8 | Người dùng sửa địa chỉ / số lượng trên thẻ không qua judge | Coi nhân viên duyệt là đủ |
| L9 | Câu cảnh báo địa chỉ trên thẻ dựa vào mẫu chữ ("giao về …"), có thể sót hoặc báo thừa | Chỉ nhắc, không chặn |

**Thiếu tính năng**

- Copilot cho voice; nhiều gợi ý song song; nhân viên nhắn thêm khi khách chưa nói; đổi sản phẩm / giá trên thẻ.
- Thống kê chưa tách theo loại cuộc, chưa đo thời gian trả lời của nhân viên. Nút 👍 / 👎 trên từng gợi ý chưa nối vào thẻ thống kê.
- Thẻ chuyển máy hiện bàn giao dạng JSON thô.
- Cuộc thử của "chị Hoa" trong DB dev đang lẫn vào số Dashboard.

**Nguy cơ overfit**

- Luật cảnh báo: bộ dùng để sửa 83/83 và 125/125, bộ mù 59/107.
- Địa chỉ: danh sách chữ (`POINTER_RX`, `LANDMARK_RX`, đơn vị trong `HOUSE_RX`) lớn dần theo ca; mọi ca dùng một sản phẩm, một khách, một model; cả ba bộ đã bị xem. 3 trong 6 lần sửa là chữa lỗi do lần trước gây ra.
- Ca và câu do Claude và GPT viết, chưa có câu người thật.

**Việc nên làm tiếp, theo thứ tự:** T1, T2 → T3 (nếu tụt thì hoàn lại R2: 3 file `tools.py`, `pii.py`, `prompts.py`) → bộ 60 câu do người thật gõ cho T6 và R8 → L1.

## Chưa làm ở bản đầu

Copilot cho voice; nhiều gợi ý song song; nhân viên nhắn thêm khi khách chưa nói; đổi sản phẩm / giá ngay trên thẻ (không duyệt kèm lý do để agent tra lại).

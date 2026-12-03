# Kế hoạch triển khai Copilot cho nhân viên

## Mục tiêu

Khách nhắn một lần từ kênh đang sử dụng. Tin xuất hiện trong inbox của nhân viên phụ trách. Agent dùng chính tin đó và ngữ cảnh hội thoại để soạn gợi ý riêng kèm căn cứ. Nhân viên có quyền đọc, sửa, đổi phong cách, dùng nguyên văn hoặc tự viết. Khách chỉ nhận câu trả lời khi nhân viên bấm **Gửi** trong ô chat chính.

Thiết kế kế thừa luồng soạn và duyệt thao tác của [C.6 gốc](c6-copilot.md). Phần cần triển khai là cho agent hỗ trợ khi nhân viên đang giữ phiên, đưa gợi ý đến đúng vị trí trên UI và nối việc gửi tin với lịch sử thật của nhân viên.

## 1. Trạng thái và quyền xử lý

- Biểu diễn trạng thái nghiệp vụ `copilot_staff` bằng `owner_type = staff`, nhân viên phụ trách trong `assigned_staff_id` và `mode = copilot`. Repo đang dùng ba giá trị owner là `agent`, `queue`, `staff`.
- Khi nhân viên **Tiếp nhận** bàn giao, ghi owner staff và mode copilot cùng lúc. **Tắt Copilot** chuyển về staff thủ công. Chỉ nhân viên đang phụ trách được bật lại.
- Tách quyền **soạn gợi ý** khỏi quyền **trả lời tự động**. Cần cập nhật cả điều kiện nhận tin trong `chat/copilot.py` lẫn kiểm tra `staff_owned` trong `agent/runtime.py`. Chỉ nhánh soạn Copilot được chạy nền trên phiên staff.
- Với dữ liệu cũ agent + copilot, lấy owner làm chuẩn. Agent tiếp tục trả lời tới khi có bàn giao được tiếp nhận.

## 2. Một tin khách đi qua hệ thống thế nào

1. Lưu tin đến qua đường nhận tin hiện có. Nhân viên thấy tin ngay cả khi agent đang bận. Dùng ID tin đã lưu để bắt đầu một lượt soạn nền. UI không yêu cầu nhập lại vào ô “Khách nói…”.
2. Agent dùng lịch sử đúng hội thoại, thông tin khách, chính sách, kết quả tra cứu và các bước xử lý nghiệp vụ hiện có. Chạy graph Copilot có điểm dừng duyệt tool. Gửi kết quả về UI nhân viên dưới dạng **gợi ý kèm căn cứ** hoặc **đề xuất thao tác**.
3. **Áp dụng** chép gợi ý vào ô soạn chính. Nhân viên có thể sửa ở đó hoặc gửi nguyên văn. Các lựa chọn **Ngắn hơn**, **Mềm hơn**, **Thân thiện**, **Trang trọng** tạo phiên bản để đọc lại trước khi áp dụng. Nếu ô soạn đã có chữ do nhân viên nhập, giữ nội dung cho tới khi nhân viên chủ động chọn thay.
4. **Gửi** chạy kiểm tra trên đúng văn bản cuối cùng, lưu một tin với tác giả là nhân viên được phân công và giao tin cho khách qua luồng staff. Liên kết tin đã gửi với lượt gợi ý và căn cứ tương ứng. Lịch sử và memory dùng câu thực tế đã gửi. Bản nháp, kết quả đổi giọng và sự kiện duyệt chỉ hiển thị phía nhân viên.

**Đề xuất xử lý khi khách nhắn tiếp:** tiếp nhận mọi tin vào inbox. Gắn từng gợi ý với ID tin khách và phiên bản của lượt. UI ưu tiên lượt mới nhất. Kết quả nền đến muộn không được ghi đè gợi ý mới hay nội dung nhân viên đang gõ. Nếu tin mới đổi ý khách trong khi có thao tác chờ duyệt, đánh dấu đề xuất cũ hết hiệu lực và soạn lại theo ngữ cảnh mới.

## 3. Duyệt thao tác ghi

Tool đọc như tra giá, tìm sản phẩm, tra chính sách có thể chạy khi soạn. Với tạo đơn, cập nhật đơn, đặt lịch gọi lại, chuyển nhân viên hoặc xóa dữ liệu, dùng node `confirm` hiện có để dừng trước khi thực thi.

- Thẻ duyệt hiển thị tên thao tác, tham số và các trường cho phép sửa. Giá và SKU chỉ đọc. **Không duyệt** có thể kèm lý do để agent soạn hướng trả lời khác.
- **Duyệt** thực thi đúng đề xuất đã duyệt một lần. Khi tool hoàn tất, agent dùng kết quả thực tế để soạn gợi ý tiếp theo. Nếu tool lỗi, gợi ý phải phản ánh lỗi. **Áp dụng** và **Gửi** là hai bước sau đó.
- Kiểm tra phía server người duyệt, quyền sở hữu phiên, ID và trạng thái đề xuất. Xử lý bấm hai lần, retry và hai tab cùng duyệt. Khi tắt Copilot hoặc đóng phiên, vô hiệu hóa đề xuất chưa chạy. Lưu trạng thái duyệt và kết quả đủ để phục hồi sau restart mà không thực thi lại.

## 4. Bố cục chat và cảnh báo

| Vị trí | Nội dung và tương tác |
|---|---|
| Ngay trên ô soạn tin | Một khung Copilot dùng cho gợi ý mở đầu, gợi ý theo tin khách và thẻ duyệt thao tác. Chỉ hiện khi có nội dung. Cho đọc căn cứ, đổi phong cách và áp dụng vào ô chat. |
| Sidebar phải | Handoff Brief, cảnh báo Copilot, hồ sơ và lịch sử khách. Cảnh báo đang xử lý liên kết với câu trong ô soạn. |
| Khi nhận bàn giao | Dùng cách tạo gợi ý mở đầu hiện có từ brief, hồ sơ và lời thoại trước đó. Đưa kết quả vào cùng khung gợi ý. Khi khách nhắn, ưu tiên gợi ý trả lời tin mới. |

**Sửa cảnh báo tại chỗ.** Mỗi cảnh báo có thể sửa cần chỉ ra đoạn sai, giá trị đúng, căn cứ và phiên bản câu đã kiểm. Ví dụ với “Dạ mẫu này giá 4.500.000đ, em giao chiều nay nhé”, nếu báo giá xác minh là 4.890.000đ, nút **Sửa** chỉ thay “4.500.000đ” thành “4.890.000đ”. Sau đó kiểm lại toàn câu, kể cả cam kết giao hàng. Nếu nhân viên đã đổi câu, kiểm lại trước khi áp dụng. Khi chưa xác định được giá trị đúng, hiển thị cảnh báo để sửa tay. Giữ bước **Vẫn gửi** cho lỗi mà chính sách hiện tại cho phép nhân viên xác nhận.

## 5. Voice realtime

Trung tâm màn hình dành cho cuộc gọi và transcript. Dùng hai sidebar để nhân viên đọc gợi ý mở đầu, gợi ý theo lời khách, căn cứ, cảnh báo, Handoff Brief và hồ sơ. Nhân viên đọc gợi ý rồi nói qua mic. Ô nhập chữ của voice phục vụ kiểm thử, không dùng làm bước áp dụng hay gửi bắt buộc.

Với mic trực tiếp, khách nghe lời nhân viên ngay. Nếu nhận dạng sau đó phát hiện báo sai giá, sidebar hiển thị cảnh báo và câu đính chính để nhân viên nói tiếp. Với đường nhập chữ kiểm thử, tiếp tục kiểm câu trước khi TTS phát. Phạm vi thay đổi voice ở đây là trình bày và sử dụng gợi ý trong cuộc gọi.

## 6. Thứ tự triển khai

1. **Quyền và điều phối tin.** Nối chế độ Copilot với phiên staff và đường gửi tin khách thông thường. Tách việc ghi nhận tin vào inbox khỏi thời gian chạy agent. Điểm sửa chính là `chat/service.py`, `chat/store.py`, `chat/copilot.py` và `agent/runtime.py` trong package `src/ecommerce_callcenter_agent`.
2. **Vòng đời lượt soạn và duyệt.** Tái sử dụng `agent/harness.py`, `agent/copilot.py` và API Copilot. Gắn tin nguồn, căn cứ, đề xuất tool, kết quả và tin staff đã gửi. Hoàn thiện phục hồi trạng thái, chống trùng và xử lý lượt hết hiệu lực.
3. **Chat UI.** Chuyển khung trong `frontend/assets/copilot.js` đến trên ô soạn staff của `frontend/assets/app.js`. Nối Áp dụng, đổi phong cách, gợi ý mở đầu, cảnh báo và sửa tại chỗ. Xóa nhu cầu nhập hộ tin khách trong luồng chính.
4. **Voice UI.** Tổ chức dữ liệu cuộc gọi vào hai sidebar, nối với sự kiện gợi ý và cảnh báo đang có. Kiểm tra riêng đường mic và đường nhập chữ test.
5. **Kiểm thử xuyên suốt.** Chạy test backend, frontend và thử hai phía bằng một tab khách cùng một tab nhân viên trên cùng hội thoại.

## 7. Tiêu chí nghiệm thu

- [ ] Bật Copilot, khách gửi một tin. Inbox nhận đúng một tin, agent tạo đúng một lượt soạn, khách chưa thấy bản nháp.
- [ ] Áp dụng điền vào ô chat. Gửi nguyên văn, sửa rồi gửi và tự viết đều tạo đúng một tin staff với nội dung cuối cùng.
- [ ] Đổi phong cách giữ các dữ kiện đã xác minh. Gợi ý mở đầu và gợi ý tin mới hiển thị trong cùng khung.
- [ ] Đề xuất đặt đơn hoặc callback chưa tạo giao dịch trước khi duyệt. Từ chối không thực thi. Duyệt rồi retry chỉ thực thi một lần và sinh gợi ý từ kết quả tool.
- [ ] Khách gửi thêm tin trong lúc agent soạn hoặc chờ duyệt. Tin đến đủ, bản nháp staff đang gõ được giữ, thao tác đã lỗi thời không thể chạy.
- [ ] Sửa sai một giá chỉ thay đúng giá đó. Cảnh báo còn lại vẫn hiện. Câu thiếu căn cứ không có nút thay bằng một giá trị suy đoán.
- [ ] Refresh, mở hai tab, restart server, tắt Copilot hoặc đổi người nhận phiên đều giữ đúng quyền, lịch sử và trạng thái thao tác.
- [ ] Khi dùng mic thật, nhân viên xem được gợi ý và cảnh báo ở sidebar xuyên suốt cuộc gọi mà không phải thao tác với ô nhập chữ test.

## 8. Hướng dẫn thực hiện theo từng bước

Các mục 1–5 mô tả hành vi đã chốt. Các tên bảng, trường phiên bản và trạng thái lượt soạn bên dưới là **thiết kế đề xuất cho phần mới**. Nếu repo đã có cấu trúc tương đương ở thời điểm triển khai, dùng lại nó. Đường dẫn Python bên dưới tính từ `src/ecommerce_callcenter_agent/`. Làm lần lượt từ bước 0 đến bước 10. Mỗi bước có một phép thử để người thực hiện biết mình đã nối đúng luồng.

### Bước 0 — Ghi nhận hành vi cũ và dựng phép thử đối chứng

1. Đọc theo đường đi của một tin thật: `api/chat.py` → `chat/service.py::send_message` → `chat/store.py::begin_message`. Với cùng một hội thoại, ghi lại ID tin, sequence và receipt khi owner lần lượt là agent, queue và staff. Dùng fixture có sẵn trong `tests/test_api_chat.py` và `tests/test_chat_store.py`.
2. Đọc nhánh C.6 từ `api/copilot.py` → `chat/copilot.py::_copilot_customer_turn` → `agent/runtime.py::copilot_suggest`. Hiện tin có draft cũ có thể bị từ chối trước khi lưu. Tin của phiên staff lại nhận receipt `staff_owned` và thoát trước khi soạn. Đây là hai tình huống cần có test riêng.
3. Đọc cả hai UI hiện có. `frontend/assets/copilot.js` có vòng suggest/decide/rewrite/send riêng. `frontend/assets/app.js` có `ctxCopilotHtml`, ô `#staff-input`, `conv.draft`, `conv.held` và `sendStaffMessage`. Ghi nhận nút nào hiện gửi HTTP, nút nào chỉ điền chữ, để khi ghép hai UI không còn hai đường gửi.
4. Chạy bộ test ở mục 9 trước khi sửa. Trong test mới, dùng runtime giả có thể dừng ở một tín hiệu do test điều khiển. Có thể đo được việc inbox nhận tin trong lúc agent còn chạy mà không phụ thuộc tốc độ model thật.

**Qua bước khi** có thể tái hiện bằng test trường hợp staff nhận được tin nhưng chưa có gợi ý, đồng thời biết test nào bảo vệ auto-reply và staff trả lời tay.

### Bước 1 — Bật/tắt Copilot và xác định người phụ trách

| Phiên trước thao tác | Thao tác của nhân viên A | Trạng thái cần đạt |
|---|---|---|
| Queue có handoff đang chờ | Tiếp nhận | Gán A và bật Copilot trong cùng transaction |
| Agent, chưa bàn giao | Xem hội thoại | Agent tiếp tục trả lời, UI ẩn công tắc Copilot |
| Staff A | Bật lần đầu hoặc bấm lại | Staff A + copilot, chỉ một lần chuyển chế độ thực sự |
| Staff B | A bật, tắt hoặc duyệt | Báo phiên đang do B phụ trách, dữ liệu giữ nguyên |
| Staff A + copilot | Tắt | Staff A + auto theo tên mode trong DB, các tin kế tiếp vẫn vào inbox staff |
| Closed | Bật hoặc duyệt | Báo phiên đã đóng |

1. Sửa `ModeInput`, handler mode trong `api/copilot.py` và `CopilotMixin.set_mode` để biết người thao tác. Dùng cách API staff hiện hành nhận danh tính. Nếu môi trường có danh tính đăng nhập, lấy danh tính đó để kiểm quyền. Riêng cấu hình demo đang nhập mã nhân viên thì mã ấy chỉ đại diện cho người thao tác trong demo.
2. Dùng accept_handoff để gán người phụ trách và bật Copilot mặc định. Đường đổi mode chỉ cho phép nhân viên đã nhận phiên chuyển giữa copilot_staff và staff.
3. Khi tắt, thay nhánh cũ báo `copilot_pending` bằng vô hiệu hóa lượt chờ trong cùng lần đổi mode. Khi đóng/chuyển chủ cũng vô hiệu hóa quyền ghi kết quả của worker cũ. Thao tác đã bắt đầu thực thi phải đi qua quy trình đối soát ở bước 5.
- Với dữ liệu cũ agent + copilot, lấy owner làm chuẩn. Agent tiếp tục trả lời tới khi có bàn giao được tiếp nhận.

**Qua bước khi** hai nhân viên cùng bật thì chỉ một người nhận phiên. Tắt xong, khách nhắn tiếp vẫn do staff phụ trách.

### Bước 2 — Lưu lượt soạn độc lập với tin khách

1. Xem cách `ChatStore.migrate` đọc `chat/migrations/`, các bảng mode/feedback trong `ChatStore._copilot_tables` và quy tắc bảo vệ nội dung trong store. Tạo migration số kế tiếp tại thời điểm sửa. Thử trên cả DB trống và bản sao DB có hội thoại, mode và feedback cũ.
2. Tạo bản ghi lượt soạn. Tối thiểu lưu ID lượt, conversation ID, ID tin khách đã lưu, sequence tin nguồn, nhân viên và phiên bản quyền lúc nhận, trạng thái, revision, nội dung gợi ý, căn cứ, thông tin lỗi và ID tin staff đã gửi nếu có. Ràng buộc duy nhất trên cặp hội thoại và tin nguồn. Gợi ý mở đầu dùng khóa handoff hiện có, không tạo tin khách giả cho đủ khóa.
3. Lưu đề xuất ghi với ID hành động ổn định, ID lượt, tên tool, tham số đề xuất, người quyết định, tham số đã duyệt, trạng thái thực thi, kết quả hoặc mã tham chiếu từ hệ thống đích. Nếu một lượt có nhiều tool, mỗi hành động có bản ghi riêng. Bảo vệ cả tham số, căn cứ và kết quả nhạy cảm như nội dung chat. Nối với đường xóa dữ liệu của khách.
4. Dùng các chuyển trạng thái sau làm hợp đồng giữa worker và UI. Store cập nhật có điều kiện theo ID, trạng thái trước đó và revision. Một cập nhật trúng 0 dòng nghĩa là lệnh cũ hoặc đã được xử lý. Đọc lại kết quả hiện tại trước khi trả cho client.

| Tình huống | Trước → sau | Ai được chuyển |
|---|---|---|
| Lưu tin và nhận việc | queued → drafting | Một worker lấy được việc |
| Graph trả lời hoặc ngắt để duyệt | drafting → ready hoặc awaiting_approval | Worker của đúng lượt |
| Chấp thuận hoặc từ chối | awaiting_approval → resuming → ready hoặc awaiting_approval | Server tiếp tục đúng checkpoint |
| Nhân viên áp dụng | ready → ready | Chỉ composer thay đổi |
| Gửi câu cuối có liên kết lượt | ready → sent | Đường gửi staff sau khi lưu thành công |
| Tin mới, đổi chủ, tắt chế độ, bỏ gợi ý | Lượt chưa hoàn tất → superseded hoặc discarded | Store vô hiệu kết quả muộn |
| Soạn lỗi | drafting → failed | Staff vẫn có thể tự viết |

**Qua bước khi** mở lại store vẫn đọc được lượt đang chờ với đúng tin nguồn. Chạy lại migration và retry cùng tin đều không nhân đôi dữ liệu.

### Bước 3 — Một tin đến, hai nơi sử dụng

1. Trong `ChatService.send_message`, gom bước ghi tin đầu vào về một chỗ. Trong cùng transaction, gọi `begin_message` và tạo việc soạn nếu hội thoại active, thuộc staff, bật Copilot và tin là tin khách mới. Receipt `staff_owned` là kết quả đúng của inbox. Đừng dùng điều kiện `receipt.status == processing` để quyết định toàn bộ việc soạn.
2. Khi commit xong, trả receipt ngay và đánh thức worker. Giữ event `message.created` và quy tắc retry theo `client_message_id` của store. Retry cùng nội dung nhận cùng receipt. Cùng ID nhưng khác nội dung vẫn là conflict. Nếu worker chưa kịp chạy lúc tiến trình dừng, lần khởi động sau nhặt việc queued trong DB.
3. Worker xử lý tuần tự theo hội thoại để hai lượt không cùng sửa checkpoint. Trước khi chạy và trước khi lưu kết quả, đọc lại owner, mode, nhân viên, revision và tin nguồn mới nhất. Khi khách nhắn liên tiếp, giữ cả hai tin trong inbox, đưa nội dung chưa trả lời đến hết sequence mới nhất vào ngữ cảnh đúng thứ tự. Gợi ý mới phải hiểu được cặp câu như “Cho mình đặt mẫu A” rồi “À đổi thành mẫu B”.
4. Chọn quy tắc đơn giản cho phiên bản đầu: tin mới vô hiệu hóa đề xuất **chưa bắt đầu thực thi**, kể cả khi chưa rõ khách có đổi ý. Lưu lịch sử quyết định. Nếu thao tác cũ đã bắt đầu, đọc kết quả thực tế trước khi soạn câu liên quan. Khi worker timeout, trả trạng thái lỗi riêng cho staff, giữ nguyên receipt của khách.

**Qua bước khi** khóa runtime giả ở giữa lượt 1, gửi lượt 2 và đọc được ngay hai tin từ inbox. Mở khóa xong, chỉ kết quả hợp lệ của lượt mới nhất xuất hiện. Lịch sử phía khách không có event chứa draft, căn cứ hay tham số tool.

### Bước 4 — Cho graph soạn trong phiên staff

1. Theo dấu `admit_turn`, nhánh `staff_owned`, `owner_guard`, hai lần kiểm `owner_decision` trong `agent/runtime.py`, cùng `execution_allowed` được gọi trong `agent/harness.py`. Nếu chỉ sửa cửa vào, graph vẫn có thể dừng ở node kế tiếp hoặc lúc lấy kết quả.
2. Truyền ngữ cảnh nội bộ cho lượt Copilot gồm người phụ trách, quyền tại thời điểm bắt đầu và ID lượt. Tách kiểm tra “được soạn cho staff” khỏi “được phát câu trả lời cho khách”. Chỉ `copilot_suggest` và `copilot_resume` dùng quyền soạn này. Giữ chặn takeover trên `run`, `run_stream` và các đường trả lời tự động. Không tạm đổi owner thành agent để lách guard.
3. Dùng graph `build_graph(..., copilot=True)`. Gắn checkpoint với đúng lượt và lưu khóa để resume. Nếu dùng lại thread theo hội thoại như hiện tại, phải hủy interrupt cũ an toàn trước khi khởi động lượt mới. Chỉ đưa tin khách thật, câu staff đã gửi và dữ kiện tra cứu hợp lệ vào lịch sử trao đổi. Bản nháp bị thay, bị bỏ và câu đổi phong cách không trở thành phát ngôn với khách.
4. Khi graph trả reply, dùng `evidence(state, turn_id)` hiện có để lấy căn cứ đúng lượt rồi lưu snapshot. Nếu thiếu căn cứ thì trả danh sách rỗng. Khi graph ngắt, lưu danh sách action và chờ quyết định. Luồng soạn chỉ cập nhật bản ghi riêng của staff. Không gọi `finish_message(..., agent_text=...)`, TTS hoặc phát token ra luồng khách.

**Qua bước khi** dùng cùng một phiên staff gọi auto thì vẫn bị chặn, gọi Copilot thì nhận được draft riêng. Đổi chủ trong lúc model chạy phải chặn được cả kết quả lẫn tool của lượt cũ.

### Bước 5 — Duyệt tool và phục hồi sau lỗi

1. Dùng `WRITE_TOOLS` trong `agent/copilot.py` làm nguồn danh sách: `order_create`, `order_update`, `schedule_callback`, `handoff_transfer`, `privacy_delete_data`. Kiểm tra cả đường controller gọi tool lẫn đường model gọi tool đều qua node `confirm` của graph Copilot. Tool đọc vẫn chạy được để lấy căn cứ.
2. Thẻ duyệt lấy tên, tham số và trường cho phép sửa từ đề xuất server. Gửi quyết định kèm ID lượt, revision, ID action, approve, edits và lý do nếu từ chối. Kiểm lại quyền và dùng `validate_edits` ở server trước khi resume. Viết test gửi payload sửa giá/SKU trực tiếp tới API.
3. Khi duyệt, atomically nhận quyền resume đúng một lần rồi mới gọi `copilot_resume`. Bấm đôi hoặc retry cùng quyết định trả trạng thái đã lưu. Nếu một lần interrupt chứa nhiều action, hiển thị đủ các action mà quyết định bao phủ. Giữ quyết định đúng theo nhóm mà graph sẽ resume.
4. Mỗi lần ghi ra hệ thống đích dùng khóa chống lặp ổn định theo action nếu adapter hỗ trợ. Phân biệt lỗi trước khi gọi, lỗi đích xác nhận thất bại và trường hợp mất kết nối sau khi đích có thể đã ghi. Với trường hợp cuối, đối soát bằng khóa hoặc mã giao dịch. Nếu adapter không tra được, đánh dấu cần đối soát và khóa nút thử lại cho thao tác đó. Khóa SQLite một mình không giải quyết được sự cố giữa ghi bên ngoài và lưu kết quả.
5. Khi từ chối, resume bằng nhánh từ chối, không gọi adapter. Khi thành công hoặc thất bại đã rõ, graph dùng kết quả thực tế để tạo gợi ý mới. Nếu cần ghi thêm một thao tác thì hiện thẻ duyệt mới. Với handoff hoặc xóa dữ liệu làm thay đổi quyền truy cập, đọc lại quyền và trạng thái dữ liệu trước khi hiện kết quả.

**Qua bước khi** spy trên adapter đếm 0 lần trước duyệt, 0 lần khi từ chối, 1 lần sau hai yêu cầu duyệt đồng thời. Giả lập dừng tiến trình sau khi adapter thành công rồi mở lại, xác nhận không tạo đơn/lịch thứ hai.

### Bước 6 — Hợp đồng API và đường gửi cuối

| Điểm vào hiện có | Đầu vào/đầu ra cần bổ sung | Hành vi cần kiểm |
|---|---|---|
| Mode và GET copilot | Danh tính staff cho thao tác, mode, owner, pending, revision | Mở lại màn hình đọc được trạng thái hiện tại |
| Tin khách thông thường | Dùng nguyên client_message_id và content | Receipt không chứa gợi ý hoặc action |
| Copilot rewrite | ID lượt, revision, hint | Trả phiên bản mới của cùng gợi ý |
| Copilot decide/discard | ID lượt, revision, quyết định nếu có | Client cũ không tác động lên lượt mới |
| Copilot check | Văn bản đang soạn và mã phiên bản câu | Trả findings cùng bản sửa cục bộ khi xác minh được |
| POST staff messages | ID gửi ổn định, staff_id, content cuối, liên kết gợi ý nếu có | Trả receipt hoặc held cùng cảnh báo |

1. Mở rộng các model đầu vào/handler trong `api/copilot.py` và `api/chat.py`. Kiểm quyền cả khi đọc pending/evidence lẫn khi sửa. Tách dữ liệu Copilot khỏi event stream dùng chung với khách. Có thể dùng polling GET copilot mà frontend đã có cho phiên bản đầu. Khi stale, trả lỗi xung đột theo quy ước API kèm đủ thông tin để UI tải lại.
2. Hợp nhất bước ghi tin ở `ChatService.send_staff_message`. Chạy cả kiểm tra claim của C.6 và kiểm tra báo giá staff đang dùng trên đúng câu cuối. Gom cảnh báo trùng. Nếu cần xác nhận, trả held và không tạo tin. `Vẫn gửi` chỉ có hiệu lực với cùng văn bản, phiên và cảnh báo đã hiển thị mà chính sách cho phép. Khi câu thay đổi, kiểm lại.
3. Sau khi đạt kiểm tra, dùng đường `begin_message(sender_type="staff", sender_id=...)`. Ghi liên kết feedback với tin đã gửi trong cùng transaction nếu cùng DB. Nếu memory ở nơi khác, lưu dấu cần đồng bộ và cập nhật idempotent theo ID tin staff. Rà `AgentRuntime.copilot_send` trước khi tái sử dụng để tránh đếm một câu hai lần hoặc lưu sai vai người nói.
4. Đường `/copilot/send` cũ hiện ghi bằng `agent_text`. Với phiên staff mới, cho endpoint tương thích đi qua cùng dịch vụ gửi staff hoặc chuyển caller sang staff messages. Giữ đường tương thích legacy riêng như bước 1. Người tự viết có thể gửi kể cả khi agent chưa trả gợi ý. Phân biệt nguồn tự viết, dùng nguyên văn và đã sửa trong feedback, kể cả khi người dùng gửi một bản nháp cũ họ đã áp dụng trước đó.
5. Trong `sendStaffMessage` hiện có `newClientId()` cho mỗi lần bấm. Giữ lại ID theo một lần gửi logic và nội dung, dùng lại khi retry vì rớt mạng. Nếu nhận receipt thành công mới xóa composer. Mở lại cùng request đã lưu phải trả receipt trước khi chạy lại các tác dụng phụ.

**Qua bước khi** thử gửi nguyên văn, sửa rồi gửi và tự viết. Với từng ca, phía khách thấy đúng một tin, tác giả là nhân viên, memory nhận đúng câu cuối. Retry sau mất response không sinh thêm tin hoặc feedback.

### Bước 7 — Sửa đúng đoạn bị cảnh báo

1. Theo dấu hai nguồn `agent/copilot.py::check_reply` và `ChatService._copilot_alert_fields`. Với mỗi lỗi có giá trị đã xác minh, gắn vị trí trong **chuỗi gốc**, đoạn gốc, giá trị thay, căn cứ và phiên bản văn bản đã kiểm. Chỉ cấp bản sửa khi xác định được cả vị trí lẫn giá trị đúng của đúng sản phẩm.
2. Thống nhất đơn vị vị trí giữa Python và JavaScript. Một lựa chọn là gửi offset theo UTF-16 để JS dùng `slice`. Kiểm thử tiếng Việt có dấu, emoji đứng trước giá và trường hợp cùng một giá xuất hiện hai lần. Nếu dùng văn bản đã chuẩn hóa để tìm claim, ánh xạ vị trí về chuỗi gốc trước khi gửi cho UI.
3. Nút **Sửa** kiểm lại phiên bản và đoạn gốc tại vị trí đó. Nếu còn khớp, chỉ ghép tiền tố + đoạn thay + hậu tố vào composer và chạy check lại. Nếu người dùng đã gõ thêm, lấy lại cảnh báo cho bản hiện tại. Không dùng `replaceAll` hoặc gọi `copilot_revise` viết lại toàn câu cho nút này.
4. Khi giá chưa xác minh hoặc câu chứa cam kết thiếu căn cứ, cho thấy lý do và để người dùng sửa tay. Nếu một lần sửa giải quyết được giá nhưng còn cảnh báo khác, sidebar tiếp tục hiển thị cảnh báo còn lại.

**Qua bước khi** so sánh chuỗi trước/sau thấy tất cả ký tự ngoài đoạn sai giữ nguyên và việc bấm Sửa chưa gửi tin.

### Bước 8 — Ghép UI chat vào composer của nhân viên

1. Trong `frontend/assets/app.js`, thêm một vị trí render cố định ngay trên `#staff-input`. Giữ nút bật/tắt ở chỗ luôn truy cập được dù chưa có gợi ý. Trong `frontend/assets/copilot.js`, chỉnh `host`, `attach`, `render` và `act` để dùng vị trí mới. Gỡ phần nhập hộ “Khách nói…” khỏi luồng inbox thật. Nếu còn đường mô phỏng, đặt trong màn hình test.
2. Cho khung nhận một trong các nội dung: opening khi vừa bàn giao, action khi chờ duyệt, reply khi có gợi ý. Khi đang tải, giữ composer dùng được. Khi trống thì thu khung. Dùng opening từ `_build_chat_copilot` / `suggest_opening` có brief và lịch sử; giữ fallback hiện có. Khi đã có tin mới cần trả lời hoặc staff đã gửi lời mở đầu thì dừng hiện opening. Tránh gọi model lại mỗi lần render.
3. **Dùng gợi ý** cập nhật `conv.draft`, điền `#staff-input`, lưu ID và revision của gợi ý đã dùng rồi đưa focus về ô soạn. Nếu đang có nội dung khác, cho nhân viên lựa chọn giữ bản đang gõ hoặc thay bằng gợi ý. Áp dụng không gọi API gửi. Đổi phong cách dùng các hint có sẵn `shorter/softer/warmer/formal`, chỉ cập nhật thẻ sau khi có kết quả hợp lệ. Kiểm số liệu, tên sản phẩm và căn cứ trước khi chấp nhận bản viết lại.
4. Trong `ctxCopilotHtml`, giữ brief, hồ sơ và cảnh báo ở sidebar, bỏ các thẻ mở đầu/trả lời bị lặp với khung mới. Nối các cảnh báo của `conv.held` với nút Sửa ở bước 7. Sau khi sửa, nút Gửi phải đọc bản mới đang có trong composer thay vì bản held cũ.
5. Với mỗi request bất đồng bộ, giữ conversation ID, lượt và revision tại lúc gọi. Nếu đổi tab hội thoại hoặc response cũ về sau response mới, bỏ cập nhật UI đó. Polling và refresh không được xóa nội dung đang gõ. Xóa gợi ý, căn cứ và cảnh báo khỏi màn hình khi mất quyền.

**Qua bước khi** nhân viên nhận gợi ý từ tin khách gửi ở tab khác mà không nhập lại. Bấm chọn phong cách, Dùng gợi ý và Sửa đều chưa gửi gì. Chỉ một nút Gửi chính tạo tin phía khách.

### Bước 9 — Bố trí riêng cho cuộc gọi realtime

1. Đọc render `vcStaffHtml`, `vcSide`, `vcBrief`, `vcOpeningText` trong `frontend/assets/app.js`, cùng nguồn `voice/staff.py` và `voice/copilot.py`. Xác định sự kiện đang cập nhật suggestions và alerts của đúng call ID. Giữ nguồn mở đầu và kiểm giá hiện tại. Không chuyển request audio qua `send_message` của chat hoặc bật text-mode Copilot lên phiên voice một cách mặc định.
2. Bố cục đề xuất khi đủ chiều rộng: trái là brief và hồ sơ, giữa là điều khiển cuộc gọi cùng transcript, phải là gợi ý và cảnh báo theo thời gian. Trên màn hình hẹp cho thu/mở hai vùng mà vẫn truy cập được mic và transcript. Sửa `frontend/assets/styles.css` theo cấu trúc hiện có.
3. Dùng sự kiện lời khách đã chốt làm nguồn cho gợi ý theo lượt. Nếu luồng hiện tại đã phát gợi ý thì nối dữ liệu đó vào thẻ. Nếu thiếu, bổ sung tại handler nhận transcript cuối của khách, gắn call ID và turn ID để chỉ chạy một lần. Bỏ qua transcript tạm, lời staff và playback của bot. Gợi ý là dữ liệu để đọc trong sidebar, không đưa vào audio/TTS tự động.
4. Với mic thật, cảnh báo sau nhận dạng phải cho staff thấy chi tiết sai và câu đính chính để nói tiếp. Với đường nhập chữ test, giữ kiểm tra trước TTS. Khi cuộc gọi kết thúc, bỏ cập nhật đến muộn. Không thay đổi thông số VAD, STT hoặc smart end trong công việc bố trí Copilot.

**Qua bước khi** thử một lượt mic thật và một lượt nhập chữ test: mic vẫn truyền trực tiếp, sidebar cập nhật đúng người nói, còn đường test vẫn giữ được câu sai trước khi phát.

### Bước 10 — Nghiệm thu xuyên suốt

1. Tạo một phiên chat, mở một tab khách và hai tab nhân viên A/B. A nhận phiên và Copilot tự bật. B không được duyệt hoặc gửi thay. Từ tab khách gửi câu hỏi có sản phẩm xác định, kiểm tra sequence tin và thời điểm inbox thấy tin trước khi draft hoàn tất.
2. A thử lần lượt opening, gợi ý theo tin, đổi giọng, áp dụng, sửa và gửi. Đối chiếu transcript hai phía, feedback và nội dung memory. Khi ô staff có chữ, gửi một tin khách mới và xác nhận nội dung đang gõ còn nguyên.
3. Đề nghị đặt lịch, từ chối một lần, sau đó thử yêu cầu mới và duyệt. Tải lại trang trước khi duyệt; dùng hai tab cùng nhân viên để bấm duyệt cùng đề xuất. Đối chiếu số lần gọi adapter, mã lịch và bản gợi ý sau cùng. Lặp lại với adapter giả trả lỗi hoặc timeout sau khi ghi.
4. Thử giá sai kèm một cam kết thiếu căn cứ. Bấm Sửa giá, kiểm lại cam kết, xác nhận cảnh báo nếu được phép rồi gửi. Đổi nội dung sau khi nhận cảnh báo và kiểm tra xác nhận cũ hết hiệu lực.
5. Chạy lại các luồng đối chứng gồm agent auto, queue, staff trả lời thủ công, phiên cũ, chuyển quyền khi agent đang chạy, đóng phiên và voice. Ghi kết quả từng ca vào checklist mục 7. Ca nào chỉ chạy với fixture thì ghi rõ; kiểm thử mic thật và hệ thống đích giả lập là hai phép thử khác nhau.

## 9. Lệnh kiểm tra và nơi đặt test

Chạy tại root bằng môi trường Python của repo. Nếu mới tạo môi trường, cài theo lockfile bằng `uv sync --locked`. Có thể chạy từng nhóm khi hoàn thành bước tương ứng.

```powershell
# Bước 1–3: kiểm quyền, migration, receipt, retry và tiếp nhận handoff
uv run --no-sync python -X utf8 -m unittest tests.test_chat_store tests.test_api_chat tests.test_handoff_flow

# Bước 4–7: graph soạn, duyệt tool, căn cứ, cảnh báo, gửi câu cuối
uv run --no-sync python -X utf8 -m unittest tests.test_copilot tests.test_api_copilot

# Bước 8–9: inbox, hai sidebar, tương tác composer, đường voice staff
node frontend/tests/run.cjs
uv run --no-sync python -X utf8 -m unittest tests.voice.test_staff tests.voice.test_staff_audio tests.test_chat_voice_entry
```

Bổ sung ca mới vào file test gần nhất. Với frontend, dùng `frontend/tests/copilot.test.cjs` cho thẻ/duyệt/đổi giọng, `frontend/tests/ui.test.cjs` cho composer và `frontend/tests/voice.test.cjs` cho cuộc gọi. Nếu một test cũ yêu cầu gợi ý được gửi với tác giả agent, giữ ca đó cho dữ liệu legacy nếu còn hỗ trợ, rồi thêm ca riêng đòi tác giả staff cho luồng mới. Kết thúc bằng bộ test backend toàn repo bằng `uv run --no-sync python -X utf8 -m unittest discover -s tests -t .` và các ca hai tab ở bước 10.

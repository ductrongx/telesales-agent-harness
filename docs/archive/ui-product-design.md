# Thiết kế UI sản phẩm hoàn chỉnh — SudoCode Contact Center

> UI Streamlit hiện đã nối chat API vận hành: workspace telesale ở `/`, trang mô phỏng khách riêng `/khach-hang`, và `/hieu-qua` cho report/ước lượng/demo. Các SVG bên dưới là mockup thiết kế lịch sử, không phải số đo hay dữ liệu vận hành. Các phần chưa có backend được nêu tại §8, không giả thành đã hoàn thành.

## 1. Quyết định sản phẩm

Đây là ứng dụng tư vấn/call center có bộ nhớ, không phải một website thương mại điện tử đầy đủ và không phải dashboard debug agent.

Căn cứ: đề gốc C.1/C.2 yêu cầu bộ nhớ, nhận diện và tiếp nối; C.6 yêu cầu khung hội thoại, Call Brief và timeline cùng demo hai phiên; C.4 yêu cầu so sánh baseline tái lập; C.5 yêu cầu feedback/cải tiến có người kiểm soát. M1 không bắt buộc voice realtime hoặc dashboard phân tích M2.

Hai không gian tách biệt:
- **Màn khách:** một đường dẫn/cửa sổ riêng để hỏi và nhận tư vấn, không có menu telesale hay cấu hình kỹ thuật.
- **Workspace nội bộ:** inbox giám sát / hội thoại / context; nhận case backend, nhắn staff và đóng phiên. `/hieu-qua` tách vận hành thật, báo cáo BTC upload và giả định kinh doanh.

Trang ghi âm offline giữ trong tiện ích nội bộ, không đưa tab Call chưa có backend vào trang khách. Tách view không đồng nghĩa có auth production; mã sale chỉ ghi nhận thao tác.

## 2. Hình thức và điều hướng

- Thanh đầu trang: logo SudoCode, các mục nghiệp vụ, người đang thao tác. Không có Deploy, menu Streamlit, radio API/Mock hoặc địa chỉ backend trên màn sản phẩm.
- Không có sidebar cấu hình toàn cục. Cột danh sách hội thoại trong workspace là nội dung nghiệp vụ, chỉ hiện ở màn telesale.
- Nền trung tính sáng, panel trắng, chữ slate tương phản cao, một màu nhấn xanh cho hành động chính. Tránh gradient/hero quảng cáo và thẻ KPI không phục vụ công việc.
- Nhịp khoảng cách 8 px; body 16 px, heading 24–28 px, chú thích tối thiểu 13–14 px; nút chính cao khoảng 44 px, focus rõ, trạng thái không chỉ dựa vào màu.
- Nhãn người dùng: Cuộc hội thoại, Khách quay lại, Giá đã báo, Chờ tiếp nhận. Session ID, tool call, token map và JSON không chiếm giao diện mặc định.
- Desktop: workspace ba vùng inbox / hội thoại / context. Tablet context xuống dưới; mobile xếp dọc và ưu tiên hội thoại đang chọn, không ép ba cột nhỏ vào một hàng.
- Dữ liệu qua API thật, polling GET 3 giây; không còn local mock handoff hoặc fallback fixture khi backend lỗi.

## 3. Màn khách hàng

[Mockup màn khách](ui-design/customer.svg)

**Mục tiêu:** khách chỉ cần hiểu đang trò chuyện với ai và việc mua hàng đang ở bước nào.

- Header tên dịch vụ và nhãn Trợ lý AI hoặc Nhân viên; không giả là người thật.
- Hội thoại hiển thị khách / trợ lý / nhân viên bằng tên và avatar khác nhau.
- Kết quả tư vấn có thẻ sản phẩm, giá/ưu đãi đã kiểm chứng và điều kiện áp dụng. Giá lịch sử được ghi riêng, không tự đổi thành giá hiện hành.
- Ô nhập luôn gần phần hội thoại; trạng thái đang xử lý, mất kết nối, thử lại nằm gần lượt liên quan.
- Yêu cầu gặp nhân viên: chỉ hiện Đang chờ tiếp nhận sau khi backend xác nhận queued; chỉ hiện Nhân viên đã tiếp nhận sau accepted.
- Khách không thấy Call Brief, profile, ghi chú nội bộ, raw CRM hoặc trace.
- Kết thúc phiên không xoá ký ức đã được backend ghi. Lần liên hệ sau tạo phiên mới, không dùng một chat thread cũ để giả lập nhớ xuyên phiên.

**Luồng đặt hàng đích:** agent chuẩn bị lựa chọn/giá/điều kiện → khách xem tóm tắt và xác nhận → backend thực thi → UI hiển thị kết quả thật. Nút xác nhận không tự ghi đơn hoặc cấp quyền bằng metadata.

## 4. Workspace telesale — màn chính để demo

[Mockup workspace](ui-design/workspace.svg)

### Danh sách hội thoại

Nhóm Đang diễn ra / Chờ tiếp nhận / Đã kết thúc. Mỗi dòng có tên hiển thị đã bảo vệ, kênh, câu gần nhất, trạng thái và thời điểm. Chọn dòng đổi toàn bộ hội thoại/brief/profile theo cùng customer/session; không giữ panel khách cũ.

### Hội thoại và Call Brief

Header ghi khách, kênh, phiên mới/quay lại và người đang phụ trách. Khi nhận diện khách quay lại, **Call Brief phải sẵn sàng trước lượt tư vấn đầu tiên**, gồm:
1. Đã liên hệ mấy lần, lần cuối khi nào/kênh nào.
2. Sản phẩm và giá/khuyến mãi đã tư vấn, gắn nhãn lịch sử.
3. Nhu cầu còn hợp lệ, rào cản và việc đang chờ.
4. Hành động tiếp theo và nội dung cần xác nhận/kiểm tra lại.

Call Brief mặc định mở lúc bắt đầu phiên rồi có thể thu gọn. Không trình bày như mọi fact đều vừa được khách xác nhận lại. Giá/tồn kho hiện hành chỉ hiển thị khi có kết quả nguồn nghiệp vụ cho lần liên hệ này.

### Bộ nhớ khách hàng

- **Hồ sơ:** nhu cầu bền vững, diện tích, ngân sách, ưu tiên và thông tin cần cập nhật.
- **Lịch sử:** timeline từng phiên/ngày/kênh, tóm tắt, sản phẩm/giá đã báo và outcome.
- **Việc còn chờ:** hỏi người nhà, gọi lại, lựa chọn chưa chốt.
- Mở chi tiết một fact mới thấy nguồn và thời điểm; giá trị cũ đã thay thế không xuất hiện như một fact đang có hiệu lực.
- Chưa xác định/ambiguous identity: không mở lịch sử riêng của các ứng viên để đoán danh tính; chỉ hiện việc cần làm rõ.

### Handoff và kết thúc phiên

Handoff Brief là panel bàn giao riêng, không thay thế Call Brief: lý do chuyển, khách cần gì, AI đã làm gì, dữ liệu đã kiểm/chưa kiểm, việc còn thiếu và bước tiếp theo.

Luồng đích: yêu cầu → queued → nhân viên đọc brief → nhận xử lý được backend chấp thuận → staff-owned. Lúc đó AI ngừng phát phản hồi, ô soạn của nhân viên mở và hai màn cùng nhìn một hội thoại. Lỗi/chưa nhận không hiển thị đã bàn giao. Hoàn tất chốt outcome theo backend, không tự bật lại AI.

Kết thúc phiên ghi Chốt đơn / Hẹn lại / Chưa quyết định / Chuyển hỗ trợ cùng lý do. Feedback gắn vào đúng lượt hoặc phiên, không vào một ô ghi chú rời không có liên kết.

## 5. Màn xử lý ghi âm offline

[Mockup ghi âm](ui-design/audio.svg)

- Vùng chọn tệp/nghe lại có sự đồng ý; metadata ngày/kênh và nguồn vai người nói ở phần gọn, không yêu cầu server path.
- M1 ưu tiên tệp lượt khách đã tách. Nếu cả cuộc gọi chưa biết vai, hiển thị giới hạn/yêu cầu mapping; không biến lời nhân viên thành chỉ thị khách.
- Sau xử lý: transcript nguồn đã bảo vệ, text chuẩn hoá/ITN, intent, entities, uncertainties. Chọn entity xem được đoạn nguồn tương ứng.
- Timestamps/speaker/confidence chỉ hiện khi backend thực có; không tạo số đo trang trí.
- WER/CER và exact-match tiền/SĐT chỉ xuất hiện trong chế độ đánh giá có reference, không tự tính cho mọi file upload.
- Empty / đang xử lý / thành công / im lặng / hỏng / quá lớn / không hỗ trợ / timeout phải tách rõ.
- Upload chỉ xử lý perception. Không tự chạy agent, gọi commerce hoặc ghi memory. Không có transcript cố định làm fallback.

## 6. Bằng chứng và cải tiến trong demo

Tiện ích **Kết quả demo** của người trình bày mở báo cáo từ script đánh giá thật, không thay thế script:
- Run, bộ test, model/cấu hình và thời gian chạy.
- Baseline không-memory so với hệ thống trên cùng điều kiện.
- RQR, CCR, TSR, HR giá/KM; WER/CER và entity accuracy ở phần audio.
- Kịch bản thất bại và dẫn tới bằng chứng đã lọc, không chỉ số tổng.
- So sánh vòng 0/vòng 1 trên cùng tập test sau một thay đổi được duyệt.

Không có run thì hiện Chưa có kết quả, không điền số liệu mẫu. Dashboard realtime M2 không phải điều kiện để hoàn thành UI M1.

Chọn Knowledge Gap Loop cho phần cải tiến đích: câu hỏi chưa trả lời → mục thiếu tri thức → người duyệt nội dung → cập nhật phiên bản tài liệu/bộ test → đánh giá lại. Outcome và feedback/điểm đánh giá là hai nguồn tín hiệu. Không tự sửa giá/chính sách để tăng tỷ lệ chốt.

## 7. Kịch bản trình bày 5–8 phút

1. **Lần liên hệ 1:** mở cửa sổ khách; người trình bày chọn khách demo/kênh/ngày ở điều khiển nội bộ. Khách hỏi máy lọc cho phòng 25 m², ngân sách 5 triệu. Agent tra nguồn, tư vấn và báo giá; khách hẹn hỏi người nhà.
2. **Kết thúc phiên:** workspace ghi outcome Hẹn lại; timeline xuất hiện episode mới và profile/việc còn chờ từ backend.
3. **Lần liên hệ 2:** tạo session_id mới, cùng khách, có thể đổi Web → Zalo và đổi ngày nghiệp vụ. Workspace nhận diện, tự nạp Call Brief trước trả lời. Agent xác nhận tiếp nối, không hỏi lại diện tích/ngân sách.
4. **Chốt:** kiểm lại giá/ưu đãi/tồn kho, khách xác nhận, chỉ hiện Đã tạo đơn sau kết quả tool thành công. Hoặc dùng ca ngoài phạm vi để trình diễn handoff có brief và nhân viên thực sự nhận quyền.
5. **Ghi âm:** xử lý tệp được phép sử dụng; đối chiếu từ nói → text chuẩn → entity. Chỉ báo số đo từ run có ground truth.
6. **Kết quả:** chạy script hoặc mở run vừa sinh, chỉ ra baseline và mức thay đổi; trình bày một knowledge gap cùng bước phê duyệt/cải tiến.

Không cần giấu thao tác giả lập ngày/kênh trong demo nhưng chúng nằm ở điều khiển người trình bày, không xuất hiện như chức năng của khách. Không dùng ground truth hoặc expected outcome làm đầu vào model.

## 8. Ranh giới với repo hiện tại

UI hiện thực bằng Streamlit tùy biến, dùng `GET/POST /conversations`, history,
staff context, accept, staff message và close hiện có. Không gọi agent trực tiếp,
không sửa prompt/runtime/eval, không tự ghi DB hoặc thay đổi owner local.

Producer tạo brief/công bố state handoff do phần agent triển khai riêng. UI chỉ
đọc case thật: chưa có producer thì không tự tạo hàng chờ. Profile/timeline chỉ
hiện khi memory bật và identity đã resolve; chưa có luồng pre-call brief trước
identity. Outcome/feedback CRM và live voice chưa có backend; upload ASR offline đã có,
không trình bày mockup đích thành tính năng đang hoạt động.

Tính sáng tạo ngoài luồng tối thiểu: cùng một phiên xuyên AI–người với state
journey rõ; context nhấn việc cần xác nhận và giá lịch sử; báo cáo BTC whitelist;
mô hình năng lực có độ nhạy, giả định và chi phí, không dùng TSR giả doanh thu.
Các CTA nhận/gửi/đóng đều gọi API, điều khiển demo không điền trạng thái giả.

Đã kiểm chứng bằng browser hai vai trên backend runtime/SQLite/CRM thật, model
kịch bản và fixture state handoff; xem lệnh chạy, phạm vi smoke và giới hạn trong README.

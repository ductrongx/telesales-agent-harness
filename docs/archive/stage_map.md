# Business Stage Map — Tư vấn mua hàng

## 1. Khách mua hàng — Màn chat

**Ba cách bắt đầu:** khách mới chưa có lịch sử; khách quay lại mở phiên mới để tiếp tục hành trình; khách tiếp tục phiên đang mở sau khi tạm ngừng trả lời. Khách quay lại có thể tiếp tục mua hoặc yêu cầu hậu mãi, không mặc định mua mới.

```mermaid
%%{init: {'themeVariables': {'fontSize': '16px'}, 'flowchart': {'nodeSpacing': 30, 'rankSpacing': 35}}}%%
flowchart TD
    START([Khách liên hệ / tiếp tục liên hệ]) --> S1["S1. Nhận diện khách<br/>Xác nhận việc cần tiếp tục"]
    S1 --> PURPOSE{Mục đích liên hệ?}
    PURPOSE -- Mua / tiếp tục mua --> S2[S2. Nêu hoặc xác nhận nhu cầu]
    PURPOSE -- Hỗ trợ đơn đã mua --> POST[H1. Tiếp nhận hậu mãi]
    S2 --> S3[S3. Nhận tư vấn]
    S3 --> S4{S4. Khách quyết định?}
    S4 -- Cần thêm thông tin --> S3
    S4 -- Mua --> S5["S5. Xác nhận thông tin<br/>Yêu cầu tạo đơn"]
    S5 --> RESULT{Kết quả tạo đơn?}
    RESULT -- Thành công --> S6["S6. Ghi kết quả<br/>và bước tiếp theo"]
    RESULT -- Thất bại / chưa rõ --> HELP[H1. Tiếp nhận hỗ trợ]
    S4 -- Hẹn có thời gian --> WAIT[Ghi ngày giờ đã thống nhất]
    S4 -- Hẹn chưa rõ giờ / cân nhắc --> CONSIDER[Ghi hẹn hoặc băn khoăn còn lại]
    S4 -- Từ chối --> DECLINE[Ghi kết quả không mua]
    WAIT --> S6
    CONSIDER --> S6
    DECLINE --> S6
    POST -- Sang nhánh hỗ trợ --> HELP
    HELP -- Khép phiên với kết quả hỗ trợ --> S6
    S6 --> END([Kết thúc phiên])

    classDef step fill:#eff6ff,stroke:#60a5fa,color:#1e3a8a;
    classDef decision fill:#fff7ed,stroke:#fb923c,color:#7c2d12;
    classDef boundary fill:#ecfdf5,stroke:#34d399,color:#064e3b;
    class S1,S2,S3,S5,S6,WAIT,CONSIDER,DECLINE,POST,HELP step;
    class PURPOSE,S4,RESULT decision;
    class START,END boundary;
```

Đọc từ trên xuống. H1 được mở rộng ở phần 2; có thể giải quyết trực tiếp hoặc bàn giao. Các đường quay lại khác ghi trong bảng để sơ đồ không có quá nhiều đường vòng.

| Stage — mục đích | Actor và action chính | Outcome mong đợi | Transition / ngoại lệ |
| --- | --- | --- | --- |
| **S1 — Tiếp nhận:** biết khách là ai, cần tiếp tục việc gì | Khách cung cấp/xác nhận định danh và mục đích; AI/nhân viên xem lịch sử, Call Brief nếu có | Xác định đúng khách, phiên và hành trình liên quan | Mua → S2; hậu mãi → H1. Chưa rõ danh tính → xác minh hoặc tư vấn chung, chưa tiết lộ lịch sử |
| **S2 — Nhu cầu:** hiểu nhu cầu đang có hiệu lực | Khách nêu, bổ sung hoặc sửa nhu cầu; AI/nhân viên chỉ hỏi phần thiếu/cần xác nhận | Rõ sản phẩm, ngân sách, size/màu khi phù hợp và điều kiện lựa chọn | Đủ cho tư vấn → S3; mâu thuẫn → xác nhận trước khi dùng; cần người hỗ trợ → H1 |
| **S3 — Tư vấn:** giúp khách hiểu lựa chọn | AI/nhân viên kiểm tra sản phẩm, giá, khuyến mãi, hàng và chính sách; khách hỏi thêm/so sánh | Lựa chọn có căn cứ; băn khoăn được ghi nhận và giải đáp trong phạm vi | Đủ để quyết định → S4; đổi nhu cầu → S2; hỏi thêm/phản đối giá → tiếp tục S3; thiếu thông tin/ngoài thẩm quyền → H1 |
| **S4 — Quyết định:** xác định ý định tiếp theo | Khách chọn mua, hẹn lại, cân nhắc hoặc từ chối; AI/nhân viên ghi ý định và thời gian hẹn nếu có | Phân biệt hẹn cụ thể, hẹn chưa rõ thời gian, chưa quyết định và không mua | Mua → S5; cần thêm thông tin → S3; hẹn/cân nhắc/từ chối và muốn khép phiên → S6 |
| **S5 — Đặt hàng:** chuyển ý định mua thành kết quả đơn | Khách kiểm tra sản phẩm, số lượng, giá và giao nhận rồi xác nhận; AI/nhân viên yêu cầu tạo đơn khi thông tin đủ và được chấp thuận | Tạo đơn thành công, thất bại hoặc chưa xác định kết quả — ba outcome riêng | Thành công → S6; lỗi/chưa rõ → H1. Chỉnh thông tin → xác nhận lại S5; đổi sản phẩm/nhu cầu → S2–S3 |
| **S6 — Khép phiên:** biết kết quả và việc còn lại | AI/nhân viên thông báo outcome, ghi tóm tắt và bước tiếp theo; khách xác nhận hẹn nếu có | Phiên kết thúc với kết quả rõ; việc chưa giải quyết được giữ lại | Khách liên hệ lại → S1 của phiên mới; nếu còn trao đổi thì chưa khép phiên |
| **H1 — Hỗ trợ:** xử lý việc ngoài luồng mua thông thường | Khách nêu yêu cầu; AI/nhân viên xác nhận việc dang dở hoặc đơn liên quan, hỗ trợ trong phạm vi hoặc bàn giao | Đã giải quyết hoặc có yêu cầu còn chờ cùng bước tiếp theo | Trở lại đúng S2/S3/S5 nếu tiếp tục mua; hậu mãi không bắt buộc qua S2–S5; khép phiên → S6 |

**Hẹn cụ thể:** đã xác nhận ngày/giờ. **Hẹn chưa rõ thời gian:** khách nói sẽ liên hệ lại nhưng chưa xác định lúc nào. **Chưa quyết định:** khách còn cân nhắc, chưa hẹn. **Từ chối:** khách chủ động không mua. Không phản hồi không tự động là từ chối.

## 2. Nhân viên tư vấn — Màn làm việc

Nhân viên có thể tiếp nhận phiên trực tiếp hoặc tiếp quản từ AI. Khi tiếp quản, khách tiếp tục tại bước đang dang dở; không phải kể lại toàn bộ nhu cầu. Trong màn chat, AI và nhân viên không cùng gửi câu trả lời gây mâu thuẫn.

```mermaid
flowchart TD
    START([Phiên trực tiếp / yêu cầu hỗ trợ H1]) --> CONTEXT["Đọc tóm tắt<br/>và việc cần giải quyết"]
    CONTEXT --> OWNER{Cần bàn giao cho nhân viên?}
    OWNER -- Không --> DIRECT[AI / nhân viên hiện tại hỗ trợ trong phạm vi]
    OWNER -- Có --> REQUEST[Yêu cầu bàn giao]
    REQUEST --> QUEUE[Chờ nhân viên nhận]
    QUEUE -- Đã nhận --> HUMAN[Nhân viên tiếp tục bước dang dở]
    QUEUE -- Chưa có người nhận, khép phiên --> PENDING["Ghi yêu cầu chưa giải quyết<br/>và bước tiếp theo"]
    HUMAN --> RESULT{Đã giải quyết?}
    DIRECT --> RESULT
    RESULT -- Có, tiếp tục mua --> RESUME[Trở lại S2 / S3 / S5 phù hợp]
    RESULT -- Có, khép phiên --> DONE[Ghi xử lý hoàn tất]
    RESULT -- Chưa, cần xử lý tiếp --> PENDING
    DONE --> CLOSE[S6. Thông báo kết quả và lưu tóm tắt]
    PENDING --> CLOSE
    CLOSE --> END([Kết thúc phiên])
```

| Bước làm việc | Action của nhân viên | Kết quả / chuyển bước |
| --- | --- | --- |
| Tiếp nhận | Xem Call Brief: nhu cầu, sản phẩm/giá từng báo, băn khoăn, yêu cầu chưa xong; nhận phụ trách khi bàn giao | “Đã nhận” chỉ khi có nhân viên thực sự tiếp nhận; chưa nhận vẫn là đang chờ |
| Tiếp tục xử lý | Xác nhận phần thiếu, tư vấn hoặc xem yêu cầu đổi size/chỉnh đơn/khiếu nại; giải thích trong thẩm quyền | Trở lại stage mua phù hợp hoặc tiếp tục H1; ngoài thẩm quyền chuyển người phụ trách |
| Ghi kết quả | Phân biệt đã giải quyết với chưa giải quyết; ghi việc còn lại và thông báo khách | Hoàn tất hỗ trợ hoặc còn chờ; không đánh dấu hoàn tất chỉ vì đã chuyển người |
| Khép phiên | Ghi tóm tắt, hẹn nếu có và bước tiếp theo | S6; nhu cầu/yêu cầu chưa hoàn tất tiếp tục qua phiên sau |

**Cần bàn giao khi:** khách yêu cầu người thật; AI không có thông tin đáng tin cậy; yêu cầu vượt phạm vi/thẩm quyền; sự cố không xử lý được; tạo đơn thất bại hoặc chưa xác định kết quả cần xác minh. Thiếu thông tin thông thường có thể hỏi khách trước, không bắt buộc chuyển người ngay.

Hậu mãi đi từ S1 → H1: đổi size, chỉnh thông tin đơn, khiếu nại. Xác nhận đơn/yêu cầu liên quan trước khi xử lý; điều kiện được sửa/đổi và thẩm quyền phê duyệt là **TBD** theo chính sách. Chưa xác định kết quả tạo đơn thì phải làm rõ trước khi yêu cầu tạo lại, tránh đặt trùng.

## 3. Các flow cần có

Các flow có thể nối tiếp nhau trong cùng hành trình; khách chủ động liên hệ lại để tiếp tục.

| Flow / trigger | Đường đi chính | Ngoại lệ chính | Outcome |
| --- | --- | --- | --- |
| **FL01 — Mua ngay:** khách liên hệ với nhu cầu mua | S1 → S2 → S3 → S4 mua → S5 → S6 | Đổi nhu cầu → FL04; lỗi/chưa rõ đơn → FL06 | Đã tạo đơn chỉ khi có xác nhận thành công |
| **FL02 — Cân nhắc/hẹn/quay lại:** khách chưa mua hoặc hẹn liên hệ lại | S3 → S4 → ghi ý định, hẹn và ngữ cảnh → S6; khách quay lại S1 → bước dang dở | Hẹn chưa có ngày/giờ → ghi “chưa xác định thời gian”, không tự đặt lịch; giá/hàng thay đổi → FL05 | Hẹn cụ thể, hẹn chưa rõ thời gian hoặc chờ quyết định; tiếp nối ở phiên sau |
| **FL03 — Không mua:** khách chủ động từ chối | S4 → ghi kết quả, lý do nếu khách cung cấp → S6 | Chỉ phản đối giá/hỏi thêm → S3, chưa coi là từ chối | Không mua cho nhu cầu hiện tại |
| **FL04 — Đổi nhu cầu/chỉnh thông tin trước tạo đơn:** khách yêu cầu sửa | Xác nhận phần thay đổi → S2/S3 hoặc S5 → xác nhận lại | Mâu thuẫn chưa rõ → hỏi xác nhận; đã tạo đơn → FL07 | Lựa chọn được xác nhận mới có hiệu lực |
| **FL05 — Thông tin bán hàng thay đổi:** giá/KM/hàng hiện tại khác lần trước | S3 kiểm tra → giải thích khác biệt → đề xuất trong phạm vi → S4 | Không xác minh được/khách đòi ngoại lệ → FL06; không tự hứa giữ ưu đãi | Khách quyết định dựa trên thông tin hiện hành |
| **FL06 — Hỗ trợ/bàn giao:** khách yêu cầu người thật hoặc AI không giải quyết được | H1 → tóm tắt → yêu cầu bàn giao → chờ → nhân viên nhận → tiếp tục việc dang dở | Chưa ai nhận hoặc chưa giải quyết → ghi việc còn lại; hẹn bước tiếp theo nếu được xác nhận | Đã giải quyết hoặc vẫn chờ hỗ trợ; phiên có thể kết thúc ở cả hai trạng thái |
| **FL07 — Hậu mãi:** khách có đơn yêu cầu đổi size/chỉnh đơn/khiếu nại | S1 → xác nhận đơn và yêu cầu → H1 → xử lý/chuyển phụ trách → S6 | Không rõ đơn/danh tính → FL08; ngoài chính sách/thẩm quyền → FL06 | Yêu cầu được tiếp nhận, hoàn tất hoặc còn chờ; không mặc định tư vấn mua mới |
| **FL08 — Chưa rõ danh tính:** chưa đủ căn cứ gắn khách với lịch sử | Xác nhận thông tin cần thiết → tiếp nối đúng hành trình | Chưa xác minh được → tư vấn chung hoặc FL06; không tiết lộ lịch sử | Đúng người hoặc tiếp nhận an toàn; cách xác minh **TBD** |
| **FL09 — Tạm ngừng:** khách ngừng phản hồi trong phiên | Chờ khách; khi khách trả lời tiếp tục stage trước đó | Chỉ khép phiên theo điều kiện **TBD**; sau khi đã khép thì mở phiên mới | Không tự ghi không mua; giữ việc chưa hoàn tất |
| **FL10 — Đổi kênh:** khách chuyển hotline/Fanpage/Zalo | S1 xác nhận cùng khách và việc cần tiếp tục → xem lịch sử → tiếp nối stage dang dở | Định danh không khớp/đang có nhiều phiên → xác minh, không tự gộp sai; phối hợp liên hệ **TBD** | Cùng hành trình dù đổi kênh; tránh hỏi lại |

**M1:** nhận diện quay lại, Call Brief, không hỏi lại, xử lý đổi ý, bàn giao, tạo đơn, dữ liệu đa kênh và ghi nhận hẹn. Tiếp nhận đổi size/khiếu nại cũng thuộc M1. **M2:** tra/cập nhật đơn, phát hiện chủ động thay đổi KM/tồn kho và lập lịch callback. Ca đòi KM hết hạn vẫn là lựa chọn test khó M1; map này không yêu cầu gọi điện tự động.

## 4. Phân loại trạng thái và flag

- **Stage:** giai đoạn nghiệp vụ, ví dụ tư vấn S3 hoặc đặt hàng S5.
- **Action:** việc actor làm, ví dụ xác nhận nhu cầu hoặc nhận bàn giao.
- **Transition:** điều kiện chuyển/quay lại bước, ví dụ khách đồng ý mua → S5.
- **Status:** tình trạng hiện tại của phiên, hành trình, đơn hoặc yêu cầu hỗ trợ.
- **Flag:** điều kiện đặc biệt cần chú ý, có thể đồng thời tồn tại; không phải stage.
- **Outcome:** kết quả action/phiên, ví dụ đã tạo đơn, ghi nhận hẹn hoặc còn chờ hỗ trợ.

### Trạng thái theo đối tượng

| Đối tượng | Status và điều kiện chuyển |
| --- | --- |
| **Phiên liên hệ** | **Đang trao đổi** → **Chờ khách** khi chờ phản hồi; khách phản hồi → đang trao đổi. Chờ bàn giao dùng trạng thái của yêu cầu hỗ trợ bên dưới. **Đã kết thúc** khi khép phiên và ghi kết quả; tiếp tục liên hệ sau đó là phiên mới |
| **Hành trình mua** | **Đang tư vấn** → **Chờ quyết định** khi còn cân nhắc hoặc **Đã hẹn liên hệ lại** khi khách hẹn, có/không có thời gian cụ thể. Đồng ý mua → **Đang đặt hàng** → **Đã tạo đơn** nếu thành công. **Không mua** chỉ khi khách chủ động từ chối; khép phiên vẫn giữ việc chưa hoàn tất |
| **Đặt hàng** | **Chờ xác nhận** → **Đang tạo đơn** khi khách chấp thuận và thông tin đủ → **Thành công / Thất bại / Chưa xác định kết quả** theo kết quả thực tế. Hai trạng thái sau cần xử lý/xác minh, không đồng nghĩa khách từ chối |
| **Yêu cầu hỗ trợ** | **Đã tiếp nhận** → giải quyết trực tiếp hoặc **Yêu cầu bàn giao** → **Chờ nhân viên** → **Nhân viên đã nhận** → **Đang xử lý**. Sau xử lý: **Hoàn tất** khi việc đã giải quyết hoặc **Chưa giải quyết** khi còn việc; chuyển tiếp người phụ trách không phải hoàn tất. Khi tiếp tục xử lý yêu cầu còn chờ → đang xử lý hoặc chờ người phụ trách nhận |
| **Lịch hẹn** | **Có thời gian cụ thể / Chưa xác định thời gian** theo thông tin khách xác nhận. Khi khách liên hệ lại → tiếp tục bước dang dở và ghi kết quả; thay đổi hẹn chỉ khi được xác nhận |

Hỗ trợ sau mua có trạng thái riêng, không xóa kết quả **đã tạo đơn** của hành trình mua. AI/nhân viên phụ trách là actor hiện tại, không phải status mua hàng. “Đã tạo đơn” không đồng nghĩa đã thanh toán, đã giao hàng hoặc mọi yêu cầu hậu mãi đã xong; mốc kết thúc toàn bộ journey là **TBD**.

### Flag cần chú ý

**Khách quay lại; đổi kênh; cần xác minh; thông tin mâu thuẫn; nhu cầu thay đổi; phản đối giá; hỏi người nhà; hết hàng; giá/KM thay đổi; thiếu thông tin đáng tin; lỗi/chưa rõ kết quả đơn.** Flag được gỡ khi điều kiện đã được làm rõ/giải quyết; kết quả và thông tin từng trao đổi vẫn thuộc lịch sử.

Hẹn cụ thể, hẹn chưa rõ thời gian và chưa quyết định cần ghi riêng, không gộp chung thành “hẹn lại”.

## 5. User story

| ID | Người dùng cần gì | Flow liên quan |
| --- | --- | --- |
| US01 | Là khách mới, tôi muốn nêu nhu cầu và nhận lựa chọn phù hợp để quyết định mua | FL01 |
| US02 | Là khách quay lại, tôi muốn tiếp tục chuyện cũ, chỉ bổ sung/xác nhận phần cần thiết | FL02 |
| US03 | Là khách còn băn khoăn, tôi muốn hỏi thêm, so sánh, phản đối giá, hẹn hoặc từ chối để tự quyết định | FL02/FL03/FL05 |
| US04 | Là khách, tôi muốn sửa lựa chọn và kiểm tra thông tin trước khi đặt để đơn đúng nhu cầu | FL01/FL04 |
| US05 | Là khách, tôi muốn biết giá/hàng hiện tại và hiểu thay đổi so với lần trước | FL05 |
| US06 | Là khách cần hỗ trợ, tôi muốn biết đã có người nhận chưa, việc đã giải quyết hay còn chờ, và tiếp tục đúng việc dang dở | FL06 |
| US07 | Là khách, tôi muốn được nhận diện đúng và thông tin không lộ cho người khác | FL08/FL10 |
| US08 | Là nhân viên, tôi muốn xem Brief/lịch sử và nhận bàn giao để tiếp tục việc chưa xong | FL02/FL06/FL07/FL10 |
| US09 | Là nhân viên, tôi muốn ghi kết quả, hẹn và bước còn lại để phiên sau tiếp nối được | FL01–FL10 |
| US10 | Là khách tạm dừng chat, tôi muốn tiếp tục phiên còn mở hoặc tiếp nối phiên mới mà không bị coi là từ chối mua | FL09 |
| US11 | Là khách đổi kênh liên hệ, tôi muốn được tiếp tục cùng hành trình mà không kể lại từ đầu | FL10 |
| US12 | Là khách đã mua, tôi muốn đổi size/chỉnh thông tin đơn/khiếu nại mà không phải đi qua tư vấn mua mới | FL07 |
| US13 | Là khách hẹn lại, tôi muốn thời gian hẹn hoặc việc chưa rõ thời gian được ghi nhận để lần liên hệ sau tiếp tục đúng ngữ cảnh | FL02 |
| US14 | Là khách đặt hàng, tôi muốn biết đơn đã tạo thành công, thất bại hay đang được xác minh để không đặt trùng | FL01/FL06 |

## 6. Điểm chốt của map

- **Session là một phiên liên hệ; journey là toàn bộ quá trình thực hiện nhu cầu**, có thể qua nhiều phiên, kênh và người tư vấn. Tạm ngừng phản hồi chưa mặc nhiên tạo phiên mới; kết thúc session chưa đồng nghĩa kết thúc journey.
- **Tiếp nối đúng việc:** khách mới được hỏi nhu cầu; khách quay lại/đổi kênh được xác nhận việc cần tiếp tục từ thông tin đã có; hậu mãi đi vào H1; bàn giao tiếp tục stage đang dang dở.
- **Thông tin hiệu lực:** thay đổi nhu cầu được khách xác nhận mới thay thế lựa chọn trước cho việc đang xử lý. Nếu mâu thuẫn chưa rõ, hỏi xác nhận và không tự chọn một giá trị. Trường hợp người khác dùng chung định danh chưa được phép coi là khách đổi ý.
- **Thông tin bán hàng:** giá/KM/tồn kho từng báo là lịch sử, không mặc nhiên còn hiệu lực. Trước cam kết hoặc đặt hàng cần xác nhận thông tin hiện hành; ngoại lệ giữ ưu đãi cũ phải được người có thẩm quyền xác nhận theo chính sách **TBD**.
- **Đơn và hỗ trợ:** xác nhận thông tin chưa phải đã tạo đơn; tạo đơn chỉ thành công khi có xác nhận kết quả. Nhận bàn giao chưa phải giải quyết xong. Khép phiên khi còn việc phải ghi rõ việc chưa xong và bước tiếp theo; không cam kết thời hạn chưa được thống nhất.

**Ví dụ:** phiên 1 khách hỏi sản phẩm, được tư vấn và hẹn hỏi người nhà → ghi tóm tắt. Phiên 2 khách liên hệ qua kênh khác → xác nhận đúng khách/hành trình, tiếp nối băn khoăn, kiểm tra thông tin hiện tại → khách xác nhận → tạo đơn → khép phiên. Lần sau khách khiếu nại → S1 → H1, không bắt đầu lại tư vấn mua mới.

### Các quyết định nghiệp vụ cần thống nhất

- **TBD — Phiên/hành trình:** khi nào đóng phiên do không phản hồi; khi nào kết thúc/mở lại journey; cách phân biệt nhiều nhu cầu hoặc nhiều phiên cùng khách.
- **TBD — Nhận diện đa kênh:** căn cứ xác nhận cùng người/cùng hành trình; xử lý định danh dùng chung hoặc thông tin mâu thuẫn; phối hợp khi khách liên hệ nhiều kênh cùng lúc.
- **TBD — Lịch hẹn:** cách xác nhận/đổi thời gian và xử lý hẹn chưa rõ thời gian hoặc đã quá hẹn khi khách quay lại.
- **TBD — Hỗ trợ:** người/nhóm nhận, thẩm quyền, thời gian chờ, bước tiếp theo khi chưa có người nhận/chưa giải quyết và tiêu chí đóng yêu cầu.
- **TBD — Đơn/chính sách:** thông tin bắt buộc trước đặt hàng; xử lý đơn thất bại/chưa rõ; điều kiện đổi size/chỉnh đơn/khiếu nại; quyền duyệt ngoại lệ giá/KM.

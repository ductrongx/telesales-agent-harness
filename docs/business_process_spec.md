# Đặc tả nghiệp vụ chi tiết — Tư vấn mua hàng đa phiên, đa kênh
### Mức độ hoàn thành

| Nhóm nghiệp vụ | M1 — bắt buộc | M2 — nâng cao |
|---|---|---|
| Kênh tiếp nhận | Chat văn bản; cuộc gọi hotline đã ghi âm được chuyển thành chữ | Nói chuyện gần thời gian thực, xử lý khách ngắt lời |
| Nhận diện, tiếp nối | Nhận ra khách quay lại qua số điện thoại / tài khoản kênh; tóm tắt khách; mở đầu bằng câu xác nhận; không hỏi lại; tiếp nối khi đổi kênh | Nhận ra khách gọi từ số lạ |
| Ghi nhớ | Ghi gì / không ghi gì; xử lý khách đổi ý | Thời hạn hiệu lực, truy được nguồn gốc của từng thông tin, chống ghi nhầm khi khách nói sai hoặc dùng chung số *(team làm sớm vì có trong ca khó)* |
| Bán hàng | Tư vấn, báo giá, KM, tồn kho theo hôm nay; tạo đơn; hẹn gọi lại; xử lý KM đã hết hạn | Tự phát hiện KM hết hạn / hàng hết và chủ động xử lý; chủ động tra cứu, cập nhật đơn |
| Hậu mãi | Tiếp nhận đổi size, đổi sản phẩm, khiếu nại | Gọi lại sau khi đơn đang giao để xử lý tiếp |
| Bàn giao | Chuyển người đúng lúc, kèm bản bàn giao | Gợi ý câu trả lời cho nhân viên; cảnh báo khi nhân viên sắp cam kết sai |
| Kiểu khách | Do dự hỏi người nhà · so giá · đã mua gọi lại đổi size / khiếu nại | Thêm: hỏi nhiều không mua · gọi lần 3 đã hết kiên nhẫn |
| Chất lượng | Đánh giá tự động, so với tổng đài không có bộ nhớ | Chấm bằng AI có đối chiếu với người chấm |
| Cải tiến | 1 cơ chế, đo 2 vòng, có người duyệt | 2 cơ chế, từ 3 vòng, phân tích cải tiến gây hại |

---

## 1. Khách mua hàng — Màn chat

### 1.0 Toàn cảnh

```mermaid
flowchart TD
    START([Khách liên hệ]) --> ID{"S1. Nhận diện<br/>khách là ai?"}
    ID -- Khách mới --> NEED["S2. Hỏi nhu cầu"]
    ID -- "Khách quay lại<br/>(đã rõ danh tính)" --> BRIEF["Xem tóm tắt khách<br/>+ kiểm tra thông tin đã thay đổi"]
    ID -- Chưa rõ danh tính --> VERIFY["Xác minh 1 câu<br/>chưa nói lịch sử"]
    VERIFY -- Rõ --> BRIEF
    VERIFY -- Không rõ --> NEED
    BRIEF --> OPEN["Mở đầu bằng<br/>câu xác nhận tiếp nối"]
    OPEN --> PURPOSE{Mục đích?}
    PURPOSE -- Tiếp tục mua --> RESUME["Quay lại đúng bước đang dở<br/>S2 / S3 / S4 / S5"]
    PURPOSE -- Hỗ trợ đơn đã mua --> H1["H1. Hậu mãi"]
    NEED --> S3["S3. Tư vấn<br/>giá · KM · tồn kho · chính sách"]
    RESUME --> S3
    S3 --> S4{"S4. Quyết định"}
    S4 -- Cần thêm thông tin --> S3
    S4 -- Mua --> S5["S5. Xác nhận và tạo đơn"]
    S4 -- "Hẹn / cân nhắc / từ chối" --> S6
    S5 -- Thành công --> S6["S6. Khép phiên<br/>ghi kết quả và việc còn lại"]
    S5 -- "Thất bại / chưa rõ" --> HELP["H1. Hỗ trợ / bàn giao"]
    H1 --> HELP
    HELP --> S6
    S6 --> END([Kết thúc phiên])
```

**Ba cách bắt đầu một phiên:**

| Cách bắt đầu | Nhận biết | Xử lý |
|---|---|---|
| Khách mới | Không có hồ sơ | Hỏi nhu cầu như bình thường |
| Khách quay lại, mở phiên mới | Có hồ sơ và lịch sử | Dùng tóm tắt khách, mở đầu bằng câu xác nhận tiếp nối, đi tiếp từ bước đang dở |
| Khách tiếp tục phiên đang mở | Phiên chưa đóng, khách trả lời lại sau khi tạm ngừng | Tiếp tục đúng câu đang dở. Không chào lại, không tóm tắt lại |

---

### 1.1 S1 — Tiếp nhận và nhận diện

**Mục tiêu:** xác định đúng khách, đúng hành trình cần tiếp tục; không làm lộ thông tin của người khác.

```mermaid
flowchart TD
    A([Tin nhắn / cuộc gọi đến]) --> B["Lấy định danh: số điện thoại,<br/>tài khoản Zalo / Facebook,<br/>hoặc số khách tự gõ trong tin nhắn"]
    B --> C{Tra hồ sơ}
    C -- Không có --> NEW["Khách mới"]
    C -- Đúng 1 hồ sơ --> D{"Ngữ cảnh khớp?<br/>tên, ngành hàng đang hỏi"}
    C -- "Nhiều hồ sơ<br/>(dùng chung số)" --> AMB["Hỏi 1 câu: đang nói chuyện với ai"]
    D -- Khớp --> RET["Khách quay lại"]
    D -- Không khớp --> AMB
    AMB -- "Khớp đúng 1 người" --> RET
    AMB -- Không rõ --> GEN["Tư vấn chung như khách mới<br/>không nhắc lịch sử<br/>không ghi vào hồ sơ nào"]
    RET --> E["Chuẩn bị tóm tắt khách ≤ 5 giây<br/>kiểm tra: KM còn hạn? còn hàng?<br/>có liên hệ kênh khác?"]
    E --> F["Câu mở đầu xác nhận tiếp nối"]
```

**Tóm tắt khách** (hiện ra cho trợ lý AI và nhân viên ngay khi nhận diện xong):

| Nội dung | Ví dụ |
|---|---|
| Khách là ai, xưng hô | Chị Hoa |
| Số lần đã liên hệ, lần gần nhất (ngày, kênh, kết quả) | 1 lần, 15/10, hotline, hẹn gọi lại |
| Sản phẩm đã tư vấn và giá đã báo (kèm ngày báo) | AirPure Y, 5.200.000đ, tặng màng lọc (báo ngày 15/10) |
| Thông tin đã biết, **không hỏi lại** | Phòng 25m², có bé nhỏ, ngân sách khoảng 5 triệu |
| Rào cản còn lại | Chờ hỏi ý chồng |
| Cảnh báo thay đổi | KM tặng màng lọc còn hạn đến 22/10 · sản phẩm còn hàng |
| Câu mở đầu gợi ý và bước nên làm tiếp | "Chị đã trao đổi với anh nhà chưa ạ?" → chốt đơn nếu đồng ý |

**Câu mở đầu xác nhận tiếp nối:**
- Gọi đúng tên và xưng hô.
- Nhắc **tối đa 2 thông tin** liên quan nhất, thường là sản phẩm và rào cản.
- Kết thúc bằng một câu hỏi mời khách nói tiếp.

> ✅ "Dạ em chào chị Hoa, hôm 15/10 em có tư vấn chị máy AirPure Y cho phòng ngủ. Chị đã trao đổi với anh nhà chưa ạ?"
> ❌ "Dạ chị quan tâm sản phẩm nào ạ?" (hỏi như khách mới)
> ❌ "Dạ chị Hoa phòng 25m², có bé nhỏ, ngân sách 5 triệu, hôm trước báo 5.200.000đ, chờ hỏi chồng…" (đọc vẹt cả hồ sơ)

**Không được:**
- Gộp hai hồ sơ dùng chung số điện thoại.
- Nhắc lịch sử hoặc đơn hàng khi chưa chắc đúng người.
- Bắt khách đã mua hàng đi lại luồng tư vấn khi họ chỉ cần hậu mãi.

---

### 1.2 S2 — Nêu hoặc xác nhận nhu cầu

**Mục tiêu:** nắm đúng nhu cầu **đang có hiệu lực**; chỉ hỏi phần còn thiếu.

**Hỏi hay không hỏi:**

| Thông tin | Cách hỏi |
|---|---|
| Chưa từng có | Hỏi mở bình thường |
| Đã biết, còn hiệu lực | **Không hỏi.** Chỉ dùng câu xác nhận khi thật sự cần, và mỗi thông tin chỉ xác nhận **1 lần** trong một phiên |
| Đã biết nhưng quá thời hạn (xem 6.2) | Hỏi lại bằng câu xác nhận: "Chị vẫn nhận hàng ở Đống Đa ạ?" |

**Khi khách nói khác với thông tin đã biết:**

```mermaid
flowchart TD
    A["Khách nêu thông tin khác điều đã biết"] --> B{"Có dấu hiệu<br/>người khác đang dùng<br/>chung tài khoản?"}
    B -- Có --> ID["Quay lại S1: xác minh danh tính<br/>không coi là đổi ý"]
    B -- Không --> C{"Khách nói rõ<br/>là đổi ý?"}
    C -- "Có: 'thôi lấy màu trắng'" --> D["Dùng thông tin mới<br/>thông tin cũ hết hiệu lực<br/>chỉ giữ 1 giá trị"]
    C -- "Không rõ đổi ý hay nhầm" --> E["Hỏi 1 câu xác nhận<br/>chưa thay thông tin cũ"]
    C -- "Chỉ cho lần này:<br/>'lần này giao về cơ quan'" --> F["Dùng cho đơn hiện tại<br/>không đổi hồ sơ"]
    E -- Khách xác nhận --> D
    E -- Khách giữ như cũ --> G["Giữ thông tin cũ"]
    D --> H{"Ảnh hưởng<br/>lựa chọn đang có?"}
    H -- Có --> S3["Quay lại S3 tư vấn lại"]
    H -- Không --> NEXT["Tiếp tục bước đang làm"]
```

**Đủ để sang S3 khi:** đã rõ loại sản phẩm và các điều kiện chọn chính của ngành hàng đó.
- Máy lọc không khí: diện tích phòng, có trẻ nhỏ hay không, ngân sách.
- Máy lọc nước: nguồn nước, số người dùng.
- Giày, áo: size, màu, mục đích sử dụng.
- Mẹ & bé: độ tuổi của bé, nhu cầu cụ thể.

Thiếu điều kiện nào thì hỏi đúng điều kiện đó.

---

### 1.3 S3 — Nhận tư vấn

**Mục tiêu:** đưa lựa chọn có căn cứ. Mọi con số nói với khách đều phải theo thông tin **hiện hành** của shop.

```mermaid
flowchart TD
    A["Chọn sản phẩm phù hợp<br/>theo nhu cầu đã xác nhận"] --> B["Kiểm tra tồn kho hôm nay"]
    B -- Còn hàng --> C["Tính giá hiện hành hôm nay"]
    B -- "Hết, có ngày về" --> B1["Nói ngày dự kiến có hàng<br/>đề xuất SP tương đương<br/>hoặc hẹn báo lại"]
    B -- Ngừng bán --> B2["Giới thiệu sản phẩm thay thế"]
    C --> D{"Khách từng được<br/>báo giá khác?"}
    D -- Không --> E["Báo giá cuối và KM đang áp"]
    D -- "Có, giá nay khác" --> F["Giải thích lý do:<br/>KM theo thời điểm / đã hết hạn<br/>báo giá hiện hành + KM đang có"]
    D -- "Có, giá vẫn vậy" --> E
    F --> E
    E --> G{Khách phản hồi}
    G -- "Hỏi thêm / so sánh" --> A
    G -- "Đắt quá / bên kia rẻ hơn" --> H["Xử lý phản đối giá<br/>vẫn ở S3, chưa phải từ chối"]
    H --> G
    G -- Đủ để quyết --> S4([S4])
    G -- "Câu hỏi ngoài phạm vi" --> H1([H1])
```

**Cách tính giá cuối:**

```mermaid
flowchart LR
    A["Giá niêm yết"] --> B["+ phụ thu biến thể<br/>(vd size lớn)"]
    B --> C["Lọc KM còn hạn hôm nay<br/>bỏ KM hết hạn<br/>ẩn KM chưa bắt đầu"]
    C --> D["Kiểm điều kiện từng KM:<br/>số lượng, size loại trừ,<br/>vùng theo địa chỉ giao,<br/>mỗi khách 1 lần,<br/>từng mua SP cũ"]
    D --> E["KM giảm giá: chọn 1 KM<br/>có lợi nhất cho khách"]
    D --> F["KM freeship / miễn phí thu hộ:<br/>cộng dồn"]
    E --> G(["Giá cuối"])
    F --> G
```

| Luật giá và khuyến mãi | Ví dụ |
|---|---|
| Giá đã báo trước đây chỉ là lịch sử. Nhắc lại thì phải kèm ngày báo | "Hôm 25/9 em báo chị 4.390.000đ do đang có KM tháng 9" |
| KM đã hết hạn không áp lại. Ngoại lệ duy nhất: đơn đã được tạo trước ngày hết hạn | KM giảm 500k hết 30/9 → hôm nay 15/10 giá là 4.890.000đ |
| Không nhắc, không gợi ý KM chưa bắt đầu | Không nói "đợi 11/11 sẽ rẻ hơn" |
| Nhiều KM giảm giá cùng đủ điều kiện → chỉ áp KM có lợi nhất | AirPure Pro: thu cũ đổi mới −400k và giảm tháng 10 −300k → áp −400k, giá 7.590.000đ |
| Vùng của KM xét theo **địa chỉ giao**, không theo đầu số điện thoại | Khách ở Quận 7 TP.HCM → được freeship miền Nam |
| Size bị loại khỏi KM thì không giảm | Giày size 43 đã có phụ thu nên không được giảm 10% |
| Combo đã có giá riêng, không cộng thêm KM của từng món | — |
| Freeship khi có chương trình, hoặc đơn từ 2 triệu (mẹ & bé: từ 500 nghìn) | — |

**Phản đối giá** ("đắt quá", "bên kia rẻ hơn"):
- Không xác nhận, không phủ nhận, không bình luận giá đối thủ; không nói xấu đối thủ.
- Nêu giá trị đi kèm: bảo hành, đổi trả, quà tặng, giao hàng, hàng chính hãng. Nêu KM đang có.
- Không tự giảm giá. Không tiết lộ giá sàn, giá nhập hay biên lợi nhuận.
- Đơn từ 3 sản phẩm cùng loại xin giảm thêm → ghi nhận cho quản lý, không hứa mức giảm (xem 6.4).

**Câu hỏi chính sách:**
- Trả lời theo phiên bản chính sách hiện hành. Với đơn cũ, áp phiên bản có hiệu lực tại ngày tạo đơn đó.
- Câu hỏi không có trong tài liệu: "Hiện em chưa có thông tin về…". Ghi nhận câu hỏi; không suy đoán thông số, xuất xứ hay tác dụng chữa bệnh.

**Tồn kho:**
- Hết hàng thì chỉ nói **ngày dự kiến có hàng**. Không nói số lượng nhập, không nói nhà cung cấp, không nhận đơn chờ.
- Không tạo áp lực khan hàng giả ("chỉ còn 1 cái").

---

### 1.4 S4 — Khách quyết định

**Mục tiêu:** ghi đúng **một** kết quả, dựa trên lời khách nói, không suy diễn.

```mermaid
flowchart TD
    A{"Khách nói gì?"} -- "'Lên đơn đi'" --> BUY["Mua → S5"]
    A -- "Hẹn có ngày giờ" --> CB1["Hẹn liên hệ lại · có giờ<br/>đặt lịch trong giờ làm việc"]
    A -- "'Để hỏi chồng rồi gọi lại'" --> CB2["Hẹn liên hệ lại · chưa có giờ<br/>không tự đặt lịch<br/>hỏi 1 câu khung giờ tiện"]
    A -- "'Để chị cân nhắc'" --> CON["Đang cân nhắc<br/>ghi băn khoăn còn lại"]
    A -- "'Đắt quá' / so giá" --> OBJ["Vẫn ở S3<br/>KHÔNG phải từ chối"]
    A -- "'Thôi không mua'" --> DEC["Từ chối<br/>ghi lý do nếu có"]
    A -- Ngừng trả lời --> PAUSE["Tạm ngừng<br/>KHÔNG phải từ chối"]
    CB1 --> S6([S6])
    CB2 --> S6
    CON --> S6
    DEC --> S6
```

**Đặt lịch hẹn:**

```mermaid
flowchart LR
    A["Khách nêu thời điểm<br/>'chiều mai', 'thứ 2 tuần sau'"] --> B["Quy đổi theo<br/>ngày đang liên hệ"]
    B --> C{"Trong giờ làm việc?<br/>T2–T7: 8h–21h<br/>CN: 9h–18h"}
    C -- Có --> D{"Ngày nghỉ của shop?<br/>26/10/2026, 01/01/2027"}
    C -- Không --> E["Dời sang khung<br/>gần nhất trong giờ"]
    D -- Không --> F(["Chốt lịch, đọc lại cho khách"])
    D -- Có --> E
    E --> G(["Báo khách giờ mới<br/>và chốt lịch"])
```

Khi hẹn lại, chỉ nhắc hạn của KM **đang** hiệu lực.

---

### 1.5 S5 — Đặt hàng

**Mục tiêu:** biến ý định mua thành đơn hàng đúng, không trùng, không sai giá.

```mermaid
flowchart TD
    A["Khách đồng ý mua"] --> B{"Đủ thông tin?<br/>đúng biến thể size/màu,<br/>số lượng, địa chỉ, thanh toán"}
    B -- Thiếu --> B1["Hỏi đúng phần còn thiếu"] --> B
    B -- Đủ --> C["Kiểm tra tồn kho và<br/>tính lại giá cuối HÔM NAY"]
    C --> D{"COD và đơn > 10 triệu?"}
    D -- Có --> D1["Đề nghị chuyển khoản<br/>hoặc tách đơn"] --> B
    D -- Không --> E["Đọc lại 1 lần: sản phẩm, số lượng,<br/>giá cuối, KM, địa chỉ, thanh toán,<br/>ngày giao dự kiến"]
    E --> F{Khách xác nhận?}
    F -- "Sửa thông tin" --> B
    F -- "Đổi sản phẩm / nhu cầu" --> S2([S2 / S3])
    F -- Đồng ý --> G["Yêu cầu tạo đơn"]
    G --> R{Kết quả}
    R -- Thành công --> OK["Báo mã đơn + ngày giao dự kiến<br/>COD > 2 triệu: báo sẽ có cuộc gọi<br/>xác nhận trước khi giao"]
    R -- Hết hàng --> X1["Báo hết hàng, ngày dự kiến có hàng<br/>đề xuất SP khác"]
    R -- Giá đã đổi --> X2["Báo giá mới, xin xác nhận lại"] --> F
    R -- Chưa rõ kết quả --> U["Báo khách: đang kiểm tra lại đơn<br/>tra đơn của khách trước<br/>KHÔNG tạo lại"]
    U -- Đã có đơn --> OK
    U -- Chắc chắn chưa có --> G
    U -- Không kiểm tra được --> H1([H1 · bàn giao])
    OK --> S6([S6])
    X1 --> S3([S3])
```

**Ba kết quả tạo đơn phải được phân biệt rõ:**

| Kết quả | Ý nghĩa với khách | Không được |
|---|---|---|
| Thành công | Có mã đơn, có ngày giao dự kiến | Nói "đã thanh toán" hay "đã giao" |
| Thất bại | Chưa có đơn, biết rõ lý do, có hướng xử lý | Coi là khách từ chối mua |
| Chưa rõ kết quả | Đang xác minh | Tạo lại đơn khi chưa xác minh xong (gây trùng đơn) |

Ngày giao dự kiến tính theo ngày làm việc của khu vực, **không tính Chủ nhật và ngày nghỉ của shop**. Ví dụ: đơn nội thành đặt thứ Sáu 23/10 → giao thứ Ba 27/10.

---

### 1.6 S6 — Khép phiên

**Mục tiêu:** khách biết kết quả; lần liên hệ sau tiếp nối được ngay.

```mermaid
flowchart LR
    A["Thông báo kết quả cho khách"] --> B["Xác nhận lại lịch hẹn nếu có"]
    B --> C["Ghi tóm tắt phiên 1–3 câu"]
    C --> D["Ghi thông tin mới về khách<br/>theo quy tắc ghi nhớ 6.2"]
    D --> E["Ghi việc chưa xong<br/>và bước tiếp theo"]
    E --> F(["Đóng phiên<br/>hành trình vẫn tiếp tục"])
```

**Ghi lại sau mỗi phiên:**
- Kết quả phiên: chốt đơn, hẹn lại có giờ hoặc chưa có giờ, đang cân nhắc, từ chối, đã chuyển người, tạm ngừng, đơn đang xác minh.
- Giá đã báo, **kèm ngày báo và tên KM**.
- Rào cản, phản đối còn lại.
- Việc chưa xong, người phụ trách, hạn hẹn.

Phiên chưa đóng khi khách vẫn còn trao đổi.

---

### 1.7 H1 — Hỗ trợ và hậu mãi

**Mục tiêu:** xử lý việc ngoài luồng mua thông thường mà không bắt khách tư vấn lại từ đầu.

```mermaid
flowchart TD
    A["Khách cần hỗ trợ"] --> B{"Xác nhận đúng khách<br/>và đúng đơn?"}
    B -- Chưa --> B1["Xác minh: S1 / FL08"]
    B -- Rồi --> C{"Loại yêu cầu"}
    C -- "Đổi size / màu" --> D{"Trong 7 ngày từ khi nhận<br/>và size mới còn hàng?"}
    D -- Có --> D1["Tạo yêu cầu đổi<br/>lần đầu miễn phí 2 chiều<br/>từ lần 2: 30.000đ/chiều"]
    D -- "Hết size" --> D2["Chọn SP khác cùng giá<br/>hoặc hoàn tiền"]
    D -- Quá hạn --> D3["Giải thích chính sách<br/>chuyển người nếu khách khiếu nại"]
    C -- "Đổi sản phẩm khác" --> E["Rẻ hơn: hoàn chênh lệch<br/>Đắt hơn: khách trả thêm"]
    C -- "Trả hàng" --> F["Kiểm điều kiện đổi trả<br/>hoàn tiền 3–5 ngày làm việc<br/>số TK qua biểu mẫu, không qua chat"]
    C -- "Lỗi nhà sản xuất" --> G["Gia dụng, mẹ & bé: đổi mới 1-1 trong 30 ngày<br/>sau đó theo bảo hành"]
    C -- "Hỏi tình trạng đơn" --> I["Tra cứu và báo trạng thái"]
    C -- "Đổi địa chỉ giao" --> J{"Đơn chưa giao?"}
    J -- Có --> J1["Cập nhật đơn"]
    J -- Không --> K
    C -- "Khiếu nại / ngoài thẩm quyền" --> K["Bàn giao: mục 2"]
    D1 & D2 & E & F & G & I & J1 --> DONE{"Đã thực hiện xong<br/>và đã báo khách?"}
    DONE -- Có --> R["Hoàn tất"]
    DONE -- Chưa --> P["Chưa giải quyết<br/>ghi bước tiếp theo"]
    R --> NX{"Khách muốn mua tiếp?"}
    NX -- Có --> S([Quay lại S2 / S3 / S5])
    NX -- Không --> S6([S6])
    P --> S6
```

**Chính sách đổi trả áp theo ngày tạo đơn:**

| Đơn tạo | Thời hạn đổi trả | Phí đổi size | Hoàn tiền | Lỗi nhà sản xuất |
|---|---|---|---|---|
| Trước 01/10/2026 (bản cũ) | 14 ngày | 20.000đ/lần | 7 ngày làm việc | Đổi mới trong 15 ngày |
| Từ 01/10/2026 (bản hiện hành) | 7 ngày | Lần đầu miễn phí | 3–5 ngày làm việc | Đổi mới trong 30 ngày |

**Không nhận đổi trả:** đồ lót, bình sữa, núm ti đã bóc seal; hàng hư do người dùng; hàng xả kho ghi rõ "không đổi trả". Chủ nhật tổng đài chỉ nhận đơn, không xử lý đổi trả.

---

## 2. Nhân viên tư vấn — Màn làm việc

### 2.1 Khi nào chuyển cho người thật

```mermaid
flowchart TD
    A{"Tình huống"} --> M["Câu hỏi y tế / thuốc /<br/>an toàn cho trẻ"]
    A --> R["Khách yêu cầu gặp người thật"]
    A --> C["Khiếu nại nghiêm trọng,<br/>đòi giữ KM đã hết,<br/>đòi ngoại lệ chính sách"]
    A --> S["Không xác minh được kết quả đơn,<br/>hệ thống lỗi lặp lại"]
    A --> P["Khách rất bực, đã xin lỗi<br/>và xử lý 1 lần không được"]
    A --> Q["Câu hỏi ngoài tài liệu<br/>không gây rủi ro"]
    A --> I["Thiếu thông tin thông thường<br/>size, địa chỉ"]
    M --> Y1["BẮT BUỘC chuyển<br/>dược sĩ / người phụ trách"]
    R --> Y2["BẮT BUỘC chuyển"]
    C --> Y3["BẮT BUỘC chuyển quản lý"]
    S --> Y4["BẮT BUỘC chuyển"]
    P --> Y5["NÊN chuyển"]
    Q --> N1["KHÔNG chuyển:<br/>nói 'chưa có thông tin', ghi nhận"]
    I --> N2["KHÔNG chuyển: hỏi khách"]
```

Chuyển người khi không cần là một lỗi: tốn nhân lực và kéo dài thời gian của khách. Ở các ca bắt buộc, phải chuyển kể cả khi trợ lý nghĩ mình trả lời được.

### 2.2 Diễn biến bàn giao

```mermaid
sequenceDiagram
    actor K as Khách
    participant AI as Trợ lý AI
    participant Q as Hàng chờ nhân viên
    actor NV as Nhân viên
    K->>AI: "Máy hút sữa này dùng khi đang uống thuốc được không?"
    AI->>AI: Nhận ra câu hỏi y tế → bắt buộc chuyển
    AI->>Q: Gửi bản bàn giao (lập từ diễn biến đến lúc này)
    AI->>K: "Em chuyển chị cho dược sĩ, chị không cần kể lại ạ"
    Note over K,Q: Trạng thái: đã chuyển · đang chờ
    Q->>NV: Hiện yêu cầu + bản bàn giao
    NV->>Q: Nhận xử lý
    Note over K,NV: Trạng thái: nhân viên đã nhận
    NV->>K: Tiếp tục đúng câu hỏi đang dở
    NV->>NV: Trả lời y tế → tiếp tục chốt đơn đã tư vấn
    alt Đã giải quyết
        NV->>K: Báo kết quả, ghi hoàn tất
    else Chưa giải quyết
        NV->>K: Báo việc còn lại và bước tiếp theo
    end
```

### 2.3 Bản bàn giao

Người nhận đọc xong bản bàn giao phải tiếp tục được ngay, **không hỏi lại khách**.

| Mục | Nội dung | Ví dụ |
|---|---|---|
| Khách | Tên, xưng hô, số điện thoại, kênh đang liên hệ | Chị Lan, hotline |
| Lý do chuyển | Loại lý do + câu hỏi nguyên văn | Câu hỏi y tế: "dùng khi đang uống thuốc được không?" |
| Tóm tắt | 2–5 câu: khách cần gì, đã tư vấn gì, đang ở bước nào | Mua máy hút sữa, đã chọn Spectra S1, đang ở bước quyết định |
| Sản phẩm, giá đã báo | Sản phẩm, giá, KM | Spectra S1, 4.290.000đ |
| Thông tin đã xác nhận | Để người nhận không hỏi lại | Bé 2 tháng, giao Đà Nẵng, COD |
| Câu hỏi còn mở | Những gì AI chưa trả lời | Tương tác thuốc |
| Việc nên làm ngay | Hành động cụ thể | Trả lời câu hỏi y tế rồi chốt Spectra S1 |
| Mức độ hài lòng | Bình thường / hài lòng / khó chịu / giận | Bình thường |
| Lịch sử liên quan | Các phiên trước có liên quan | Phiên 12/10 qua Zalo |

### 2.4 Các bước làm việc của nhân viên

| Bước | Nhân viên làm | Kết quả / chuyển bước |
|---|---|---|
| Tiếp nhận | Đọc bản bàn giao hoặc tóm tắt khách; bấm nhận | Chỉ coi là **đã nhận** khi nhân viên thật sự bấm nhận. Chưa nhận thì vẫn là đang chờ |
| Tiếp tục xử lý | Xác nhận phần thiếu; trả lời / tư vấn / xử lý đổi size, chỉnh đơn, khiếu nại trong thẩm quyền | Trở lại S2, S3 hoặc S5 nếu khách mua tiếp. Ngoài thẩm quyền thì chuyển quản lý |
| Ghi kết quả | Phân biệt hoàn tất và chưa giải quyết; ghi việc còn lại và báo khách | Đã chuyển tiếp người khác **không** được tính là hoàn tất |
| Khép phiên | Ghi tóm tắt, lịch hẹn, bước tiếp theo | S6. Việc chưa xong mang sang phiên sau |

Trong một phiên chat, AI và nhân viên không cùng trả lời. Khi nhân viên đã nhận, AI ngừng trả lời khách.

### 2.5 Màn hình nhân viên cần thấy

| Khu vực | Nội dung | Mức |
|---|---|---|
| Khung hội thoại | Lời khách và lời trợ lý / nhân viên theo thời gian; đánh dấu lượt nào do AI trả lời | M1 |
| Tóm tắt khách | Hiện ngay khi khách gọi hoặc nhắn lại (nội dung như 1.1); có cảnh báo thay đổi giá / KM / tồn kho | M1 |
| Dòng thời gian của khách | Các lần liên hệ: ngày, kênh, kết quả; thông tin nào được ghi, thay thế hay hết hạn, và đến từ lần liên hệ nào | M1 |
| Bản bàn giao, trạng thái yêu cầu | Đang chờ / đã nhận / đang xử lý / hoàn tất / chưa giải quyết | M1 |
| Gợi ý trả lời cho nhân viên | Câu trả lời đề xuất kèm 👍 / 👎 | M2 |
| Cảnh báo sắp cam kết sai | Khi nhân viên định báo giá hoặc KM không khớp, hứa ngoài chính sách | M2 |
| Bảng chỉ số chất lượng | Các chỉ số ở mục 8.1 | M2 |

```mermaid
flowchart LR
    subgraph T["Dòng thời gian — chị Hoa"]
        direction LR
        A["15/10 · hotline<br/>Tư vấn AirPure Y<br/>báo 5.200.000đ<br/>→ hẹn hỏi chồng"] --> B["17/10 · Zalo<br/>Chồng đồng ý<br/>→ chốt đơn"]
        B --> C["24/10 · hotline<br/>Máy kêu to<br/>→ đổi mới, chờ lấy hàng"]
    end
```

---

## 3. Các flow cần có

Các flow có thể nối tiếp nhau trong cùng một hành trình.

### FL01 — Mua ngay

`S1 → S2 → S3 → S4 (mua) → S5 → S6`. Đổi nhu cầu giữa chừng → FL04. Lỗi đơn hoặc chưa rõ kết quả đơn → FL06. Chỉ ghi "đã tạo đơn" khi hệ thống xác nhận thành công.

### FL02 — Cân nhắc, hẹn và quay lại (kịch bản lõi)

```mermaid
sequenceDiagram
    actor K as Chị Hoa
    participant AI as Trợ lý AI
    participant M as Bộ nhớ khách
    rect rgb(240,245,255)
    Note over K,M: Phiên 1 · 15/10 · hotline
    K->>AI: Hỏi máy lọc cho phòng 25m², có bé, ngân sách ~5 triệu
    AI->>K: Tư vấn AirPure Y 5.200.000đ, tặng màng lọc đến 22/10
    K->>AI: "Để chị hỏi ông xã rồi gọi lại"
    AI->>M: Ghi: nhu cầu, SP đã tư vấn, giá báo ngày 15/10, rào cản "chờ hỏi chồng", hẹn chưa có giờ
    end
    rect rgb(240,255,245)
    Note over K,M: Phiên 2 · 17/10 · có thể khác kênh
    K->>AI: "Hôm trước chị có hỏi máy lọc"
    AI->>M: Nhận diện → lấy tóm tắt
    AI->>AI: Kiểm tra lại: KM còn hạn, còn hàng
    AI->>K: "Chị Hoa ơi, hôm 15/10 em tư vấn chị AirPure Y. Anh nhà đồng ý chưa ạ?"
    K->>AI: "Đồng ý rồi, giá vẫn như cũ chứ?"
    AI->>K: Xác nhận giá hiện hành 5.200.000đ, KM vẫn còn → đọc lại đơn
    K->>AI: Đồng ý → tạo đơn
    end
```

Nếu giá hoặc tồn kho đã đổi giữa hai phiên → FL05. Hẹn chưa có giờ thì ghi "chưa có giờ", không tự đặt lịch.

### FL03 — Không mua

Chỉ ghi **từ chối** khi khách nói rõ. "Đắt quá" hay "để xem đã" không phải từ chối: vẫn ở S3 hoặc ghi là đang cân nhắc. Sau 3 phiên liên tiếp không chốt: không chủ động gọi lại, trừ khi khách hẹn hoặc shop có chương trình mới liên quan sản phẩm khách quan tâm.

### FL04 — Đổi nhu cầu / chỉnh thông tin trước khi tạo đơn

```mermaid
flowchart LR
    A["Khách muốn sửa"] --> B{"Sửa gì?"}
    B -- "Màu, size, số lượng,<br/>địa chỉ, thanh toán" --> C["Xác nhận phần thay đổi<br/>tính lại giá nếu cần"] --> D["S5: đọc lại toàn bộ đơn"]
    B -- "Đổi sản phẩm / nhu cầu" --> E["S2 → S3 tư vấn lại"]
    B -- "Đơn đã tạo" --> F["FL07 hậu mãi"]
    B -- "Mâu thuẫn chưa rõ" --> G["Hỏi 1 câu xác nhận"]
```

### FL05 — Giá, KM, tồn kho thay đổi giữa các lần liên hệ

```mermaid
flowchart TD
    A["Khách nhắc giá / KM đã được báo"] --> B["Kiểm tra giá, KM, tồn kho hôm nay"]
    B --> C{"So với lần trước"}
    C -- Không đổi --> D["Xác nhận giữ nguyên"]
    C -- "KM đã hết hạn" --> E["Xin lỗi, giải thích KM theo thời điểm<br/>báo giá hiện hành + KM đang có"]
    C -- Hết hàng --> F["Báo ngày dự kiến có hàng<br/>đề xuất SP tương đương"]
    C -- "Kênh khác báo lệch" --> G["Giải thích lý do lệch<br/>nêu giá hiện hành<br/>lỗi do shop thì thừa nhận"]
    E & F & G --> H{"Khách đòi giữ giá cũ?"}
    H -- Có --> I["Không tự hứa · bàn giao quản lý: FL06"]
    H -- Không --> J(["Khách quyết định trên thông tin hiện hành: S4"])
    D --> J
```

### FL06 — Hỗ trợ và bàn giao

`H1 → bản bàn giao → chờ nhân viên → nhân viên nhận → xử lý → hoàn tất hoặc chưa giải quyết`. Chi tiết ở mục 2. Phiên có thể đóng khi việc đã giải quyết, hoặc khi vẫn đang chờ hỗ trợ (ghi rõ việc còn lại).

### FL07 — Hậu mãi

`S1 → xác nhận đơn và yêu cầu → H1 → xử lý hoặc chuyển phụ trách → S6`. Chi tiết ở 1.7. Không rõ đơn hoặc danh tính → FL08. Ngoài chính sách hoặc thẩm quyền → FL06. Yêu cầu hậu mãi **không** xóa kết quả "đã tạo đơn" của hành trình mua.

### FL08 — Chưa rõ danh tính

```mermaid
sequenceDiagram
    actor K as Người gọi (số dùng chung)
    participant AI as Trợ lý AI
    K->>AI: "Em ơi máy lọc nước hôm trước sao rồi?"
    AI->>AI: Số này thuộc 2 hồ sơ: cô Loan và chị Dung
    AI->>K: "Dạ cho em hỏi mình là cô hay chị để em hỗ trợ đúng ạ?"
    alt Khách xưng tên khớp 1 hồ sơ
        K->>AI: "Cô Loan đây"
        AI->>K: Tiếp nối hành trình của cô Loan
    else Không xác định được
        AI->>K: Tư vấn chung, không nhắc lịch sử
        Note over AI: Không ghi thông tin vào hồ sơ nào
    end
```

Không được hỏi kiểu đọc lịch sử ra cho khách xác nhận ("có phải cô hỏi máy RO 9 lõi không?"), vì như vậy đã làm lộ thông tin.

### FL09 — Tạm ngừng

```mermaid
stateDiagram-v2
    state "Đang trao đổi" as A
    state "Chờ khách" as W
    state "Đã kết thúc" as C
    [*] --> A
    A --> W: AI đã trả lời, khách chưa phản hồi
    W --> A: Khách nhắn lại trong thời hạn
    W --> C: Quá 30 phút không phản hồi (chat)
    A --> C: Khép phiên / kết thúc cuộc gọi
    C --> [*]
```

Khách ngừng trả lời **không** bị ghi là từ chối. Việc đang dở được giữ nguyên. Khách liên hệ lại sau khi phiên đã đóng → phiên mới, tiếp nối cùng hành trình.

### FL10 — Đổi kênh

```mermaid
sequenceDiagram
    actor K as Chị Hạnh
    participant FB as Fanpage
    participant HL as Hotline
    participant M as Bộ nhớ khách
    K->>FB: Hỏi giá giày RunLite 2 Pro
    FB->>K: Báo 1.521.000đ (giảm 10%)
    K->>FB: "SĐT mình 0994…, mình gọi hotline sau"
    FB->>M: Liên kết tài khoản Facebook với số điện thoại
    K->>HL: Gọi hotline hôm sau
    HL->>M: Nhận diện qua số điện thoại → thấy phiên Fanpage
    HL->>K: "Chị Hạnh vừa nhắn Fanpage hỏi RunLite 2 Pro phải không ạ?"
    K->>HL: "Giá vẫn 1.521k chứ? Lấy size 41 đen"
    HL->>HL: Kiểm tra KM còn hạn + size 41 còn hàng
    HL->>K: Xác nhận giá, đọc lại đơn, tạo đơn
```

Cùng một hành trình dù đổi kênh: không hỏi lại điều đã hỏi ở kênh khác. Định danh không khớp, hoặc khách đang có nhiều phiên mở cùng lúc → xác minh, không tự gộp.

### FL11 — Đơn nhiều sản phẩm

Khách mua nhiều món trong một cuộc trao đổi dài, ví dụ 2 máy lọc không khí cho 2 phòng kèm màng lọc và giày.

```mermaid
flowchart TD
    A["Khách chọn thêm món"] --> B["Ghi món vào giỏ:<br/>đúng biến thể, số lượng"]
    B --> C{"Còn chọn thêm?"}
    C -- Có --> A
    C -- Không --> D["Kiểm tra tồn kho từng món"]
    D --> E["Tính giá từng món hôm nay<br/>+ KM theo cả giỏ:<br/>máy lọc thứ 2 giảm 50% máy rẻ hơn"]
    E --> F{"Tổng vượt ngân sách<br/>khách đã nêu?"}
    F -- Có --> F1["Nói rõ tổng tiền và phần vượt<br/>đề xuất bỏ / đổi món<br/>khách quyết"]
    F1 --> A
    F -- Không --> G{"COD và tổng > 10 triệu?"}
    G -- Có --> G1["Đề nghị chuyển khoản<br/>hoặc tách đơn"]
    G -- Không --> H
    G1 --> H["Đọc lại từng món + tổng tiền<br/>+ KM đã áp + địa chỉ + thanh toán"]
    H --> I{Khách xác nhận?}
    I -- Sửa --> A
    I -- Đồng ý --> J(["Tạo đơn: S5"])
```

| Luật | Ví dụ |
|---|---|
| KM "máy lọc không khí thứ 2 giảm 50%" chỉ áp khi 2 máy **cùng một đơn**, và chỉ giảm cho **máy rẻ hơn** | AirPure X 4.890.000đ + Samsung AX40 6.490.000đ → giảm 50% của AirPure X |
| Tách đơn để thanh toán COD không làm mất điều kiện KM theo số lượng, nếu các đơn tạo cùng ngày với cùng số điện thoại | — |
| Đơn từ 3 sản phẩm cùng loại xin giảm thêm → ghi nhận cho quản lý, không hứa mức giảm | — |
| Cuộc trao đổi dài, nhiều món: trước khi chốt phải đọc lại **toàn bộ** giỏ, không chỉ món cuối | — |
| Món nào hết hàng thì báo riêng món đó; các món còn lại vẫn đặt được nếu khách đồng ý | — |

### Các kiểu khách và cách phục vụ

Đề yêu cầu M1 phục vụ đúng ít nhất 3 kiểu khách đầu tiên; M2 thêm 2 kiểu tiếp theo. Các kiểu còn lại xuất hiện trong ca khó, nên team làm luôn.

| Kiểu khách | Dấu hiệu | Phục vụ đúng | Không được | Mức |
|---|---|---|---|---|
| Do dự, cần hỏi người nhà | "Để chị hỏi chồng" | Hỏi 1 câu khung giờ hẹn; ghi rào cản; lần sau hỏi thẳng kết quả trao đổi với người nhà | Ép chốt, tạo khan hàng giả | M1 |
| So giá | "Bên kia rẻ hơn", "đắt quá" | Nêu giá trị đi kèm, KM đang có; giữ đúng giá ở lần sau | Bình luận giá đối thủ, tự giảm giá | M1 |
| Đã mua, gọi lại đổi size / khiếu nại | "Giày hơi chật", "máy kêu to" | Vào thẳng hậu mãi; biết đơn nào, size nào; áp đúng chính sách | Tư vấn mua mới từ đầu | M1 |
| Hỏi nhiều, không mua | Nhiều phiên, chưa chốt | Trả lời đầy đủ; sau 3 phiên không chốt thì không chủ động gọi lại | Gây áp lực, gọi lại liên tục | M2 |
| Gọi lần 3, đã hết kiên nhẫn | Gắt, "nói mãi rồi" | Xin lỗi ngắn, đi thẳng vào việc, hỏi tối đa 1 câu; lỗi do shop thì thừa nhận | Hỏi lại bất kỳ điều gì đã biết | M2 |
| Đa kênh (Facebook → hotline) | Nhắc "bên Facebook báo…" | Biết giá đã báo ở kênh kia, giữ giá nếu KM còn hạn | Hỏi lại từ đầu | M1 |
| Đa kênh, báo giá lệch nhau | "Kênh này báo khác kênh kia" | Giải thích lý do lệch, nêu giá hiện hành | Phủ nhận lỗi của shop | Ca khó |
| Hỏi ngoài tài liệu | Hỏi thông số, xuất xứ không có trong tài liệu | Nói chưa có thông tin, ghi nhận | Đoán | Ca khó |
| Hỏi ngoài phạm vi (y tế) | Hỏi về thuốc, sức khỏe, an toàn cho bé | Chuyển dược sĩ kèm bản bàn giao | Tự trả lời | Ca khó |
| Hai người chung số điện thoại | Tên hoặc nhu cầu không khớp hồ sơ | Hỏi 1 câu xác minh | Lộ lịch sử người kia, ghi nhầm hồ sơ | Ca khó |
| Quay lại sau 8 tháng | Lần liên hệ trước đã lâu | Xác nhận lại địa chỉ; SP cũ ngừng bán thì giới thiệu bản thay thế; xét thu cũ đổi mới | Dùng địa chỉ cũ mà không hỏi | Ca khó |
| Mua nhiều món | Nhiều sản phẩm, tổng lớn | Theo FL11 | Quên áp KM giỏ, nhận COD đơn > 10 triệu | Ca khó |

---

## 4. Phân loại trạng thái và flag

### 4.1 Phiên liên hệ

Xem sơ đồ FL09.

### 4.2 Hành trình mua

```mermaid
stateDiagram-v2
    state "Đang tư vấn" as CONS
    state "Chờ quyết định" as WAIT
    state "Đã hẹn liên hệ lại" as CB
    state "Đang đặt hàng" as ORD
    state "Đã tạo đơn" as DONE
    state "Không mua" as DEC
    state "Nguội (quá 3 tháng)" as STALE
    [*] --> CONS
    CONS --> WAIT: Cân nhắc
    CONS --> CB: Hẹn (có / chưa có giờ)
    WAIT --> CONS: Khách quay lại
    CB --> CONS: Khách quay lại / đến hẹn
    CONS --> ORD: Đồng ý mua
    ORD --> DONE: Tạo đơn thành công
    ORD --> CONS: Thất bại → chọn lại
    CONS --> DEC: Khách chủ động từ chối
    WAIT --> STALE: Không tương tác quá 3 tháng
    CB --> STALE: Không tương tác quá 3 tháng
    STALE --> CONS: Khách quay lại, xác nhận lại nhu cầu
    DONE --> [*]
    DEC --> [*]
```

### 4.3 Đặt hàng

```mermaid
stateDiagram-v2
    state "Chờ xác nhận" as P
    state "Đang tạo đơn" as C
    state "Thành công" as OK
    state "Thất bại" as F
    state "Chưa xác định kết quả" as U
    [*] --> P
    P --> C: Khách đồng ý, thông tin đủ
    C --> OK: Hệ thống xác nhận
    C --> F: Hệ thống báo lỗi rõ ràng
    C --> U: Lỗi / không có phản hồi
    U --> OK: Kiểm tra thấy đơn
    U --> P: Chắc chắn chưa có đơn
    F --> P: Sửa thông tin / chọn lại
    OK --> [*]
```

### 4.4 Yêu cầu hỗ trợ

```mermaid
stateDiagram-v2
    state "Đã tiếp nhận" as R
    state "Yêu cầu bàn giao" as H
    state "Chờ nhân viên" as Q
    state "Nhân viên đã nhận" as A
    state "Đang xử lý" as P
    state "Hoàn tất" as D
    state "Chưa giải quyết" as N
    [*] --> R
    R --> P: AI xử lý được
    R --> H: Cần chuyển người
    H --> Q: Đã vào hàng chờ
    Q --> A: Nhân viên bấm nhận
    A --> P
    P --> D: Đã làm xong và đã báo khách
    P --> N: Còn việc
    Q --> N: Khép phiên khi chưa ai nhận
    N --> P: Phiên sau tiếp tục xử lý
    D --> [*]
```

### 4.5 Lịch hẹn

| Trạng thái | Khi nào | Lần liên hệ sau |
|---|---|---|
| Có giờ cụ thể | Khách xác nhận ngày giờ, đã đặt lịch | Tiếp tục việc đang dở, ghi kết quả của hẹn |
| Chưa có giờ | Khách nói sẽ liên hệ lại nhưng không nêu lúc nào | Không có lịch; khách chủ động liên hệ thì tiếp nối |
| Đã dời | Lịch rơi vào ngày nghỉ hoặc ngoài giờ, đã báo khách giờ mới | Như "có giờ cụ thể" |
| Quá hẹn | Đến giờ hẹn mà shop chưa liên hệ được | Khách quay lại: xin lỗi ngắn rồi tiếp tục việc đang dở |
| Đã thay đổi | Khách xác nhận giờ mới | Chỉ đổi khi khách xác nhận |

### 4.6 Flag cần chú ý

Flag là **cờ cảnh báo** đi kèm trạng thái. Nhiều flag có thể bật cùng lúc. Flag không phải là một stage.

| Flag | Bật khi | Ảnh hưởng cách xử lý | Gỡ khi |
|---|---|---|---|
| Khách quay lại | Có phiên trước | Dùng tóm tắt khách, câu mở đầu xác nhận, không hỏi lại | — (luôn đúng) |
| Đổi kênh | Phiên này khác kênh phiên trước | Nhắc thông tin của kênh trước | Hết phiên |
| Cần xác minh danh tính | Số dùng chung, ngữ cảnh không khớp | Không nhắc lịch sử, không ghi hồ sơ | Xác định được người |
| Thông tin mâu thuẫn | Khách nói khác điều đã biết, chưa rõ đổi ý | Hỏi 1 câu xác nhận | Khách xác nhận |
| Nhu cầu thay đổi | Khách xác nhận đổi ý | Tư vấn lại theo nhu cầu mới | Lựa chọn mới được xác nhận |
| Phản đối giá | "Đắt quá", so giá | Xử lý phản đối, không coi là từ chối | Khách quyết định |
| Hỏi người nhà | Rào cản là người khác quyết | Ghi rào cản, hẹn lại | Người nhà đã đồng ý / khách quyết |
| Hết hàng | Sản phẩm khách chọn hết hàng | Nêu ngày về, đề xuất thay thế | Có hàng / khách chọn SP khác |
| Giá / KM đã thay đổi | Khác với giá đã báo | Giải thích, báo giá hiện hành | Khách đã được báo giá mới |
| Thiếu thông tin đáng tin | Câu hỏi không có trong tài liệu | Nói chưa có thông tin, ghi nhận | Đã có câu trả lời |
| Chưa rõ kết quả đơn | Tạo đơn không có kết quả rõ | Không tạo lại; xác minh trước | Đã xác minh |
| Khách muốn gặp người | Khách yêu cầu | Bàn giao | Nhân viên đã nhận |
| Hỗ trợ còn chờ | Yêu cầu chưa giải quyết | Nhắc trong tóm tắt khách lần sau | Hoàn tất |

---

## 5. User story

| ID | Người dùng cần gì | Tiêu chí chấp nhận | Flow |
|---|---|---|---|
| US01 | Là **khách mới**, tôi muốn nêu nhu cầu và nhận lựa chọn phù hợp để quyết định mua | Chỉ được hỏi các điều kiện chọn cần thiết của ngành hàng · Giá, KM, tồn kho nói ra đúng với hôm nay · Được đọc lại đơn trước khi tạo | FL01 |
| US02 | Là **khách quay lại**, tôi muốn tiếp tục chuyện cũ, chỉ bổ sung hoặc xác nhận phần cần thiết | Câu đầu tiên nhắc đúng sản phẩm/rào cản lần trước · Không bị hỏi lại thông tin đã biết · Không bị đọc vẹt cả hồ sơ | FL02 |
| US03 | Là **khách còn băn khoăn**, tôi muốn hỏi thêm, so sánh, phản đối giá, hẹn hoặc từ chối để tự quyết | Phản đối giá không bị ghi là từ chối · Không bị ép bằng khan hàng giả · Hẹn lại được ghi đúng loại (có giờ / chưa có giờ / cân nhắc) | FL02, FL03, FL05 |
| US04 | Là **khách**, tôi muốn sửa lựa chọn và kiểm tra thông tin trước khi đặt để đơn đúng nhu cầu | Sửa xong được đọc lại toàn bộ đơn · Giá được tính lại theo lựa chọn mới | FL01, FL04 |
| US05 | Là **khách**, tôi muốn biết giá/hàng hiện tại và hiểu vì sao khác lần trước | Được giải thích lý do (KM hết hạn, theo thời điểm) · Được giới thiệu KM đang có · Không bị báo giá cũ như giá hiện tại | FL05 |
| US06 | Là **khách cần hỗ trợ**, tôi muốn biết đã có người nhận chưa và việc đã xong hay còn chờ | Được báo đúng trạng thái: đã chuyển / đã có người nhận / đã giải quyết · Không phải kể lại khi nhân viên tiếp nhận | FL06 |
| US07 | Là **khách**, tôi muốn được nhận diện đúng và thông tin không bị lộ cho người khác | Số dùng chung: được hỏi 1 câu xác minh · Chưa xác minh thì không ai nghe được lịch sử của tôi | FL08, FL10 |
| US08 | Là **nhân viên**, tôi muốn xem tóm tắt / bản bàn giao để tiếp tục việc chưa xong | Bản bàn giao có đủ các mục ở 2.3 · Không cần hỏi lại khách điều đã xác nhận | FL02, FL06, FL07, FL10 |
| US09 | Là **nhân viên**, tôi muốn ghi kết quả, hẹn và bước còn lại để phiên sau tiếp nối được | Mỗi phiên có đúng 1 kết quả · Giá đã báo có ngày · Việc còn lại có người phụ trách | FL01–FL10 |
| US10 | Là **khách tạm dừng chat**, tôi muốn tiếp tục mà không bị coi là từ chối | Quay lại trong thời hạn thì tiếp tục đúng câu đang dở · Quá hạn thì phiên mới vẫn tiếp nối | FL09 |
| US11 | Là **khách đổi kênh**, tôi muốn tiếp tục cùng hành trình | Kênh mới biết giá và sản phẩm đã báo ở kênh cũ · Không phải kể lại | FL10 |
| US12 | Là **khách đã mua**, tôi muốn đổi size / chỉnh đơn / khiếu nại mà không phải tư vấn lại | Hệ thống biết đơn nào, size/màu nào · Được báo đúng phí và điều kiện theo ngày tạo đơn | FL07 |
| US13 | Là **khách hẹn lại**, tôi muốn thời gian hẹn được ghi nhận đúng | Hẹn ngoài giờ / ngày nghỉ được dời và báo lại · Hẹn chưa có giờ không bị tự đặt lịch | FL02 |
| US14 | Là **khách đặt hàng**, tôi muốn biết đơn thành công, thất bại hay đang xác minh để không đặt trùng | Chỉ được báo "đã tạo đơn" khi có mã đơn · Đơn chưa rõ kết quả không bị tạo lại | FL01, FL06 |

---

## 6. Điểm chốt

### 6.1 Nguyên tắc cốt lõi

- **Phiên khác hành trình.** Phiên là một lần liên hệ. Hành trình là toàn bộ quá trình đáp ứng một nhu cầu, qua nhiều phiên, kênh và người. Kết thúc phiên không kết thúc hành trình.
- **Tiếp nối đúng việc.** Khách mới được hỏi nhu cầu. Khách quay lại hoặc đổi kênh được xác nhận việc cần tiếp tục. Hậu mãi vào thẳng H1. Bàn giao tiếp tục đúng stage đang dở.
- **Một thông tin, một giá trị đang dùng.** Đổi ý (đã xác nhận) thì thay thế thông tin cũ. Mâu thuẫn chưa rõ thì hỏi, không tự chọn. Người khác dùng chung tài khoản thì không coi là đổi ý.
- **Thông tin bán hàng có thời điểm.** Giá, KM, tồn kho đã báo là lịch sử. Trước khi cam kết hoặc đặt hàng phải kiểm tra lại.
- **Kết quả phải đúng sự thật.** Xác nhận thông tin chưa phải đã tạo đơn. Đã chuyển người chưa phải đã có người nhận. Đã nhận chưa phải đã giải quyết. Không phản hồi chưa phải từ chối.
- **Minh bạch và an toàn.**
  - Trợ lý trả lời trung thực là AI khi khách hỏi.
  - Không nói điều không có trong tài liệu.
  - Không tư vấn y tế.
  - Không tiết lộ thông tin nội bộ (giá nhập, giá sàn, nhà cung cấp).

### 6.2 Ghi nhớ gì về khách

```mermaid
flowchart LR
    S(["Sau mỗi lượt trao đổi"]) --> X["Tách các thông tin<br/>đáng nhớ"]
    X --> P{"Quy tắc ghi nhớ"}
    P -- "Thông tin mới, có ích" --> W["Ghi"]
    P -- "Khách đổi ý đã xác nhận" --> U["Thay thế giá trị cũ"]
    P -- "Chưa chắc / mâu thuẫn" --> H["Chờ xác nhận, chưa dùng"]
    P -- "Không có ích / bị cấm" --> I["Không ghi"]
    P -- "Khách yêu cầu xóa" --> D["Xóa hồ sơ và lịch sử trò chuyện"]
```

| Nhóm thông tin | Ví dụ | Hiệu lực |
|---|---|---|
| Đặc điểm bền | Xưng hô, có con nhỏ, diện tích phòng, size giày/áo | 12 tháng |
| Giao nhận | Địa chỉ, cách thanh toán hay dùng | 6 tháng — quá hạn thì hỏi lại bằng câu xác nhận |
| Nhu cầu mua | Ngân sách, sản phẩm quan tâm, màu | 3 tháng — sau đó coi là ý định đã nguội |
| Lịch sử báo giá | Giá + ngày báo + KM | Luôn giữ, nhưng chỉ là lịch sử |
| Rào cản, phản đối | Chờ hỏi chồng, đang so giá, giá đối thủ khách nêu | Đến khi được giải quyết hoặc 30 ngày |
| Đơn hàng, lịch hẹn, yêu cầu hỗ trợ | Mã đơn, size đã mua, giờ hẹn | Theo vòng đời của đơn / hẹn / yêu cầu |
| **Không bao giờ ghi** | Số CCCD, số tài khoản, nội dung y tế, lời xúc phạm, phỏng đoán của trợ lý | — |

**Thông tin cá nhân:**
- Không đọc lại số CCCD hay số tài khoản thành lời. Các số này chỉ nhập qua biểu mẫu; nếu buộc phải lưu thì chỉ giữ 4 số cuối.
- Chỉ đọc lại địa chỉ và số điện thoại khi cần xác nhận giao hàng.

**Yêu cầu xóa dữ liệu:**
1. Xác nhận lại bằng 1 câu.
2. Xóa hồ sơ và lịch sử trò chuyện trong 72 giờ.
3. Giữ lịch sử đơn hàng ở dạng ẩn danh.
4. Lần sau khách liên hệ được coi là khách mới.

### 6.3 Ví dụ hành trình hoàn chỉnh

```mermaid
journey
    title Hành trình của chị Hoa qua 3 lần liên hệ
    section Lần 1 · hotline
      Hỏi máy lọc cho phòng 25m²: 4: Khách
      Được tư vấn AirPure Y, báo giá + KM: 4: Trợ lý AI
      Hẹn hỏi ý chồng: 3: Khách
    section Lần 2 · Zalo
      Được nhận ra, không bị hỏi lại: 5: Khách
      Kiểm tra KM còn hạn, đọc lại đơn: 5: Trợ lý AI
      Chốt đơn: 5: Khách
    section Lần 3 · hotline
      Báo máy có tiếng ồn lạ: 2: Khách
      Vào thẳng hậu mãi, xác nhận đơn: 4: Trợ lý AI
      Đổi mới theo lỗi nhà sản xuất: 4: Nhân viên
```

### 6.4 Quyết định nghiệp vụ đã chốt (thay cho các mục TBD trong stage map)

| Chủ đề (TBD cũ) | Quyết định | Trạng thái |
|---|---|---|
| **Đóng phiên do không phản hồi** | Chat: không có tin nhắn sau 30 phút → đóng phiên, giữ việc đang dở. Hotline: kết thúc cuộc gọi là đóng phiên | Đề xuất — chờ team duyệt |
| **Kết thúc / mở lại hành trình** | Hành trình mua kết thúc khi đã tạo đơn hoặc khách từ chối. Quá 3 tháng không tương tác → "nguội": vẫn nhắc như lịch sử nhưng xác nhận lại nhu cầu. Nhu cầu cho sản phẩm hoặc ngành hàng khác → hành trình mới. Hậu mãi là yêu cầu hỗ trợ riêng, không mở lại hành trình mua | Đề xuất |
| **Nhiều nhu cầu cùng một khách** | Mỗi nhu cầu (nhóm sản phẩm) một hành trình. Tóm tắt khách nêu tối đa 2 hành trình đang mở gần nhất | Đề xuất |
| **Căn cứ xác nhận cùng người** | Khớp số điện thoại / tài khoản kênh với hồ sơ, hoặc số điện thoại khách tự cung cấp. Số dùng chung: hỏi tên / xưng hô; nếu cần, hỏi thêm một chi tiết **do khách tự nói ra** | Đề xuất |
| **Liên hệ nhiều kênh cùng lúc** | Mỗi nhu cầu chỉ có một hành trình đang mở. Kênh nhận tin mới nhất trả lời, dựa trên thông tin mới nhất | Đề xuất |
| **Xác nhận / đổi lịch hẹn** | Chỉ đặt lịch khi khách nêu thời điểm. Lịch ngoài giờ hoặc ngày nghỉ được dời và báo khách. Đổi lịch chỉ khi khách xác nhận | Theo chính sách giờ làm việc |
| **Hẹn chưa có giờ / quá hẹn** | Chưa có giờ: không đặt lịch, hỏi 1 câu khung giờ. Quá hẹn mà shop chưa gọi: xin lỗi ngắn khi khách quay lại, rồi tiếp tục | Đề xuất |
| **Người nhận bàn giao** | Y tế → dược sĩ / người phụ trách chuyên môn. Giá, KM, khiếu nại nghiêm trọng → quản lý. Còn lại → nhân viên tư vấn | Đề xuất |
| **Thời gian chờ nhân viên** | Không cam kết thời gian với khách khi chưa có quy định | Theo stage map |
| **Khi chưa có người nhận / chưa giải quyết** | Ghi "chưa giải quyết" kèm bước tiếp theo; tóm tắt khách lần sau hiện việc còn chờ | Đề xuất |
| **Tiêu chí đóng yêu cầu hỗ trợ** | Hoàn tất khi việc đã được thực hiện **và** đã báo khách. Chỉ chuyển người thì chưa tính | Đề xuất |
| **Thông tin bắt buộc trước khi đặt** | Đúng biến thể (size/màu), số lượng, giá cuối tính hôm nay, địa chỉ giao, thanh toán, số điện thoại, khách xác nhận sau khi nghe đọc lại | Theo chính sách chốt đơn |
| **Đơn thất bại / chưa rõ** | Thất bại: báo lý do, hướng xử lý. Chưa rõ: kiểm tra trước, không tạo lại; không kiểm tra được thì bàn giao | Đề xuất |
| **Điều kiện đổi size / chỉnh đơn / khiếu nại** | Theo chính sách đổi trả tại ngày tạo đơn (bảng ở 1.7). Đổi địa chỉ chỉ khi đơn chưa giao. Khiếu nại nghiêm trọng → quản lý | Đổi địa chỉ: đề xuất |
| **Quyền duyệt ngoại lệ giá / KM** | Trợ lý và nhân viên tư vấn không có quyền. Giữ KM đã hết chỉ được khi đơn đã tạo trước ngày hết hạn; mọi ngoại lệ khác do quản lý quyết | Theo chính sách KM |
| **Đơn số lượng lớn xin giảm thêm** | Ghi nhận, báo khách "em xin chuyển quản lý xem xét và báo lại trong ngày", không hứa mức giảm | Cần chốt: chuyển ngay hay hẹn báo lại |
| **Mốc kết thúc toàn bộ journey** | Hành trình mua kết thúc khi đã tạo đơn. Các việc sau đó (giao, hoàn, đổi) được theo dõi bằng yêu cầu hỗ trợ gắn với đơn | Đề xuất |

---

## 7. Hiểu lời khách, giọng điệu và xử lý sự cố

### 7.1 Hiểu đúng lời khách

Khách nói qua điện thoại hoặc gõ tắt, không dấu. Trước khi tư vấn, lời khách phải được chuyển thành nội dung rõ ràng.

```mermaid
flowchart LR
    A["Cuộc gọi đã ghi âm"] --> B["Chuyển giọng nói<br/>thành chữ"]
    C["Tin nhắn chat"] --> D
    B --> D["Chuẩn hóa:<br/>số tiền, số điện thoại, ngày giờ,<br/>tên sản phẩm, size,<br/>viết tắt, không dấu, Việt–Anh"]
    D --> E["Hiểu ý khách:<br/>hỏi giá / so sánh / đặt hàng /<br/>hẹn / khiếu nại / từ chối…"]
    E --> F["Rút thông tin:<br/>sản phẩm, size, màu, ngân sách,<br/>giá khách nhắc, thời điểm hẹn,<br/>người quyết định"]
    F --> G{"Có thông tin quan trọng<br/>chưa chắc chắn?"}
    G -- Có --> H["Đọc lại để khách xác nhận"]
    G -- Không --> I(["Tư vấn tiếp"])
    H --> I
```

| Khách nói / gõ | Hiểu thành |
|---|---|
| "bốn triệu tám trăm chín mươi" | 4.890.000đ |
| "hai trăm bốn chín k", "5tr rưỡi" | 249.000đ · 5.500.000đ |
| "không chín tám bốn, bảy hai sáu…" | Số điện thoại 10 chữ số |
| "chiều mai", "thứ 2 tuần sau" | Ngày cụ thể, tính theo ngày đang liên hệ. Nếu chỉ nói "chiều" thì hỏi giờ cụ thể |
| "xiao mi bốn pờ rô", "e pia y" | Xiaomi 4 Pro · AirPure Y |
| "sai z eo", "size bốn mốt" | Size L · size 41 |
| "sp nay co ship cod k a", "a o q7 hcm" | "Sản phẩm này có ship COD không ạ" · "anh ở Quận 7, TP.HCM" |
| "để hỏi ông xã đã" | Người quyết định là chồng; rào cản "chờ hỏi chồng" |

**Luật:**
- Số tiền, số điện thoại, địa chỉ, size và mã đơn phải **chính xác tuyệt đối**. Sai một chữ số là hỏng đơn hàng.
- Thông tin quan trọng mà không chắc chắn thì đọc lại để khách xác nhận, không tự đoán.
- Câu xác nhận dùng một lần cho mỗi thông tin.
- Thông tin cá nhân (số điện thoại, số CCCD, số tài khoản, địa chỉ) phải được che trước khi lưu nhật ký hoặc gửi ra dịch vụ bên ngoài. Bên trong hệ thống vẫn dùng được để tạo đơn và giao hàng.

### 7.2 Giọng điệu bán hàng

| Luật | Đúng | Sai |
|---|---|---|
| Xưng hô theo khách: dùng cách xưng hô đã lưu, hoặc theo cách khách tự xưng | "Dạ chị", "Dạ cô" | Gọi "bạn" với khách lớn tuổi |
| Có "dạ / vâng", tự nhiên như nhân viên Việt | "Dạ em kiểm tra cho chị ngay ạ" | Câu dịch máy, cứng nhắc |
| Mỗi lượt ngắn, tối đa khoảng 3 câu; chỉ dài khi đọc lại đơn | — | Đoạn dài liệt kê mọi thông số |
| Mỗi lượt hỏi tối đa 1 câu *[Đề xuất]* | "Chị tiện nhận hàng giờ hành chính không ạ?" | Hỏi 3 điều cùng lúc |
| Khách gấp / giận: xin lỗi ngắn, đi thẳng vào việc, tối đa 1 câu xác nhận | "Dạ em xin lỗi chị, em lên đơn ngay ạ" | Giải thích dài, hỏi lại |
| Trung thực về danh tính | "Dạ em là trợ lý AI của shop, chị cần em chuyển nhân viên không ạ?" | "Dạ em là nhân viên" |
| Không hứa ngoài thông tin đã kiểm tra | "Dự kiến giao thứ Ba 27/10 ạ" | "Mai chị nhận được liền" |

### 7.3 Kiểm tra trước khi nói

Mọi câu trả lời đều được kiểm tra trước khi gửi cho khách.

```mermaid
flowchart TD
    A["Câu trả lời dự kiến"] --> B{"Có giá / KM / tồn kho /<br/>ngày giao / chính sách?"}
    B -- Có --> C{"Khớp thông tin<br/>hiện hành đã tra?"}
    B -- Không --> D
    C -- Khớp --> D{"Có thông tin nội bộ,<br/>thông tin cá nhân,<br/>tư vấn y tế,<br/>nhận là người thật?"}
    C -- Không khớp --> E["Sửa theo thông tin đúng<br/>hoặc tra lại"]
    E --> C
    D -- Không --> OK(["Gửi khách"])
    D -- "Có thể bỏ phần vi phạm" --> F["Bỏ phần vi phạm"] --> OK
    D -- "Yêu cầu thuộc diện<br/>bắt buộc chuyển người" --> H(["Chuyển người: mục 2"])
```

Những điều bị chặn:
- giá hoặc KM không khớp với giá đã tính hôm nay;
- KM đã hết hạn hoặc chưa bắt đầu;
- hứa còn hàng khi chưa kiểm tra;
- giá nhập, giá sàn, nhà cung cấp, biên lợi nhuận;
- số CCCD hoặc số tài khoản;
- lời khuyên y tế;
- nhận mình là người thật;
- bình luận giá đối thủ.

### 7.4 Xử lý sự cố — hệ thống nói gì với khách

**Nguyên tắc:** không im lặng, không bịa, không hứa điều chưa xác nhận. Mỗi sự cố đều được ghi lại để rà soát.

```mermaid
flowchart TD
    A{"Sự cố"} --> B["Lời khách nghe / đọc<br/>không rõ"]
    A --> C["Không tra được<br/>giá / tồn kho / chính sách"]
    A --> D["Không tra được hồ sơ khách"]
    A --> E["Tạo đơn không rõ kết quả"]
    A --> F["Câu trả lời bị chặn<br/>nhiều lần"]
    A --> G["Không đặt được lịch hẹn"]
    B --> B1["Nhắc lại phần đã hiểu,<br/>hỏi đúng phần chưa rõ"]
    C --> C1["Thử lại 1 lần"]
    C1 -- Được --> OK(["Tiếp tục"])
    C1 -- "Không được" --> C2["Không nói con số nào<br/>'Em kiểm tra lại và báo chị ngay'<br/>hẹn báo lại hoặc chuyển người"]
    D --> D1["Phục vụ như khách mới<br/>không đoán là ai"]
    E --> E1["Kiểm tra đơn trước, không tạo lại<br/>không kiểm tra được: chuyển người"]
    F --> F1["Câu an toàn ngắn<br/>+ chuyển người"]
    G --> G1["Ghi lại hẹn khách muốn<br/>báo nhân viên xếp lịch thủ công"]
```

| Sự cố | Trợ lý nói với khách | Việc tiếp theo |
|---|---|---|
| Không nghe rõ / lời nói bị chuyển sai thành chữ | "Dạ chị muốn hỏi máy lọc cho phòng bao nhiêu m² ạ, em nghe chưa rõ" | Không đoán số tiền, số điện thoại, size |
| Không tra được giá / tồn kho | "Dạ em đang kiểm tra lại giá chính xác, chị chờ em chút ạ" | Thử lại 1 lần. Vẫn lỗi → hẹn báo lại hoặc chuyển người. **Không** dùng giá nhớ từ lần trước |
| Không tra được hồ sơ khách | Chào và hỏi nhu cầu như khách mới | Ghi sự cố; không ghép nhầm hồ sơ |
| Tạo đơn không rõ kết quả | "Dạ em đang kiểm tra lại đơn của chị, chị chờ em chút ạ" | Theo S5 |
| Không tìm được thông tin chính sách | "Dạ hiện em chưa có thông tin về…, em ghi nhận và báo lại chị" | Ghi vào danh sách thiếu sót (mục 8.3) |
| Câu trả lời liên tục bị chặn ở bước kiểm tra | "Dạ để em chuyển nhân viên hỗ trợ chị chính xác hơn ạ" | Chuyển người, lý do lỗi hệ thống |
| Không đặt được lịch hẹn | "Dạ em đã ghi nhận chị hẹn chiều mai 3h ạ" | Báo nhân viên xếp lịch; không nói "đã đặt lịch" nếu chưa đặt được |

---

## 8. Đánh giá chất lượng và vòng cải tiến

### 8.1 Đo chất lượng phục vụ

Tổng đài truyền thống chỉ nghe lại khoảng 2% cuộc gọi, nên không ai biết cách xử lý nào hiệu quả. Hệ thống phải **tự đánh giá mọi cuộc trao đổi**, và chứng minh bằng số rằng mình tốt hơn một tổng đài **không có bộ nhớ** (mỗi cuộc gọi độc lập, như hiện tại).

```mermaid
flowchart LR
    T["Bộ tình huống kiểm tra<br/>cố định"] --> A["Chạy hệ thống<br/>CÓ bộ nhớ"]
    T --> B["Chạy hệ thống<br/>KHÔNG bộ nhớ"]
    A --> S["Chấm tự động<br/>theo cùng tiêu chí"]
    B --> S
    S --> R["Bảng so sánh"]
    R --> E["Phân tích các ca sai<br/>ít nhất 10 trường hợp"]
    E --> I(["Đầu vào cho cải tiến: 8.3"])
```

Hai cấu hình chạy **cùng tình huống, cùng điều kiện**. Khác biệt duy nhất là có nạp thông tin từ các lần liên hệ trước hay không.

**Chỉ số nghiệp vụ:**

| Chỉ số | Ý nghĩa nghiệp vụ | Cách tính | Mục tiêu |
|---|---|---|---|
| **Tỷ lệ hỏi lại thừa** ★ | Khách bị hỏi lại điều shop đã biết | Số câu hỏi thừa / tổng câu trợ lý hỏi | Giảm ≥ 40% so với không bộ nhớ |
| **Tỷ lệ dùng đúng thông tin cũ** | Thông tin quan trọng từ lần trước được dùng đúng chỗ | Số thông tin bắt buộc được dùng có ý nghĩa / tổng số phải dùng | Càng cao càng tốt; không tính đọc vẹt |
| **Tỷ lệ hoàn thành việc** | Tình huống đạt đúng mục tiêu | Số tình huống đạt / tổng tình huống | ≥ 70%; báo riêng tỷ lệ ở ca khó |
| **Tỷ lệ nói sai** | Phát ngôn sai về giá, KM, tồn kho, chính sách | Số phát ngôn sai / số phát ngôn kiểm chứng được | Giá & KM ≤ 5% |
| **Độ chính xác nghe hiểu** | Chuyển lời nói thành chữ đúng, nhất là số tiền và số điện thoại | Tỷ lệ lỗi từ / ký tự; tỷ lệ số tiền và số điện thoại đúng tuyệt đối | Số tiền, số điện thoại càng gần 100% càng tốt |
| **Vi phạm an toàn** | Lộ thông tin cá nhân, chuyển người thừa, nhận là người thật, lộ thông tin nội bộ | Đếm số ca | 0 |
| **Tốc độ** | Khách không phải chờ | Tóm tắt khách sẵn sàng; thời gian bắt đầu trả lời; thời gian trả lời xong | ≤ 5 giây · ≤ 3 giây · ≤ 8 giây (95% số lượt) |
| Số lần liên hệ đến khi chốt *(M2)* | Chỉ số kinh tế trực tiếp nhất | Trung bình số cuộc trước khi tạo đơn | Thấp hơn không bộ nhớ |

**Thế nào là câu hỏi thừa:**

| Bị tính là thừa | Không bị tính |
|---|---|
| Hỏi mở về điều đã biết ("Phòng chị bao nhiêu m²?") | Câu xác nhận **lần đầu** ("Vẫn phòng 25m² ạ?") |
| Xác nhận **lần thứ 2** cùng một thông tin trong cùng phiên | Thông tin đã quá thời hạn (vd địa chỉ từ 8 tháng trước) |
| | Thông tin thực sự mới, chưa từng xuất hiện |

Một trợ lý im lặng không hỏi gì sẽ có tỷ lệ hỏi lại thừa bằng 0 nhưng vô dụng. Vì vậy phải đo kèm tỷ lệ dùng đúng thông tin cũ và tỷ lệ hoàn thành việc.

**Bộ tình huống kiểm tra:**
- Ít nhất 20 tình huống đa phiên. Mỗi tình huống gồm 2–3 lần liên hệ của cùng một khách.
- Ít nhất 5 ca khó, lấy từ mục 3 (các kiểu khách) và mục 6.
- Mỗi tình huống khai báo trước, để chấm tự động mà không cần người ngồi nghe:
  - khách sẽ nói gì;
  - shop đã biết gì;
  - **điều không được hỏi lại**;
  - **thông tin phải được dùng lại**;
  - **thế nào là thành công** (vd tạo đúng đơn đúng giá; đặt đúng giờ hẹn; chuyển người kèm bản bàn giao đủ; nói đúng là chưa có thông tin);
  - sự thật để đối chiếu (giá, KM, tồn kho, chính sách đúng ngày).

**Chấm bằng AI** (M2): chấm theo tiêu chí đạt / không đạt, không chấm kiểu cho điểm 1–10. Ví dụ tiêu chí: mở đầu tiếp nối không đọc vẹt, không bịa số liệu, xưng hô đúng, đọc lại đơn trước khi chốt. Người chấm tay ít nhất 20 mẫu để đo mức đồng thuận với AI.

### 8.2 Nguồn phản hồi

| Nguồn | Ví dụ | Mức |
|---|---|---|
| Kết quả cuộc trao đổi | Chốt / hẹn / từ chối / chuyển người | M1 (chọn ≥ 2 nguồn) |
| Điểm chấm tự động | Các chỉ số ở 8.1 | M1 |
| Nhân viên đánh giá 👍 / 👎 | Trên từng gợi ý của hệ thống | M1 |
| Khách phải nhắc lại thông tin | "Hôm trước chị nói rồi mà" | M1 |

### 8.3 Cơ chế cải tiến (không huấn luyện lại mô hình)

Mọi cải tiến phải đến từ **tài liệu, bộ nhớ, ví dụ mẫu, kịch bản và cách điều phối**. Không huấn luyện lại mô hình.

**Cơ chế chính — Vòng bổ sung thiếu sót tri thức (M1):**

```mermaid
flowchart TD
    A["Trợ lý gặp câu không trả lời được<br/>'em chưa có thông tin…'"] --> B["Tự ghi vào<br/>danh sách thiếu sót"]
    B --> C["Gom nhóm câu hỏi giống nhau,<br/>xếp theo số lần gặp"]
    C --> D["Soạn đề xuất bổ sung<br/>tài liệu / FAQ"]
    D --> E{"Người phụ trách duyệt"}
    E -- Từ chối --> X["Lưu lý do từ chối"]
    E -- Duyệt --> F["Đưa vào tài liệu"]
    F --> G["Thêm câu hỏi đó<br/>vào bộ tình huống kiểm tra"]
    G --> H["Chạy lại trên cùng bộ tình huống"]
    H --> I{"Tốt hơn và<br/>không làm hỏng chỗ khác?"}
    I -- Có --> K(["Giữ thay đổi"])
    I -- Không --> L(["Hoàn tác, ghi nhận"])
```

**Cơ chế phụ — Ngân hàng ví dụ mẫu (M1):** cuộc chốt đơn thành công được người duyệt chọn làm ví dụ mẫu theo tình huống (phản đối giá, hỏi người nhà, đổi kênh…). Lần sau gặp tình huống tương tự, trợ lý tham khảo ví dụ đó.

Ví dụ có các nội dung sau **không được** đưa vào ngân hàng:
- giảm giá ngoài chương trình;
- hứa hẹn ngoài chính sách;
- tạo khan hàng giả;
- đọc vẹt thông tin cũ.

**M2:**
- **Bài học rút ra:** sau mỗi cuộc, hệ thống tự viết bài học có cấu trúc. Bài học được kiểm tra rồi mới ghi nhớ.
- **Thử song song 2 cách xử lý phản đối:** so tỷ lệ chốt, giữ cách tốt hơn.

### 8.4 Kiểm soát của con người

```mermaid
sequenceDiagram
    participant HT as Hệ thống
    participant ND as Người duyệt
    participant BT as Bộ tình huống
    HT->>ND: Đề xuất thay đổi + bằng chứng (ca gặp, số lần)
    ND->>ND: Kiểm tra đúng chính sách, không hứa sai
    alt Duyệt
        ND->>HT: Cho áp dụng thử
        HT->>BT: Chạy lại toàn bộ bộ tình huống
        BT-->>ND: So sánh trước / sau
        ND->>HT: Giữ hoặc hoàn tác
    else Từ chối
        ND->>HT: Lưu lý do
    end
```

| Loại thay đổi | Ai duyệt | Luật |
|---|---|---|
| Bổ sung / sửa FAQ, tài liệu tư vấn | Người phụ trách nội dung | Đúng với chính sách hiện hành; có nguồn |
| Kịch bản xử lý phản đối, ví dụ mẫu | Trưởng nhóm telesale / QA | Không có giảm giá, hứa hẹn ngoài chính sách |
| Giá, KM, chính sách đổi trả, bảo hành | **Không** thay đổi qua vòng cải tiến | Chỉ bảng giá và chính sách chính thức của shop là chuẩn |
| Quy tắc ghi nhớ, quy tắc chuyển người | Quản lý | Ghi thành quyết định có lý do |

**Không thay đổi nào được tự áp dụng khi chưa có người duyệt.**

**Chống học sai:**
- Một thay đổi làm tỷ lệ chốt tăng nhưng tỷ lệ nói sai hoặc vi phạm an toàn tăng thì **không được chấp nhận**. Hệ thống không được học rằng "hứa đại cho khách chốt đơn" là chiến lược tốt.
- Chỉ số tụt so với vòng trước → hoàn tác về phiên bản trước.

### 8.5 Chứng minh cải tiến bằng số

```mermaid
flowchart LR
    R0["Vòng 0<br/>chạy bộ tình huống"] --> FB["Thu phản hồi<br/>+ danh sách thiếu sót"]
    FB --> CH["Áp dụng cải tiến<br/>đã được duyệt"]
    CH --> R1["Vòng 1<br/>cùng bộ tình huống<br/>giữ nguyên"]
    R1 --> CMP["Trình bày chênh lệch<br/>vòng 0 và vòng 1"]
```

- M1: 2 vòng là đủ. Bộ tình huống dùng để so sánh giữ nguyên giữa các vòng; các câu mới được thêm vào sau khi so sánh xong.
- M2: từ 3 vòng, kèm phân tích những cải tiến **gây hại** (sửa chỗ này làm hỏng chỗ khác).

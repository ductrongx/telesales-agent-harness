"""Synthetic, read-only presentation data. Never sent to agent or linked to API identity."""

CASES = {
    "new": {
        "label": "Khách mới · Tìm máy lọc",
        "channel": "Web chat",
        "session": "demo-session-01",
        "status": "Chưa có yêu cầu nhận xử lý · MINH HOẠ",
        "profile": {"Khách mẫu": "KH-ALPHA", "Nhu cầu": "Máy lọc không khí",
                    "Diện tích": "30 m²", "Ngân sách": "Dưới 2 triệu"},
        "brief": "**Nhu cầu:** tìm máy lọc cho phòng 30 m², ngân sách dưới 2 triệu.\n\n"
                 "**Lịch sử:** chưa có liên hệ trước đó trong tình huống mẫu.\n\n"
                 "**Sản phẩm/giá đã báo:** chưa có báo giá được xác nhận.\n\n"
                 "**Rào cản:** chưa rõ độ ồn và nhu cầu sử dụng ban đêm.\n\n"
                 "**Việc tiếp theo:** hỏi ưu tiên sử dụng, kiểm giá và tồn kho trước tư vấn.",
        "episodes": ["06/11/2026 · Web chat: khách cung cấp diện tích và ngân sách; chưa chốt sản phẩm."],
        "prices": ["Chưa có báo giá lịch sử trong tình huống này."],
        "timeline": ["09:15 · Bắt đầu hội thoại mẫu", "09:17 · Đang làm rõ nhu cầu"],
        "conversation": [
            {"role": "Khách hàng", "text": "Tôi cần máy lọc cho phòng 30 m², dưới 2 triệu."},
            {"role": "Trợ lý AI", "text": "Anh/chị ưu tiên độ ồn thấp để sử dụng ban đêm không ạ?"},
        ],
        "handoff": "**Khách cần:** tư vấn lựa chọn sản phẩm.\n\n**AI đã làm:** thu thập diện tích/ngân sách.\n\n"
                   "**Chưa chắc:** độ ồn mong muốn, mã sản phẩm và thời điểm mua.\n\n"
                   "**Còn thiếu:** kiểm chứng báo giá/tồn kho; chưa có yêu cầu bàn giao thật.",
    },
    "returning": {
        "label": "Khách quay lại · Tiếp nối tư vấn",
        "channel": "Zalo",
        "session": "demo-session-02",
        "status": "Chờ tiếp nhận · trạng thái MINH HOẠ",
        "profile": {"Khách mẫu": "KH-BETA", "Sản phẩm": "Máy lọc mẫu B",
                    "Diện tích": "25 m²", "Rào cản": "Cần trao đổi người nhà"},
        "brief": "**Nhu cầu:** tiếp tục tư vấn máy lọc mẫu B cho phòng 25 m².\n\n"
                 "**Lịch sử:** 2 lần liên hệ, Web chat → Zalo.\n\n"
                 "**Giá đã báo:** 4.890.000 ₫ ngày 15/10/2026 — chỉ là giá lịch sử minh hoạ.\n\n"
                 "**Rào cản:** chờ người nhà thống nhất và muốn xác nhận ưu đãi.\n\n"
                 "**Việc tiếp theo:** hỏi xác nhận tiếp nối, kiểm lại giá/khuyến mãi hiện hành.",
        "episodes": [
            "15/10/2026 · Web chat: tư vấn mẫu B, ghi nhận phòng 25 m² và giá lịch sử.",
            "18/10/2026 · Zalo: khách hẹn trao đổi với người nhà; chưa xác nhận đặt hàng.",
        ],
        "prices": ["15/10/2026 · Mẫu B: 4.890.000 ₫ — GIÁ LỊCH SỬ MINH HOẠ, không phải giá hiện hành."],
        "timeline": ["15/10 · Tư vấn lần đầu qua Web chat", "18/10 · Hẹn lại qua Zalo", "06/11 · Yêu cầu tư vấn tiếp (mẫu)"],
        "conversation": [
            {"role": "Khách hàng", "text": "Tôi đã hỏi người nhà. Mẫu đã tư vấn còn ưu đãi không?"},
            {"role": "Trợ lý AI", "text": "Cần kiểm lại ưu đãi hiện hành; giá cũ chưa được coi là giá hôm nay."},
        ],
        "handoff": "**Lý do bàn giao mẫu:** khách muốn gặp tư vấn viên trước khi quyết định.\n\n"
                   "**Khách cần:** xác nhận giá/ưu đãi của mẫu B.\n\n"
                   "**AI đã làm:** tổng hợp nhu cầu và lịch sử mẫu.\n\n"
                   "**Chưa chắc:** giá, khuyến mãi và tồn kho hiện tại.\n\n"
                   "**Còn thiếu:** kiểm nguồn hiện hành và xác nhận lựa chọn; chưa có ticket thật.",
    },
    "failedhandoff": {
        "label": "Bàn giao chưa thành công · Đổi size",
        "channel": "Facebook",
        "session": "demo-session-03",
        "status": "Chưa tiếp nhận · trạng thái MINH HOẠ",
        "profile": {"Khách mẫu": "KH-GAMMA", "Nhu cầu": "Đổi size sản phẩm",
                    "Size mong muốn": "L", "Trạng thái": "Chưa xác minh đơn"},
        "brief": "**Nhu cầu:** đổi sản phẩm từ size M sang L.\n\n**Lịch sử:** một phiên hỏi hậu mãi mẫu.\n\n"
                 "**Sản phẩm/giá:** chưa xác minh đơn hoặc khoản chênh lệch.\n\n"
                 "**Rào cản:** chưa có người tiếp nhận, chưa rõ điều kiện đổi trả.\n\n"
                 "**Việc tiếp theo:** kiểm đơn, chính sách đúng thời điểm và khả năng đổi size; không báo đã đổi thành công.",
        "episodes": ["06/11/2026 · Facebook: khách hỏi đổi size; chưa xác minh quyền và điều kiện đổi trả."],
        "prices": ["Chưa có giá/chênh lệch được xác minh; không trình bày khoản tiền suy đoán."],
        "timeline": ["10:05 · Yêu cầu hỗ trợ mẫu", "10:08 · Chưa có người tiếp nhận (minh hoạ)"],
        "conversation": [
            {"role": "Khách hàng", "text": "Tôi muốn đổi size M sang L, nhờ nhân viên hỗ trợ."},
            {"role": "Trợ lý AI", "text": "Chưa thể xác nhận đã chuyển hoặc đã đổi size thành công."},
        ],
        "handoff": "**Khách cần:** hỗ trợ đổi size.\n\n**AI đã làm:** ghi nhận yêu cầu mẫu, chưa thực hiện cập nhật đơn.\n\n"
                   "**Kết quả:** chưa có người nhận/ticket thật.\n\n**Chưa chắc:** đơn, điều kiện đổi, tồn size L.\n\n"
                   "**Còn thiếu:** xác minh và tiếp nhận bởi nhân viên. Không mô phỏng bàn giao thành công.",
    },
}

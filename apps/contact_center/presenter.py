"""Evidence-led demo and capacity estimates, separate from customer-facing chat."""
import json
from html import escape

import streamlit as st

from .components import empty_state, page_header
from .insights import estimate_impact, report_rows


def _operations(client):
    @st.fragment(run_every="5s")
    def live():
        result = client.list_conversations(limit=100)
        if not result.ok:
            st.warning(result.error_message or "Chưa đọc được số liệu vận hành.")
            return
        rows = result.data["conversations"]
        counts = [sum(row.get("status") == "active" and row.get("owner_type") == owner for row in rows)
                  for owner in ("agent", "queue", "staff")]
        counts.append(sum(row.get("status") == "closed" for row in rows))
        labels = ("AI đang tư vấn", "Chờ tiếp nhận", "Nhân viên đang xử lý", "Phiên đã kết thúc")
        st.markdown('<div class="cc-stat-grid">' + ''.join(
            f'<div class="cc-stat"><div class="cc-stat-value">{count}</div><div class="cc-stat-label">{escape(label)}</div></div>'
            for count, label in zip(counts, labels)) + '</div>', unsafe_allow_html=True)
        st.caption(f"Nguồn: backend · {len(rows)} phiên mới nhất đã tải · cập nhật mỗi 5 giây. Không phải số liệu toàn doanh nghiệp.")
        st.info("Kết thúc phiên không đồng nghĩa chốt đơn. Chưa có dữ liệu doanh thu/outcome để tính tỷ lệ chốt thực tế.")
        if not rows:
            empty_state("Chưa có dữ liệu vận hành", "Tạo phiên ở trang khách, trao đổi với AI rồi theo dõi từ workspace.")
    live()


def _evidence():
    st.subheader("So sánh trên cùng bộ kiểm thử")
    st.caption("Tải report JSON do dataset/btc/eval/reference_eval.py sinh. UI chỉ đọc kết quả, không chấm lại và không tạo số liệu thay thế.")
    upload = st.file_uploader("Báo cáo BTC (.json)", type=["json"], key="btc-report-upload",
                              help="Chọn report-btc.json của run đã chấm; tối đa 2 MiB.")
    if upload is None:
        empty_state("Chưa nạp báo cáo", "Không dùng số liệu minh họa làm kết quả đo. Chọn một báo cáo đã chấm để trình bày baseline và hệ thống.")
        return
    if upload.size > 2 * 1024 * 1024:
        st.error("Báo cáo vượt giới hạn 2 MiB.")
        return
    try:
        report = json.loads(upload.getvalue().decode("utf-8-sig"))
        count, rows = report_rows(report)
    except (UnicodeDecodeError, ValueError, TypeError, RecursionError):
        st.error("Tệp chưa đúng cấu trúc báo cáo BTC hoặc có giá trị chỉ số không hợp lệ.")
        return
    st.caption(f"Đã nạp {count} kịch bản từ tệp người dùng chọn. UI không xác minh nguồn gốc hoặc điều kiện chạy của tệp.")
    st.dataframe(rows, hide_index=True, width="stretch")
    st.caption("Chênh lệch = hệ thống − baseline; chỉ số phần trăm có đơn vị điểm %. Dấu ↑/↓ chỉ hướng tốt hơn, không phải kết luận đạt chuẩn.")
    if "baseline" not in report:
        st.warning("Tệp chưa có baseline. Không thể kết luận mức cải thiện so với không-memory.")
    st.warning("Kết quả kiểm thử không phải tỷ lệ chuyển đổi hay doanh thu thực tế. Cần trình bày cả các ca chưa đạt, không chỉ chỉ số tốt.")


def _impact():
    st.subheader("Năng lực phục vụ được giải phóng")
    st.markdown('<div class="cc-demo-note"><strong>MÔ HÌNH ƯỚC LƯỢNG</strong> · Mọi đầu vào dưới đây là giả định có thể sửa, không suy ra từ TSR hoặc số phiên đã đóng.</div>', unsafe_allow_html=True)
    left, middle, right = st.columns(3)
    with left:
        volume = st.number_input("Phiên / tháng (giả định)", min_value=0, max_value=10000000, value=3000, step=100)
        baseline = st.number_input("Phút nhân viên / phiên trước AI", min_value=0.0, max_value=240.0, value=8.0, step=0.5)
    with middle:
        autonomous = st.number_input("AI xử lý trọn phiên (%)", min_value=0.0, max_value=100.0, value=40.0, step=5.0)
        assisted = st.number_input("Phút nhân viên / phiên còn lại", min_value=0.0, max_value=240.0, value=5.0, step=0.5)
    with right:
        hourly = st.number_input("Giá trị giờ công (₫ / giờ)", min_value=0, max_value=10000000, value=50000, step=5000)
        ai_cost = st.number_input("Chi phí AI + hạ tầng (₫ / tháng)", min_value=0, max_value=1000000000, value=1500000, step=100000)
    result = estimate_impact(monthly_volume=volume, baseline_minutes=baseline, autonomous_pct=autonomous,
                             assisted_minutes=assisted, hourly_cost=hourly, monthly_ai_cost=ai_cost)
    st.dataframe([
        {"Đại lượng": "Giờ nhân viên / tháng", "Trước AI": round(result["before_hours"], 1),
         "Theo giả định sau AI": round(result["after_hours"], 1)},
    ], hide_index=True, width="stretch")
    capacity = result["capacity_hours"]
    money = lambda value: f"{value:,.0f} ₫".replace(",", ".")
    st.markdown(f"**Chênh lệch năng lực:** {capacity:,.1f} giờ / tháng.  \n"
                f"**Giá trị năng lực sau chi phí AI:** {money(result['net_capacity_value'])} / tháng.")
    st.caption("Giờ sau AI = số phiên × (1 − tỷ lệ AI xử lý trọn phiên) × phút xử lý của nhân viên / 60. Giá trị ròng = chênh lệch giờ × giá trị giờ công − chi phí AI.")
    st.info("Đây là giá trị năng lực có thể phân bổ lại, không phải cam kết tiết kiệm tiền lương hoặc tăng doanh thu. Số âm cho thấy giả định hiện tại chưa tạo giá trị ròng.")
    with st.expander("Kiểm tra độ nhạy của giả định"):
        scenarios = []
        for label, share_delta, minute_delta in (("Thận trọng", -10, 1), ("Đang chọn", 0, 0), ("Thuận lợi", 10, -1)):
            share = min(100, max(0, autonomous + share_delta))
            minutes = max(0, assisted + minute_delta)
            estimate = estimate_impact(monthly_volume=volume, baseline_minutes=baseline,
                autonomous_pct=share, assisted_minutes=minutes, hourly_cost=hourly, monthly_ai_cost=ai_cost)
            scenarios.append({"Giả định": label, "AI trọn phiên (%)": share, "Phút nhân viên": minutes,
                              "Giờ giải phóng": round(estimate["capacity_hours"], 1),
                              "Giá trị ròng (₫/tháng)": round(estimate["net_capacity_value"])})
        st.dataframe(scenarios, hide_index=True, width="stretch")
        st.caption("Biến thiên minh họa ±10 điểm % và ∓1 phút; không phải khoảng tin cậy thống kê.")


def _demo():
    st.subheader("Một câu chuyện xuyên suốt, hai vai tách biệt")
    st.caption("Kịch bản gợi ý 5–8 phút. Các bước là hướng dẫn thao tác, không tự đánh dấu là kết quả hệ thống.")
    for number, title, detail in (
        ("01", "Liên hệ lần đầu", "Mở trang khách, chọn kênh/ngày và định danh được phép. Trao đổi nhu cầu, ngân sách và sản phẩm; xem hội thoại xuất hiện trong inbox."),
        ("02", "Quay lại mà không bắt đầu từ số không", "Kết thúc phiên, tạo phiên mới với cùng định danh. Kiểm tra hồ sơ và lịch sử trong workspace; quan sát AI thực sự tiếp nối điều gì, không đọc đáp án test cho model."),
        ("03", "Bàn giao có ngữ cảnh", "Khi producer handoff của agent đã được nối: yêu cầu gặp người, xem hàng chờ và brief, dùng sale nhận phiên rồi nhắn từ workspace sang trang khách."),
        ("04", "Đối chiếu và lượng hóa", "Nạp report BTC đã chấm, chỉ rõ các ca còn hạn chế. Thay các giả định trong mô hình năng lực để giải thích tác động và chi phí."),
    ):
        with st.container(border=True):
            st.markdown(f"**{number} · {title}**")
            st.write(detail)
    st.warning("Producer tạo brief/công bố handoff state thuộc phần agent đang được triển khai riêng. UI không tạo queued hay accepted giả để lấp bước này. Audio offline có trang upload riêng, không phải voice realtime.")
    st.link_button("Mở trang mô phỏng khách", "/khach-hang", icon=":material/open_in_new:")


def render(client, enabled=True):
    page_header("Hiệu quả & trình diễn", "Bằng chứng kiểm thử, dữ liệu vận hành và giả định kinh doanh — ba nguồn khác nhau.", "ĐO LƯỜNG & GIẢ ĐỊNH")
    operations, evidence, impact, demo = st.tabs(["Vận hành", "Báo cáo BTC", "Tác động kinh doanh", "Kịch bản demo"])
    with operations:
        if enabled:
            _operations(client)
        else:
            st.warning("Chưa có cấu hình backend hợp lệ; không hiển thị số vận hành giả.")
    with evidence:
        _evidence()
    with impact:
        _impact()
    with demo:
        _demo()

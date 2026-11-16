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
    st.caption("Tải report JSON do evals/reference_eval.py sinh. UI chỉ đọc kết quả, không chấm lại và không tạo số liệu thay thế.")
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


def _c5(client):
    st.subheader("Proposal · Chạy thử và duyệt")
    status = client.c5_demo_status()
    if not status.ok:
        st.warning(status.error_message or "Backend chưa trả trạng thái C5.")
        return
    scene = status.data
    run_tab, review_tab = st.tabs(["Chạy scene", "Duyệt proposal"])
    with run_tab:
        st.caption("Agent chạy với MCP evaluation fixture. Đơn chỉ nằm trong dữ liệu kiểm thử, không gửi sang CRM/commerce thật.")
        with st.expander(f"Scene mẫu: {scene.get('scene_id', 'C5OK-007')} · hai lượt khách", expanded=False):
            for index, utterance in enumerate(scene.get("scene_turns", []), start=1):
                st.markdown(f"**Khách · lượt {index}**")
                st.write(utterance)
            st.caption("Nguồn: " + " · ".join(scene.get("source_material", [])))
        if not scene.get("proposal_store_configured"):
            st.info("Cấu hình API_IMPROVEMENT_DB để xem proposal và lưu kết quả C5.")
        elif not scene.get("demo_enabled"):
            st.info("Để bật chạy scene, đặt API_C5_DEMO_ENABLED=true và API_IMPROVEMENT_DB trong .env, rồi khởi động lại backend.")
        elif st.button("Chạy scene C5 giả lập", type="primary", icon=":material/play_arrow:"):
            with st.spinner("Đang chạy agent, chấm kết quả và tạo proposal đủ điều kiện…"):
                result = client.run_c5_demo()
            if result.ok:
                st.session_state["c5_last_demo"] = result.data
            else:
                st.error(result.error_message or "C5 demo chưa hoàn tất.")
        run = st.session_state.get("c5_last_demo")
        if run:
            first, second, third = st.columns(3)
            first.metric("Đơn tạo thành công", run.get("order_count", 0))
            second.metric("Task success", f"{run.get('task_success_rate')}%")
            third.metric("Proposal mới", run.get("proposal_count", 0))
            st.caption(f"Run {run.get('run_id')} · scene {run.get('scene_id')} · report {run.get('report_path')}")
            if run.get("orders"):
                st.dataframe(run["orders"], hide_index=True, width="stretch")
            if run.get("proposal_ids"):
                st.success("Proposal đã lưu: " + ", ".join(run["proposal_ids"]))
            if run.get("order_rejections"):
                st.warning("Tool từ chối tạo đơn ở một số lượt:")
                st.json(run["order_rejections"])
            if run.get("scenario_failures"):
                st.warning("Một số tiêu chí evaluator chưa đạt:")
                st.json(run["scenario_failures"])
    with review_tab:
        _c5_proposals(client, scene)


def _c5_proposals(client, scene):
    notice = st.session_state.pop("c5_review_notice", None)
    if notice:
        st.success(notice)
    st.caption("Đọc nội dung đã khái quát, kiểm tra bằng chứng nguồn, rồi ghi quyết định kèm lý do.")
    if not scene.get("proposal_store_configured"):
        st.info("Cấu hình API_IMPROVEMENT_DB để mở kho proposal.")
        return

    status_labels = {"pending": "Chờ duyệt", "approved": "Đã duyệt", "rejected": "Đã từ chối"}
    selected_status = st.selectbox("Lọc theo trạng thái", list(status_labels),
                                   format_func=lambda value: status_labels[value], key="c5_status_filter")
    listing = client.improvement_proposals(status=selected_status)
    if not listing.ok:
        st.warning(listing.error_message or "Chưa tải được danh sách proposal.")
        return
    rows = listing.data["proposals"]
    if not rows:
        st.info(f"Không có proposal ở trạng thái: {status_labels[selected_status].lower()}.")
        return

    left, right = st.columns([0.9, 1.6], gap="large")
    with left:
        st.markdown(f"**{len(rows)} proposal · {status_labels[selected_status]}**")
        selected = st.selectbox(
            "Chọn proposal",
            [row["id"] for row in rows],
            format_func=lambda value: next(
                f"{row['intent']} · {row['id']}" for row in rows if row["id"] == value),
            key=f"c5_proposal_{selected_status}",
        )
        summary = next(row for row in rows if row["id"] == selected)
        st.write(summary.get("situation", ""))
        st.caption(f"Tạo lúc: {summary.get('created_at', '—')}")
    with right:
        detail_result = client.improvement_proposal(selected)
        if not detail_result.ok:
            st.warning(detail_result.error_message or "Chưa đọc được proposal.")
            return
        item = detail_result.data["proposal"]
        draft = item.get("draft", {})
        st.markdown(f"### {item.get('intent', 'Proposal')} · `{item.get('id')}`")
        st.caption(f"Trạng thái: **{status_labels.get(item.get('status'), item.get('status'))}** · {item.get('mechanism', '')}")
        st.write(item.get("rationale", ""))

        audit = {
            "Extractor": draft.get("extractor_version") or "legacy/template",
            "Model": draft.get("extraction_model") or "—",
            "Prompt hash": draft.get("extraction_prompt_hash") or "—",
        }
        st.caption("Sinh nội dung · " + " · ".join(f"{key}: {value}" for key, value in audit.items()))
        validation = draft.get("extraction_validation")
        if validation:
            st.write("Kiểm tra tự động:", validation.get("status", "unknown"))
            st.json(validation.get("checks", validation))
        usage = draft.get("extraction_usage")
        if usage:
            with st.expander("Chi phí và thời gian trích xuất"):
                st.json(usage)

        st.markdown("#### Nội dung mẫu")
        if draft.get("customer_objection"):
            st.caption("Băn khoăn của khách được rút ra từ hội thoại")
            st.write(draft["customer_objection"])
        if draft.get("effective_strategy"):
            st.caption("Chiến lược được rút từ hành vi quan sát được")
            st.write(draft["effective_strategy"])
        customer, response = st.columns(2)
        customer.markdown("**Khách có thể nói**")
        customer.info(draft.get("customer_utterance_pattern") or "Chưa có mẫu câu.")
        response.markdown("**Agent được gợi ý**")
        response.success(draft.get("agent_response_pattern") or "Chưa có mẫu phản hồi.")
        strategy, guardrails = st.columns(2)
        with strategy:
            with st.expander("Chiến lược đề xuất", expanded=True):
                for step in draft.get("strategy", []):
                    st.markdown(f"- {step}")
        with guardrails:
            with st.expander("Giới hạn an toàn", expanded=True):
                for rule in draft.get("guardrails", []):
                    st.markdown(f"- {rule}")

        if draft.get("example_interaction"):
            st.markdown("#### Hội thoại minh họa đã diễn đạt lại")
            for turn in draft["example_interaction"]:
                label = "Khách" if turn.get("role") == "customer" else "Agent"
                st.write(f"**{label}:** {turn.get('content', '')}")
            st.caption("Đây là diễn đạt lại, không phải trích dẫn nguyên văn.")
        if draft.get("why_it_worked"):
            st.markdown("#### Vì sao đáng tham khảo")
            st.write(draft["why_it_worked"])

        if draft.get("source_refs"):
            with st.expander("Các lượt nguồn được trích dẫn"):
                for ref in draft["source_refs"]:
                    st.caption(f"{ref.get('scenario_id')} · {ref.get('call')} · lượt {ref.get('turn') or 'kết quả cuộc gọi'}")
                    st.code(ref.get("evidence_ref", "—"), language=None)

        st.markdown("#### Bằng chứng")
        for event in item.get("feedback", []):
            source = {"call_outcome": "Kết quả cuộc gọi", "auto_eval": "Evaluator tự động"}.get(
                event.get("source_type"), event.get("source_type", "Feedback"))
            with st.expander(f"{source} · {event.get('signal_name')} = {event.get('signal_value')}", expanded=True):
                st.write(f"Run `{event.get('run_id')}` · scenario `{event.get('scenario_id')}` · call `{event.get('call')}` · turn `{event.get('turn') or 'toàn cuộc gọi'}`")
                if event.get("payload"):
                    st.json(event["payload"])
                st.caption("Evidence ref")
                st.code(event.get("evidence_ref", "—"), language=None)

        for decision in item.get("review_decisions", []):
            label = "Đã duyệt" if decision.get("decision") == "approve" else "Đã từ chối"
            st.info(f"{label} · {decision.get('reviewer_id')} · {decision.get('created_at')}\n\nLý do: {decision.get('reason')}")

        if item.get("status") == "pending":
            st.markdown("#### Quyết định của người duyệt")
            st.caption("Duyệt proposal chỉ ghi nhận exemplar được chấp thuận. Muốn agent dùng, cần đưa exemplar vào release và kích hoạt release.")
            reviewer = st.text_input("Người duyệt (nhãn audit)", value=scene.get("default_reviewer", "operator"), key=f"c5_reviewer_{selected}")
            reason = st.text_area("Lý do quyết định", placeholder="Ví dụ: Đã đối chiếu order.create và evaluator; nội dung an toàn.", key=f"c5_reason_{selected}")
            approve_col, reject_col = st.columns(2)
            approve = approve_col.button("Duyệt proposal", type="primary", icon=":material/check:", key=f"c5_approve_{selected}")
            reject = reject_col.button("Từ chối proposal", icon=":material/close:", key=f"c5_reject_{selected}")
            if approve or reject:
                if not reviewer.strip() or not reason.strip():
                    st.warning("Nhập người duyệt và lý do trước khi ghi quyết định.")
                else:
                    decision = "approve" if approve else "reject"
                    result = client.review_proposal(selected, decision=decision,
                                                    reviewer_id=reviewer.strip(), reason=reason.strip())
                    if result.ok:
                        label = "đã duyệt" if approve else "đã từ chối"
                        st.session_state["c5_review_notice"] = f"Proposal {selected} {label} và đã ghi lý do vào audit trail."
                        st.rerun()
                    else:
                        st.error(result.error_message or "Chưa ghi được quyết định.")
        else:
            st.caption("Proposal đã có quyết định; không thể ghi đè trạng thái.")


def render(client, enabled=True):
    page_header("Hiệu quả & trình diễn", "Bằng chứng kiểm thử, dữ liệu vận hành và giả định kinh doanh — ba nguồn khác nhau.", "ĐO LƯỜNG & GIẢ ĐỊNH")
    operations, evidence, impact, demo, c5 = st.tabs(["V\u1eadn h\u00e0nh", "B\u00e1o c\u00e1o BTC", "T\u00e1c \u0111\u1ed9ng kinh doanh", "K\u1ecbch b\u1ea3n demo", "Proposal"])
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
    with c5:
        _c5(client)

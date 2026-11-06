"""Audio is an explicit HTTP upload, never a local ASR pipeline or fixture result."""
from datetime import date
from hashlib import sha256
from uuid import uuid4

import streamlit as st

from .client import ApiClient, ApiResult
from .components import empty_state, page_header


AUDIO_ERRORS = {
    "audio_pipeline_unavailable": "Endpoint đã có nhưng pipeline ASR/ITN #14 chưa sẵn sàng. Chưa có transcript hoặc kết quả trích xuất.",
    "upload_too_large": "Tệp vượt giới hạn dung lượng của API.",
    "request_too_large": "Upload vượt giới hạn dung lượng của API.",
    "validation_error": "Tệp hoặc metadata không hợp lệ. Kiểm tra ngày nghiệp vụ và dữ liệu upload.",
    "request_timeout": "Hết thời gian chờ phản hồi. Không có kết quả nhận dạng để hiển thị.",
    "network_error": "Không kết nối được backend. Kiểm tra cấu hình và khởi động FastAPI.",
    "unsupported_media_type": "API không hỗ trợ định dạng này.",
}


def _result_panel(result: ApiResult | None) -> None:
    st.subheader("Kết quả phân tích")
    if result is None:
        empty_state("Sẵn sàng nhận tệp", "Chọn ghi âm và nhấn xử lý. Văn bản và thực thể chỉ xuất hiện sau khi API trả kết quả hợp lệ.")
    else:
        message = AUDIO_ERRORS.get(result.error_code, result.error_message or "Chưa có contract kết quả audio hợp lệ để hiển thị.")
        st.error(message)
        if result.status_code is not None:
            st.caption(f"Phản hồi API · HTTP {result.status_code}")
    transcript, normalized, entities, uncertainties = st.tabs(["Transcript", "Chuẩn hoá / ITN", "Thực thể", "Điểm chưa rõ"])
    for tab, description in (
        (transcript, "Bản chép lời đã bảo vệ thông tin cá nhân."),
        (normalized, "Văn bản sau clean/normalize và ITN."),
        (entities, "Intent, giá trị thực thể và đoạn nguồn tương ứng."),
        (uncertainties, "Nội dung chưa đủ rõ để kết luận."),
    ):
        with tab:
            st.caption(description)
            st.write("Chưa có dữ liệu.")


def render(client: ApiClient, enabled: bool) -> None:
    page_header("Ghi âm", "Phân tích ghi âm offline · không tự chạy agent, công cụ nghiệp vụ hoặc ghi memory.", "API" if enabled else "CHỈ XEM")
    st.caption("Nhận dạng chưa sẵn sàng: endpoint hiện trả lỗi rõ ràng trong khi chờ bàn giao ASR/ITN #14. Giới hạn tải lên 10 MiB.")
    left, right = st.columns([1, 1.25], gap="large")
    with left:
        with st.container(border=True, key="audio-upload"):
            st.subheader("Tệp và nguồn")
            uploaded = st.file_uploader("Chọn tệp ghi âm", disabled=not enabled,
                help="Không gửi đường dẫn hoặc tên gốc lên API. Định dạng và codec do backend quyết định.", key="audio_file")
            data = uploaded.getvalue() if uploaded is not None and enabled else None
            fingerprint = sha256(data).hexdigest() if data is not None else None
            previous_fingerprint = st.session_state.get("audio_upload_fingerprint")
            if fingerprint != previous_fingerprint:
                st.session_state.pop("audio_action", None)
                st.session_state["audio_upload_fingerprint"] = fingerprint
            too_large = data is not None and len(data) > 10 * 1024 * 1024
            if data is not None:
                st.caption(f"Tệp đã chọn · {len(data):,} byte · tên gốc không được gửi lên API.")
                playback = st.checkbox("Cho phép nghe lại tệp trên trình duyệt", key=f"playback_{fingerprint}",
                    help="Chỉ phát sau khi chủ động bật. Âm thanh có thể chứa thông tin cá nhân.")
                if playback:
                    st.audio(data)
                if too_large:
                    st.error("Tệp vượt giới hạn 10 MiB. Hãy chọn tệp nhỏ hơn.")
            else:
                st.caption("Tệp chỉ được gửi khi nhấn nút xử lý. Không tự upload khi chuyển trang hoặc rerun.")
            st.warning("Chỉ upload lượt khách đã tách hoặc được mapping rõ. Không suy diễn lời nhân viên thành chỉ thị của khách.")
            with st.form("audio_processing_form"):
                business_day = st.date_input("Ngày nghiệp vụ", value=date.today())
                channels = {"hotline": "Hotline", "web_chat": "Web chat", "chat_fanpage": "Facebook", "zalo_oa": "Zalo"}
                channel = st.selectbox("Kênh", list(channels), format_func=channels.get)
                with st.expander("Thông tin phiên (tự tạo)"):
                    session_id = st.text_input("Mã phiên", value=st.session_state.setdefault("audio_session_id", f"audio-{uuid4().hex}"))
                    turn_id = st.text_input("Mã lượt", value=st.session_state.setdefault("audio_turn_id", f"turn-{uuid4().hex}"))
                submitted = st.form_submit_button("Xử lý ghi âm", type="primary", width="stretch",
                                                   disabled=not enabled or data is None or too_large)
    if submitted and enabled and data is not None and not too_large:
        metadata = {"session_id": session_id, "turn_id": turn_id,
                    "channel": channel, "call_date": business_day.isoformat()}
        with st.spinner("Đang gửi tệp đến perception API…"):
            result = client.audio(data=data, filename="uploaded-audio", metadata=metadata)
        st.session_state["audio_action"] = {"fingerprint": fingerprint, "metadata": metadata, "result": result}
    action = st.session_state.get("audio_action")
    result = action["result"] if enabled and action and action["fingerprint"] == fingerprint else None
    with right:
        with st.container(border=True, key="audio-results"):
            _result_panel(result)


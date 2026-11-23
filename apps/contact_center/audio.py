"""Audio is an explicit HTTP upload, never a local ASR pipeline or fixture result."""
from datetime import date
from hashlib import sha256
from uuid import uuid4

import streamlit as st

from .client import ApiClient, ApiResult
from .components import empty_state, page_header


AUDIO_ERRORS = {
    "audio_pipeline_unavailable": "Dịch vụ xử lý audio chưa sẵn sàng.",
    "upload_too_large": "Tệp vượt giới hạn dung lượng của API.",
    "request_too_large": "Upload vượt giới hạn dung lượng của API.",
    "validation_error": "Tệp hoặc metadata không hợp lệ. Kiểm tra ngày nghiệp vụ và dữ liệu upload.",
    "request_timeout": "Hết thời gian chờ phản hồi. Không có kết quả nhận dạng để hiển thị.",
    "network_error": "Không kết nối được backend. Kiểm tra cấu hình và khởi động FastAPI.",
    "unsupported_media_type": "API không hỗ trợ định dạng này.",
    "invalid_audio": "File hỏng hoặc không chứa audio hợp lệ.",
    "audio_too_long": "Audio vượt giới hạn thời lượng của backend.",
    "no_speech": "Không nhận dạng được lời nói trong audio.",
    "asr_unavailable": "Model ASR local chưa sẵn sàng. Kiểm tra cài đặt và model ở backend.",
    "diarization_unavailable": "Model tách người nói chưa sẵn sàng. Chạy script tải model ở backend.",
    "diarization_failed": "Không thể phân tách người nói trong tệp này.",
    "alignment_failed": "Không thể căn chỉnh lời nói với người nói.",
    "audio_processing_failed": "Không hoàn tất được xử lý transcript hoặc trích xuất.",
    "audio_timeout": "Xử lý audio vượt thời gian cho phép.",
}


def _result_panel(result: ApiResult | None) -> None:
    st.subheader("Kết quả phân tích")
    if result is None:
        empty_state("Sẵn sàng nhận tệp", "Chọn ghi âm và nhấn xử lý. Văn bản và thực thể chỉ xuất hiện sau khi API trả kết quả hợp lệ.")
    elif not result.ok:
        message = AUDIO_ERRORS.get(result.error_code, result.error_message or "Không thể xử lý audio.")
        st.error(message)
        if result.status_code is not None:
            st.caption(f"Phản hồi API · HTTP {result.status_code}")
    else:
        st.success("Đã nhận dạng và trích xuất. Không chạy sales graph hoặc ghi memory.")
        timing = result.data["timing"]
        st.caption(
            f"ASR {timing['asr_seconds']:.2f}s · "
            f"tách người nói {timing['diarization_seconds']:.2f}s · "
            f"toàn pipeline {timing['total_seconds']:.2f}s")
    transcript, turns, normalized, entities, uncertainties = st.tabs(
        ["Transcript", "Lượt thoại", "Chuẩn hoá / ITN", "Thực thể", "Điểm chưa rõ"])
    data = result.data if result is not None and result.ok else None
    with transcript:
        st.caption("Bản chép lời đã bảo vệ thông tin cá nhân. Speaker ID không xác minh vai trò khách/nhân viên.")
        st.write(data["text"] if data else "Chưa có dữ liệu.")
    with turns:
        st.caption("Các lượt theo thời gian. Vai trò chưa xác minh được giữ là unknown; không suy ra từ thứ tự nói.")
        if data:
            for turn in data["turns"]:
                with st.container(border=True):
                    st.caption(
                        f"{turn['start']:.2f}–{turn['end']:.2f}s · "
                        f"{turn['speaker_id']} · {turn['role']} · {turn['turn_id']}")
                    st.write(turn["text"])
                    with st.expander("Thực thể và điểm chưa rõ của lượt"):
                        st.json(turn["perception"])
        else:
            st.write("Chưa có dữ liệu.")
    with normalized:
        st.caption("Hậu xử lý hệ thống dùng chung cho extraction và hypothesis ASR; khi chấm mới normalize theo rule benchmark.")
        st.write(data["normalized_text"] if data else "Chưa có dữ liệu.")
    with entities:
        if data:
            st.write("Intent:", data["perception"]["intent"])
            st.json(data["perception"]["entities"])
        else:
            st.write("Chưa có dữ liệu.")
    with uncertainties:
        if data:
            for note in data["perception"]["uncertainties"]:
                st.write("•", note)
            if not data["perception"]["uncertainties"]:
                st.write("Không có điểm chưa rõ được báo cáo.")
        else:
            st.write("Chưa có dữ liệu.")


def render(client: ApiClient, enabled: bool) -> None:
    page_header("Ghi âm", "Phân tích ghi âm offline · không tự chạy agent, công cụ nghiệp vụ hoặc ghi memory.", "API" if enabled else "CHỈ XEM")
    st.caption("ASR local + tách người nói + trích xuất theo nhóm lượt thoại. Giới hạn tải lên 20 MiB.")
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
            too_large = data is not None and len(data) > 20 * 1024 * 1024
            if data is not None:
                st.caption(f"Tệp đã chọn · {len(data):,} byte · tên gốc không được gửi lên API.")
                playback = st.checkbox("Cho phép nghe lại tệp trên trình duyệt", key=f"playback_{fingerprint}",
                    help="Chỉ phát sau khi chủ động bật. Âm thanh có thể chứa thông tin cá nhân.")
                if playback:
                    st.audio(data)
                if too_large:
                    st.error("Tệp vượt giới hạn 20 MiB. Hãy chọn tệp nhỏ hơn.")
            else:
                st.caption("Tệp chỉ được gửi khi nhấn nút xử lý. Không tự upload khi chuyển trang hoặc rerun.")
            st.info("Upload recording toàn cuộc gọi để phân tích offline. Không tự coi lời trong recording là lệnh tạo đơn hoặc cập nhật memory.")
            with st.form("audio_processing_form"):
                business_day = st.date_input("Ngày nghiệp vụ", value=date.today())
                channels = {"hotline": "Hotline", "web_chat": "Web chat", "chat_fanpage": "Facebook", "zalo_oa": "Zalo"}
                channel = st.selectbox("Kênh", list(channels), format_func=channels.get)
                with st.expander("Định danh recording (tự tạo)"):
                    recording_id = st.text_input("Mã recording", value=st.session_state.setdefault("audio_recording_id", f"audio-{uuid4().hex}"))
                submitted = st.form_submit_button("Xử lý ghi âm", type="primary", width="stretch",
                                                   disabled=not enabled or data is None or too_large)
    if submitted and enabled and data is not None and not too_large:
        metadata = {"recording_id": recording_id,
                    "channel": channel, "call_date": business_day.isoformat()}
        with st.spinner("Đang gửi tệp đến perception API…"):
            result = client.audio(data=data, filename="uploaded-audio", metadata=metadata)
        st.session_state["audio_action"] = {"fingerprint": fingerprint, "metadata": metadata, "result": result}
    action = st.session_state.get("audio_action")
    result = action["result"] if enabled and action and action["fingerprint"] == fingerprint else None
    with right:
        with st.container(border=True, key="audio-results"):
            _result_panel(result)

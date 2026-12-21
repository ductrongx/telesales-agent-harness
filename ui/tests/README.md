# Kiểm thử giao diện

Từ thư mục gốc, chạy bộ test với Node.js. Không cần cài thư viện npm.

```sh
node ui/tests/run.cjs
```

[run.cjs](run.cjs) gọi từng nhóm kiểm thử và trả mã lỗi nếu có assertion thất bại. [harness.cjs](harness.cjs) mô phỏng DOM, mạng và EventSource. [fixtures.cjs](fixtures.cjs) cung cấp dữ liệu API. Bộ mặc định kiểm tra điều hướng, bàn giao, SSE, chat, hotline, lịch hẹn, Copilot, phản hồi và chế độ demo.

## Kiểm tra với backend thật

Dùng cơ sở dữ liệu thử riêng vì một số ca có thể cập nhật trạng thái phiên. Sau khi [cài đặt backend](../../docs/SETUP.md), chạy trong hai cửa sổ PowerShell.

**Cửa sổ chạy server**

```powershell
$env:API_CHAT_DB = '.local/ui-check/chat.sqlite3'
$env:API_MEMORY_DB = '.local/ui-check/memory.sqlite3'
$env:API_IMPROVEMENT_DB = '.local/ui-check/improvement.sqlite3'
$env:API_PORT = '8096'
uv run --no-sync python -m ecommerce_callcenter_agent.main
```

**Cửa sổ chạy test**

```powershell
$env:SUDO_API_BASE = 'http://127.0.0.1:8096'
node ui/tests/run.cjs
Remove-Item Env:SUDO_API_BASE
```

[live.test.cjs](live.test.cjs) chỉ được gọi khi có `SUDO_API_BASE`. Có thể đặt thêm `SUDO_TEST_STAFF` để chọn nhân viên, `SUDO_TEST_HANDOFF` và `SUDO_TEST_HANDOFF_CONV` cho phiên chờ bàn giao, `SUDO_TEST_PROPOSAL` cho đề xuất hoặc `SUDO_TEST_AUDIO` cho bản ghi thử. Các ca sử dụng dịch vụ thật có thể cần model và phát sinh chi phí.

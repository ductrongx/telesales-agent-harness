# Hướng dẫn đóng góp

## Tên branch

Dùng dạng `<type>/<mo-ta-ngan>`; viết thường, tiếng Anh và phân cách bằng dấu `-`.

- `feat/`: tính năng mới — `feat/customer-memory`
- `fix/`: sửa lỗi — `fix/identity-resolution`
- `docs/`: tài liệu — `docs/architecture`
- `refactor/`: cải tổ code, không đổi hành vi — `refactor/mcp-client`
- `test/`: bổ sung hoặc sửa test — `test/memory-policy`
- `chore/`: cấu hình, dependencies, tooling — `chore/setup-litellm`

## Commit message

Theo Conventional Commits: `<type>(<scope>): <description>`. Scope không bắt buộc; mô tả ngắn bằng tiếng Anh, dùng động từ và không chấm cuối câu.

```text
feat(memory): add customer profile persistence
fix(identity): handle shared phone numbers
docs: document model configuration
```

Dùng các type ở trên; mỗi commit tập trung vào một thay đổi. Với breaking change, thêm `!` trước dấu `:` và giải thích cách chuyển đổi trong phần thân commit.

## Pull request

- Tạo branch riêng từ nhánh đích; gửi PR để review.
- Tiêu đề PR: `<type>(<scope>): <description>`, cùng chuẩn commit message. Ví dụ: `feat(memory): add cross-session customer memory`.
- Nội dung PR dùng mẫu dưới đây; viết ngắn gọn, nêu kiểm tra thực sự đã chạy. Nếu chưa kiểm tra, ghi rõ lý do.
- Mỗi PR tập trung vào một mục tiêu; liên kết issue nếu có (`Closes #123` chỉ khi PR giải quyết hoàn toàn issue).
- Nếu có breaking change, thêm `!` vào tiêu đề và ghi rõ cách chuyển đổi trong mục Risks.
- Không commit `.env`, API key hoặc dữ liệu cá nhân chưa được bảo vệ.

```markdown
## Summary
- Thay đổi gì và vì sao.

## Verification
- Lệnh/kịch bản đã chạy và kết quả.

## Risks
- Rủi ro, breaking change hoặc cách chuyển đổi; ghi “Không” nếu không có.

## Related issue
- Closes #123 hoặc ghi “Không”.
```

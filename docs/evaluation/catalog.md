# Catalog M2

`btc` là profile mặc định với 40 SKU gốc và 96 mã biến thể. `extended` ghép thêm 60 sản phẩm synthetic, cho tổng cộng 100 SKU gốc. GitHub xác nhận `main` ở commit `165605f654759b265aaa3a1781a4745da5a8fa9f` khi audit.

## Tạo và chọn catalog

Chạy từ thư mục gốc của repo bằng Python trong môi trường dự án có PyYAML.

```powershell
python scripts/dataset/generate_catalog.py
```

```yaml
# configs/model.yaml
catalog:
  mode: btc
  generation:
    seed: 42
    synthetic_count: 60
```

Đặt `catalog.mode: extended` hoặc dùng biến môi trường cho tiến trình hiện tại. Khởi động lại API, agent và MCP sau khi đổi profile hoặc tạo lại catalog để các dịch vụ chạy cùng một bản dữ liệu.

```powershell
$env:ECCA_CATALOG_MODE = "extended"
python dataset/generation/generate_dataset.py --dry-run --full
Remove-Item Env:ECCA_CATALOG_MODE
```

Biến môi trường có ưu tiên cao hơn YAML. Thiếu `catalog.mode` thì chọn `btc`. Mode sai, file synthetic thiếu hoặc file synthetic được tạo từ nguồn BTC khác đều gây lỗi. Dùng `--seed` và `--output-dir` để thử seed khác trong thư mục riêng.

## Nguồn dữ liệu và tích hợp

| Thành phần | Nguồn và hành vi |
| --- | --- |
| Catalog provider | Đọc `dataset/btc/catalog/products.json`. Profile extended ghép thêm `dataset/generated/catalog/synthetic_products.json` sau khi kiểm tra hash của nguồn BTC. `products.json` trong thư mục generated là bản xuất gộp. |
| Product MCP, fuzzy search, resolver và tư vấn | Dùng cùng catalog. Resolver giữ ánh xạ mã biến thể về SKU gốc BTC. Fuzzy search tiếp tục áp dụng bộ lọc sản phẩm ngừng bán. |
| Commerce MCP | Dùng logic tham chiếu BTC với bộ fixture độc lập cho từng tiến trình. SKU synthetic lấy giá niêm yết và tồn kho ban đầu từ bản ghi synthetic. Promotion áp dụng theo đối tượng, ngành hàng và ngày như hiện tại. Đơn thử chỉ tồn tại trong tiến trình MCP. |
| Dataset generation | BTC tiếp tục dùng `Products.jsonl` trong seed. Extended lấy 100 bản ghi từ provider và giữ seed phiên, CRM, sự kiện tồn kho, KM và đơn hiện có. Output extended mặc định ở `dataset/generated/extended`. |
| Gán nhãn và đánh giá | Label oracle tra giá theo cùng snapshot. ASR SKU parser, voice correction, ITN, speech rules và simulator dùng catalog theo profile. Manifest ASR, voice và C.5 ghi mode và hash. |
| Cách ly dữ liệu | Cache phân giải, fuzzy index và bảng tra dùng mode và hash. SQLite chat/memory của extended dùng hậu tố `.extended-<hash>`. Dataset ghi `catalog_metadata.json`, còn pipeline gán nhãn đặt file này trong `_reviews`. Khi ghi tiếp, metadata hiện có phải khớp profile và hash. |

`Products.jsonl` có 40 bản ghi khớp catalog gốc. Hai workbook seed có cùng hash và mỗi workbook có 40 dòng SKU gốc trên sheet Products. Hash workbook hiện tại là `9672e776…`, còn validation report cũ ghi `c0f1794b…`. Workbook và report được giữ nguyên. Các tiện ích chuẩn bị seed BTC, build accent model và oracle benchmark BTC độc lập tiếp tục đọc dữ liệu BTC.

## Phương pháp và provenance

`configs/catalog_templates.json` version `1.0.0` định nghĩa template cho mỗi loại sản phẩm, tham khảo prototype `m2_synthetic_60_products.json`. Generator lấy mẫu brand, series, số model, thuộc tính, giá, tồn kho và thời hạn bảo hành bằng Python PRNG có seed. Quy tắc `SKU-{type}-{model}` lấy mã loại từ template. Các ràng buộc gồm kích thước, biên độ điều chỉnh và công suất tối thiểu theo dung tích. Mỗi loại có tối đa 100 lần thử. Generator báo lỗi nếu hết số lần thử mà chưa đủ sản phẩm.

Seed 42 cho 20 Gia dụng, 20 Thời trang và 20 Mẹ và bé. Manifest ghi mẫu và quyết định cho mỗi sản phẩm. Cả ba ứng viên bị loại ở seed 42 đều vướng ràng buộc công suất theo dung tích của máy xay thịt. Byte của nguồn và template được chuẩn hóa xuống dòng LF trước khi tính SHA-256 để dùng cùng hash trên các hệ điều hành.

| Kiểm tra tái lập | Kết quả |
| --- | --- |
| BTC SHA-256 | `ba8f86b5bf80d6570d2cc84649c66d12a2a7050c4622458af942b41232adc2cd` |
| Extended SHA-256, seed 42 | `48391729ae0c116e08ed2dfc6b0c860dea1306fe78413af5f26b48a3aed98f85` |
| Lặp seed 42 | Toàn bộ output generator trùng từng byte |
| Đổi seed sang 123 | Catalog khác, vẫn đạt 60 sản phẩm, phân bố 20/20/20 và mã duy nhất |

## Phân tích trùng SKU

Mỗi SKU mới được đối chiếu với 40 SKU gốc, 96 SKU biến thể BTC và các SKU synthetic đã nhận trước đó. Kiểm tra trùng tuyệt đối và trùng sau chuẩn hóa dùng toàn mã. Ba số đo tương đồng dùng phần sau tiền tố chung `SKU-`. Các ngưỡng nằm trong cấu hình template.

| Số đo | Điều kiện nhận | Quan sát seed 42 |
| --- | --- | --- |
| Levenshtein trên chuỗi nối liền | Khoảng cách ≥ 3 | Tối thiểu 4 |
| Jaccard trên tập token | Tương đồng ≤ 0,6 | Tối đa 0,3333 |
| Khoảng cách sau quy đổi âm | Khoảng cách ≥ 2 | Tối thiểu 2 |

Heuristic âm gom các chữ dễ nhầm như C/Q/K và F/V, quy các nguyên âm về một ký hiệu rồi thu gọn chữ lặp. Heuristic chưa được hiệu chuẩn bằng audio. Seed 42 có 9.930 cặp được chấp nhận, không có mã trùng, identity synthetic trùng hoặc lỗi cấu trúc sản phẩm.

## Kiểm thử catalog và nghiệp vụ

| Phạm vi | Quan sát |
| --- | --- |
| BTC mặc định | Bỏ biến override, tra được 40/40 SKU gốc và 96/96 mã biến thể qua commerce MCP. Resolver trả đúng SKU cha và dữ liệu biến thể. Commerce MCP và Product MCP không trả SKU synthetic thử. |
| Extended | Tra được 100/100 SKU gốc và 96/96 mã biến thể. Đối chiếu tồn kho, giá, khuyến mãi và ASR SKU chuẩn hóa với cả 60 SKU mới. Đã báo giá giỏ chứa một SKU BTC và một SKU synthetic, tạo một đơn synthetic rồi đọc lại qua commerce MCP. |
| Đường đọc phục vụ hội thoại | Catalog adapter trả đúng thuộc tính cho tư vấn. Product MCP, danh sách ứng viên tư vấn, ITN, tên sản phẩm trong voice và simulator đều nhận SKU thử khi bật extended. |
| Cách ly | Chuỗi `btc → extended → btc` trả về đúng catalog BTC và cache BTC. Tiến trình BTC sau không đọc được đơn synthetic. Đã kiểm tra cấu hình thiếu mode, mode sai và file extended thiếu. |

## Kiểm thử pipeline dataset

| Luồng | BTC mặc định | Extended |
| --- | --- | --- |
| Đọc seed và sinh hội thoại | CLI `--full --dry-run` đọc 40 sản phẩm từ `Products.jsonl`, chọn 62 khách và 260 phiên. | CLI `--full --dry-run` đọc 100 sản phẩm, chọn cùng 62 khách và 260 phiên. Một bản seed tạm đổi SKU đích của phiên `S001-1` sang SKU synthetic. Payload vai khách chứa SKU mới, payload vai tư vấn có đủ 100 sản phẩm và dry-run xử lý được phiên đó. Cùng bản seed tạm bị từ chối khi quay về BTC. |
| Gán nhãn test set | CLI dry-run chọn được 3/50 scenario public hiện có. | Với fixture tạm có nhắc SKU synthetic, label oracle lấy giá từ catalog extended và pipeline xuất một scenario qua model stub. Pipeline lưu metadata tại `test_set/_reviews/public/catalog_metadata.json`. |
| Xuất ground truth hotline | CLI dry-run chọn được `S001-1` và `S001-3`, dùng đường output tạm. | Với fixture tạm và model stub, exporter giữ đúng SKU synthetic trong entity và ghi metadata vào `asr/catalog_metadata.json`. |
| Cách ly output | Dry-run chạy tiếp bằng BTC sau khi gỡ override. BTC từ chối thư mục đã ghi metadata extended. | CLI từ chối ghi vào thư mục dataset BTC hiện có. Dry-run dùng seed tạm không tạo thư mục output. |

Chạy lại ba CLI với BTC mặc định trong PowerShell.

```powershell
Remove-Item Env:ECCA_CATALOG_MODE -ErrorAction SilentlyContinue
python scripts/dataset/generate_dataset.py --full --dry-run
python scripts/dataset/generate_label_test.py --references dataset/generated/testset.json --sample 3 --dry-run
python scripts/dataset/generate_ground_truth.py --dataset dataset/generated --output-dir .venv/m2-asr-dryrun --max-dialogues 2 --dry-run
```

Lượt kiểm tra giới hạn ground truth ở hai phiên dùng đường dẫn output riêng vì thư mục ground truth hiện có chứa nhiều phiên hơn giới hạn đó.

## Kết quả hồi quy

| Bộ test | Kết quả |
| --- | --- |
| Catalog, commerce, checkout, tư vấn, ASR entity và dataset | 356/357 đạt. Test `test_sku_and_order_id_require_identifier_form` kỳ vọng từ chối tên `AirPure X` ở trường SKU, còn mã chuẩn hóa trả `SKU-AP-X`. Lỗi đã tái hiện khi dùng hai module chuẩn hóa từ commit gốc. |
| Voice và simulator | 91/92 đạt. Test WebRTC `test_send_message_latency_with_two_calls_running` lỗi cả khi chạy riêng. Silero VAD dừng ở bước gọi `onnxruntime.SessionOptions` vì môi trường hiện tại thiếu thuộc tính này. Test chưa tới bước tra catalog. |
| Kiểm thử profile và fixture dataset | 7/7 đạt, gồm lookup toàn bộ biến thể qua MCP, giỏ hàng kết hợp và hai test dataset dùng fixture tạm. Bộ này chạy riêng và có các test profile đã nằm trong lượt hồi quy phía trên. |

## Artifact và giới hạn kiểm chứng

`dataset/generated/catalog/affected_artifacts.json` liệt kê dependency và các file cần tái tạo. Audit commit gốc tìm thấy `SKU-TEAM` trong generator cũ và bản catalog gộp cũ. Cả hai vị trí đã được cập nhật. Các workbook và seed JSONL hiện có không chứa mã đó. Dữ liệu BTC, ground truth, benchmark và audio được giữ nguyên.

Khi seed, template hoặc nguồn BTC đổi, chạy lại generator để cập nhật hai bản catalog, manifest, validation và CSV. Seed chính thức chưa có scenario nhắm vào SKU synthetic. Phần extended ở đây được kiểm chứng bằng fixture tạm, model stub và dry-run. Benchmark ASR đầy đủ nằm ngoài phạm vi lượt kiểm tra.

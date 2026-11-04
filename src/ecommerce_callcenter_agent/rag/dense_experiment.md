# Thử nghiệm độc lập: linked BM25, multilingual E5 và hybrid RRF

Thử nghiệm chạy thực tế ngày 03/11/2026 trên cùng 60 câu BTC, ngày nghiệp vụ 15/10/2026. Cả ba phương án dùng cùng index, cùng public projection, cùng tập ứng viên hợp lệ cho từng câu và **không gọi LLM**. Đây là tập phát triển đã từng dùng để phân tích hệ thống, không phải held-out.

## Kết quả và lựa chọn

| Phương án | Audit Recall@3 | Audit Recall@5 | Public Recall@5 | Multi-hop full@3 | Multi-hop full@5 | p50 / p95 |
|---|---:|---:|---:|---:|---:|---:|
| **Linked BM25** | 48/59 (81,4%) | 52/59 (88,1%) | 51/59 (86,4%) | 5/12 (41,7%) | **9/12 (75,0%)** | **13,76 / 17,24 ms** |
| E5 | 49/59 (83,1%) | 52/59 (88,1%) | 52/59 (88,1%) | 2/12 (16,7%) | 7/12 (58,3%) | 58,48 / 109,44 ms |
| Hybrid RRF | 49/59 (83,1%) | **54/59 (91,5%)** | **54/59 (91,5%)** | 4/12 (33,3%) | 7/12 (58,3%) | 81,68 / 105,40 ms |

Multi-hop full recall ở bảng này bằng nhau giữa audit và public. Các bảng by-type đầy đủ và ranking của từng câu ở [comparison.md](evaluation/retrieval_experiment/comparison.md); tử số/mẫu số của tất cả metrics chính thức ở phần [kiểm chứng metrics trong README](README.md#kiểm-chứng-đầy-đủ-metrics-btc).

**Giữ `linked` làm mặc định.** Nó đơn giản nhất, không cần model embedding, nhanh nhất trong lượt đo và lấy đủ nguồn cho nhiều câu multi-hop hơn: 9/12 so với 7/12. Hybrid tăng Recall@5 tổng thể và cả E5/hybrid đạt 25/25 câu single, 4/4 câu numeric theo Recall@5; nhưng mức tăng này không bù được sự giảm full recall multi-hop nếu mục tiêu cần đủ bằng chứng cho các câu nhiều bước. Không có phương án nào tốt nhất trên mọi tiêu chí.

Giữ `e5` và `hybrid` dưới dạng lựa chọn thử nghiệm, không đổi default hoặc tự chọn phương pháp theo câu hỏi/nhãn. Nếu một ứng dụng ưu tiên câu single/numeric và chấp nhận chi phí model, hybrid là cấu hình đáng thử tiếp trên tập mới. Không tuyên bố một lần đo trên 60 câu chứng minh chất lượng production hoặc chất lượng câu trả lời.

## Triển khai E5

- Model: `intfloat/multilingual-e5-small`, revision cố định `614241f622f53c4eeff9890bdc4f31cfecc418b3`.
- SHA256 của weights đã tải và kiểm tra: `1a55775f53449dac10a2bcbc312469fac40b96d53198c407081a831f81c98477`.
- Chạy CPU bằng Transformers/PyTorch, attention-mask mean pooling, chuẩn hóa L2, vector float32 384 chiều. Tính cosine bằng NumPy trên các vector đã chuẩn hóa.
- Mỗi passage bắt đầu bằng `passage: `, mỗi query bằng `query: `. Không dùng QA labels, đáp án hoặc qid trong encoder/search.
- Tối đa 512 token mỗi lần encode, tính cả prefix, tiêu đề và special tokens. Passage dài được chia thành các cửa sổ token chồng lấn 64 token; lặp lại tiêu đề mục an toàn trong mỗi cửa sổ. Điểm chunk là cosine cao nhất trong các cửa sổ.
- Các cửa sổ chỉ là chi tiết embedding nội bộ. Search luôn trả ID BTC gốc, không tạo `#window` ID, không nhân số phiếu của chunk dài trong RRF.
- Trong corpus thực của lượt này, các passage đều vừa giới hạn: cache có **102 projected variants / 102 windows**, ánh xạ về **99 ID canonical**. Overflow được kiểm thử bằng passage public kéo dài dùng tokenizer/model thật, cùng regression kiểm tra toàn bộ tail và ID mapping; không đưa passage test này vào cache benchmark.
- Query quá dài bị truncate ở 512 token. Các câu benchmark ngắn; không tune chiến lược truncate theo nhãn.

Hướng dẫn prefix, pooling và giới hạn token theo [model card chính thức của E5](https://huggingface.co/intfloat/multilingual-e5-small).

## Tập ứng viên và quyền/ngày

Tất cả phương pháp dùng chung hàm chọn ứng viên có sẵn: xác định ngày nghiệp vụ/đơn → áp dụng policy version và historical projection → lọc quyền. Các projected text thực tế được đưa vào cả BM25 và E5, kể cả BH-01 đổi theo ngày đơn hoặc LN-02 đã bỏ dòng sale tương lai. Không encode bản hiện hành rồi dùng vector đó thay cho một historical projection khác nội dung.

Public search không có ứng viên restricted. Luồng audit được phép có ID và tiêu đề an toàn của mục restricted, với `content=""`; E5 có thể encode tiêu đề metadata-only này, nhưng không bao giờ encode raw giá nhập, nhà cung cấp hoặc tỷ lệ giá sàn đã bị ingestion loại bỏ. Các ID audit không đi vào public hits hoặc prompt.

Script so sánh kiểm tra hash danh sách ID/title/projected-content/classification của từng câu giống nhau giữa ba phương pháp; khác pool là dừng so sánh. Ranking BM25 có thể không trả ứng viên điểm 0, trong khi dense vẫn chấm mọi ứng viên hợp lệ. Hybrid fusion dùng toàn bộ ranking của từng nhánh, không cắt top-5 trước RRF.

Giữ hành vi no-result hiện có cho query không còn token hoặc không có bất kỳ từ nào giao với corpus ứng viên. Đây là một gate toàn query, **không** lọc từng passage theo từ khóa. Nó bảo toàn regression OOV hiện tại, nhưng hạn chế những câu diễn đạt hoàn toàn không có từ chung; chưa đo ngưỡng abstain theo cosine.

## Hybrid Reciprocal Rank Fusion

Nhánh lexical là **linked BM25 hiện có**; nhánh dense là E5. Với thứ hạng bắt đầu từ 1:

```text
RRF(chunk) = 1 / (60 + rank_linked) + 1 / (60 + rank_e5)
```

Một nhánh không trả chunk thì đóng góp 0. Hai nhánh có trọng số bằng nhau; khử trùng ID trước khi gộp. Không dùng trực tiếp thang điểm BM25/cosine để cộng. Nếu điểm fusion bằng nhau, sắp theo chunk ID để giữ thứ tự xác định. Không có reranker, query rewriting, Chroma hay FAISS.

## Cache persistent và invalidation

Cache NumPy `.npz` nằm cạnh index ở `e5-cache/<cache-key>.npz`. Identity gồm hash **bytes index thực tế**, hash corpus, parser version, model/revision và cấu hình encode/pooling/window cùng phiên bản thư viện. Vì vậy rebuild thay tài liệu, xóa chunk, đổi projection index hoặc đổi model/config tạo namespace cache mới.

Trong mỗi cache, passage variant có khóa từ canonical ID + title + projected content + classification. Cùng một BH-01 ở bản hiện hành và historical projection có hai khóa khác nhau. Khi search chỉ các ứng viên hợp lệ của lượt đó mới được lấy vector; các vector của lượt/ngày khác không trở thành ứng viên mới.

Artifact chứa vector, hash, row mapping và token spans, không lưu raw passage. Ghi file tạm rồi thay bằng `os.replace`, load với `allow_pickle=False`, kiểm shape/norm/row mapping. Cache hỏng được dựng lại. Có lock trong một process; các writer khác process có thể ghi đè snapshot nguyên tử, làm mất một số cache hits nhưng không cấp quyền cho nội dung hoặc trả chunk đã xóa từ index mới.

Hai run E5/hybrid được báo cáo đều load cache đã có. Thời gian chuẩn bị bao gồm load model, kiểm cache và chuẩn bị các projection theo câu hỏi; không được trình bày là thời gian cold-build. Query vectors không được lưu cache hay precompute trước timer.

## Cách chạy lại

Dependencies được tách thành extra `rag-e5`; linked không import NumPy, Torch hoặc Transformers khi tìm kiếm:

```powershell
uv sync --locked --extra rag-e5
uv run --extra rag-e5 python scripts/compare_rag_retrieval.py
```

Hoặc gọi riêng qua API/CLI hiện có:

```python
from ecommerce_callcenter_agent.rag import PolicySearch, PolicyContext

search = PolicySearch("outputs/rag/index.json", method="e5")  # hoặc "hybrid"
result = search.search_policy(
    "Thời hạn đổi trả", context=PolicyContext("2026-10-15"), top_k=5,
)
```

```powershell
uv run --extra rag-e5 python scripts/eval_rag.py --method e5 --warmup --out outputs/rag/e5
uv run --extra rag-e5 python scripts/eval_rag.py --method hybrid --warmup --out outputs/rag/hybrid
```

`--warmup` chuẩn bị các projected passage variants trước timer. Model init và passage preparation được báo riêng; query encoding vẫn nằm trong latency. Tất cả run so sánh tuần tự, process riêng, 1 worker, top-k=5, dùng cùng BTC scorer nguyên bản. Không truyền `--live-model`.

Trong môi trường Windows managed của lượt chạy này, ACL chặn sửa environment hiện có và temporary directories của một số thư viện. Đã tạo venv riêng tại `outputs/rag/retrieval-experiment/venv` rồi cài NumPy 2.5.4, Torch 2.15.0 CPU, Transformers 4.57.6. Không cập nhật environment chạy agent hiện có. Lock bổ sung extra và resolver chọn Hugging Face Hub 0.36.2 / Tokenizers 0.22.2 tương thích Transformers 4.x, thay các pin 2.4.0 / 0.23.3 trước đó.

CDN tải weights có lỗi trust store với Requests trong môi trường này. Weights và tokenizer được tải qua HTTPS bằng system trust store, đối chiếu hash với metadata của đúng revision; không tắt TLS verification. Benchmark sau đó chạy offline từ cache đã xác minh.

Lệnh benchmark thực tế sau khi chuẩn bị environment/model:

```powershell
$env:HF_HUB_OFFLINE='1'
$env:TOKENIZERS_PARALLELISM='false'
outputs\rag\retrieval-experiment\venv\Scripts\python.exe -X utf8 scripts/compare_rag_retrieval.py --out outputs/rag/retrieval-experiment
```

## Bằng chứng, kiểm thử và giới hạn

- [comparison.md](evaluation/retrieval_experiment/comparison.md): metrics audit/public, by-type, latency và top-5 từng câu.
- [ranking_differences.json](evaluation/retrieval_experiment/ranking_differences.json): đủ 60 câu, vị trí vào/ra top-5, hit/full-recall trước/sau cho cả audit và public.
- [comparison.json](evaluation/retrieval_experiment/comparison.json): kết quả máy đọc được; từng thư mục linked/e5/hybrid có report, results và diagnostics.
- [linked_preservation.json](evaluation/retrieval_experiment/linked_preservation.json): output linked khớp **từng byte** với 60 kết quả trích dẫn cũ, gồm ID/ranking, câu trả lời và abstain.
- Tests offline kiểm cache invalidation/reuse/corruption, raw restricted, projection theo ngày, no-result, canonical mapping, token windows và RRF xác định. Tests integration riêng dùng E5 thật, không fake encoder.
- Đã pass **66 test IDs khác nhau**: lượt RAG/E5 có 44 tests (gồm 4 integration E5 thật), lượt baseline/contract/guard/metrics audit có 51 tests; hai lượt trùng 29 tests RAG gốc. Raw logs E5/baseline đã lưu trong [Drive backup theo README tổng hợp](../../../docs/rag-system-guide.md), không giữ các bản log trùng trong source; [verification.json](evaluation/retrieval_experiment/verification.json) vẫn được giữ để review.
- Đã tính lại toàn bộ 7 report bằng scorer BTC không chỉnh sửa; các metric chính thức đều khớp. [Audit đầy đủ](evaluation/metrics_audit.md) ghi cả tử số/mẫu số và giới hạn review phiên bản.

Chạy tests offline với extra đã cài:

```powershell
uv run --extra rag-e5 python -m unittest tests.test_rag tests.test_rag_retrieval -v
```

Chạy thêm integration model thật sau khi benchmark để không làm nhiễu latency:

```powershell
$env:HF_HUB_OFFLINE='1'
$env:RAG_E5_INTEGRATION_INDEX='C:\sudo\ecommerce-callcenter-agent\outputs\rag\retrieval-experiment\index.json'
outputs\rag\retrieval-experiment\venv\Scripts\python.exe -X utf8 -m unittest tests.test_rag tests.test_rag_retrieval -v
```

Các câu hỏi/đáp án/labels chỉ dùng ở phía eval và phân tích ranking differences. Không sửa ingestion, 99 ID BTC, policy applicability, pipeline trả lời, agent graph, scorer hoặc labels. Chưa có review answer-level version accuracy mới cho các run trích dẫn E5/hybrid; không dùng Recall nhóm version_conflict thay cho review đó.

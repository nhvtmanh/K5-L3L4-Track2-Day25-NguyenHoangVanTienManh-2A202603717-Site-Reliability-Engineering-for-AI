# Báo cáo Day 25: SRE cho dịch vụ LLM

Họ tên: Nguyễn Hoàng Văn Tiến Mạnh

MSSV: 2A202603717

Máy đo:

- CPU: AMD Ryzen 5 5600H with Radeon Graphics
- Số lõi vật lý (Physical Cores): 6
- Số luồng logic (Logical Processors): 12
- OS: Microsoft Windows 11 Home Single Language (64-bit)
- OS Version: 10.0.22631 (Build 22631)
- Python: 3.14.8 ([meta.python trong baseline.json](../results/baseline.json))

Mọi số liệu dẫn kèm đường dẫn tệp trong `results/`.

## Phần A: SLI, SLO và baseline

**A1.** SLI đã chọn và lý do tách TTFT/TPOT:

- **Latency SLI:** p95 TTFT (Time To First Token), với SLO ≤ 800 ms.
- **Availability SLI:** Success Rate, với SLO ≥ 99%.

TTFT đo thời gian từ khi gửi request đến khi nhận được token đầu tiên, phản ánh độ trễ mà người dùng phải chờ trước khi hệ thống bắt đầu phản hồi. TPOT (Time Per Output Token) đo thời gian trung bình để sinh mỗi token tiếp theo, phản ánh tốc độ sinh nội dung sau khi phản hồi đã bắt đầu.

Cần theo dõi riêng TTFT và TPOT vì chúng phản ánh hai giai đoạn xử lý khác nhau. TTFT cao khiến người dùng phải chờ lâu trước khi nhận được phản hồi, trong khi TPOT cao khiến nội dung được sinh ra chậm. Việc gộp hai chỉ số sẽ gây khó khăn trong việc xác định nguyên nhân gây ra độ trễ và lựa chọn phương án tối ưu phù hợp.

Kết quả baseline thực tế ([results/baseline.json](../results/baseline.json)):

- Tổng số request: 137.
- HTTP 200: 137/137.
- Success Rate: 100%.
- Good Rate: 100%.
- TTFT p50: 126.6 ms.
- TTFT p95: 191.5 ms.
- TTFT p99: 286.5 ms.
- TPOT p50: 8.46 ms.
- TPOT p95: 8.58 ms.

Kết luận: p95 TTFT = 191.5 ms ≤ 800 ms và Success Rate = 100% ≥ 99%. Hệ thống đáp ứng cả hai điều kiện SLO (`meets_slo: true`) trong lần chạy baseline. [Kết quả và ngưỡng SLO trong baseline.json](../results/baseline.json)

**A2.** p95 TTFT tự tính và so với [results/baseline.json](../results/baseline.json):

Đọc dữ liệu từ [results/baseline.requests.jsonl](../results/baseline.requests.jsonl), lọc các request có HTTP status 200 và TTFT khác null, sau đó sắp xếp các giá trị TTFT theo thứ tự tăng dần.

Công thức xác định vị trí p95 theo phương pháp tính của bài lab:

`index = min(n - 1, int(0.95 * n))`

Với 137 mẫu TTFT hợp lệ:

`index = min(136, int(0.95 * 137)) = 130`

Kết quả kiểm chứng từ [log request gốc](../results/baseline.requests.jsonl) và [kết quả tổng hợp](../results/baseline.json). p95 tự tính là `ttft_sorted[index]`. Sai lệch là `abs(p95_tự_tính - p95_baseline)`.

| Chỉ số                                                           |  Kết quả |
| ---------------------------------------------------------------- | -------: |
| Tổng số request                                                  |      137 |
| Số mẫu TTFT hợp lệ                                               |      137 |
| P95 index (zero-based)                                           |      130 |
| p95 TTFT tự tính                                                 | 191.5 ms |
| p95 TTFT trong [results/baseline.json](../results/baseline.json) | 191.5 ms |
| Sai lệch                                                         |   0.0 ms |
| Verification                                                     |     PASS |

Kết luận: p95 TTFT tính lại từ [log request gốc](../results/baseline.requests.jsonl) khớp hoàn toàn với giá trị trong [baseline.json](../results/baseline.json), xác nhận tính nhất quán của metric tổng hợp theo phương pháp tính percentile đã sử dụng.

**A3.** Error budget 30 ngày (phút, số request lỗi ở 300 req/phút):
Các số dưới đây là kết quả tính theo công thức, dựa trên SLO 99%, cửa sổ 30 ngày và giả định lưu lượng đều 300 request/phút trong [đề bài A3](../docs/GUIDE.md#phần-a-sli-slo-và-baseline-cp1).

Với Availability SLO = 99% trong khoảng thời gian 30 ngày:

- Error Budget Rate = 100% - 99% = 1%.
- Tổng thời gian = 30 × 24 × 60 = 43.200 phút.
- Error Budget theo thời gian = 43.200 × 1% = 432 phút, tương đương 7 giờ 12 phút.

Giả sử lưu lượng phân bố đều ở mức 300 request/phút:

- Tổng số request trong 30 ngày = 43.200 × 300 = 12.960.000 request.
- Error Budget theo request = 12.960.000 × 1% = 129.600 request lỗi.

Kết luận: Với Availability SLO 99%, hệ thống được phép có tối đa 129.600 request thất bại trong 30 ngày, tương đương 432 phút ngừng phục vụ hoàn toàn nếu lưu lượng được phân bố đều ở mức 300 request/phút.

## Phần B: Resilience dưới chaos

**B1.** Bảng trước/sau theo từng hook:

Mỗi ô thể hiện Success Rate / p95 TTFT / Amplification.

| Thay đổi policy                                                                  | `errors`                   | `outage`                 | `ratelimit`                  |
| -------------------------------------------------------------------------------- | -------------------------- | ------------------------ | ---------------------------- |
| Starter ([evidence](../results/before/chaos.json))                               | 76,81% / 163,2 ms / 1,000× | 0% / N/A / 1,000×        | 85,19% / 198,3 ms / 1,000×   |
| `is_retryable` ([evidence](../results/retryable/chaos.json))                     | 76,81% / 155,0 ms / 1,000× | 0% / N/A / 1,000×        | 85,19% / 179,8 ms / 1,000×   |
| `backoff_delay` ([evidence](../results/backoff/chaos.json))                      | 76,81% / 157,2 ms / 1,000× | 0% / N/A / 1,000×        | 85,19% / 167,6 ms / 1,000×   |
| `CircuitBreaker` ([evidence](../results/circuit-breaker/chaos.json))             | 76,81% / 161,0 ms / 1,000× | 0% / N/A / 0,130×        | 85,19% / 169,4 ms / 1,000×   |
| `max_attempts = 2` ([evidence](../results/max-attempts/chaos.json))              | 94,20% / 197,7 ms / 1,232× | 0% / N/A / 0,203×        | 88,89% / 1.134,4 ms / 1,198× |
| `fallback_model = "fallback-small"` ([evidence](../results/fallback/chaos.json)) | 100% / 162,5 ms / 1,290×   | 100% / 90,9 ms / 1,203×  | 88,89% / 1.126,7 ms / 1,284× |
| Loại `429` khỏi retry allowlist ([evidence](../results/no-retry-429/chaos.json)) | 100% / 169,2 ms / 1,290×   | 100% / 105,7 ms / 1,203× | 85,19% / 178,5 ms / 1,074×   |

Nhận xét:

- `is_retryable` và `backoff_delay` chưa tạo ra tác động thực tế trong hai lượt đo đầu vì `max_attempts = 1`, nên gateway chưa thực hiện retry. Chênh lệch TTFT giữa các lượt đo không thể quy trực tiếp cho hai thay đổi này.
- Circuit Breaker với ngưỡng 5 lỗi liên tiếp và cooldown 2 giây giúp giảm số lượt gọi provider trong `outage` từ 69 xuống 9, tương đương 86,96%, và giảm amplification từ 1,000× xuống 0,130×. Success Rate vẫn bằng 0% do chưa có fallback. Nguồn: [Starter](../results/before/chaos.json), [Circuit Breaker](../results/circuit-breaker/chaos.json).
- `max_attempts = 2` cho phép một lượt gọi ban đầu và tối đa một lượt retry trên mỗi model. Trong `errors`, Success Rate tăng từ 76,81% lên 94,20%, trong khi p95 TTFT tăng từ 161,0 ms lên 197,7 ms, vẫn dưới ngưỡng 800 ms. Nguồn: [Circuit Breaker](../results/circuit-breaker/chaos.json), [Max Attempts](../results/max-attempts/chaos.json).
- Fallback sang `fallback-small` giúp Success Rate của cả `errors` và `outage` đạt 100%. Trong `outage`, breaker hạn chế gọi primary đang gặp sự cố, còn fallback duy trì khả năng phục vụ. Nguồn: [Fallback](../results/fallback/chaos.json).
- Cấu hình cuối cùng loại HTTP 429 khỏi retry allowlist, giúp giảm p95 TTFT trong `ratelimit` xuống 178,5 ms, đồng thời duy trì Success Rate 100% trong `errors` và `outage`. Nguồn: [No Retry 429](../results/no-retry-429/chaos.json).

Cấu hình policy cuối cùng:

- Primary model: `main-large`.
- Fallback model: `fallback-small`.
- Maximum attempts: 2 lượt trên mỗi model.
- Exponential backoff với full jitter: base delay 50 ms, jitter cap 200 ms.
- Circuit Breaker failure threshold: 5 lỗi liên tiếp.
- Circuit Breaker cooldown: 2 giây.
- Retryable statuses: 408, 500, 502, 503, 504.

Base delay 50 ms giúp giãn các lượt retry sớm, trong khi jitter cap 200 ms giới hạn thời gian chờ do policy tự chọn. Hook vẫn ưu tiên Retry-After khi được cung cấp, nhưng không thể bảo đảm deadline TTFT vì không có thông tin về thời gian đã trôi qua hoặc ngân sách thời gian còn lại.

Ngưỡng breaker 5 lỗi và cooldown 2 giây được giữ nguyên vì kết quả thực nghiệm cho thấy breaker có thể giảm đáng kể số lượt gọi upstream trong outage. Giới hạn hai attempts giúp cải thiện khả năng phục hồi lỗi tạm thời mà vẫn kiểm soát amplification. Fallback được sử dụng để duy trì availability khi primary không thể phục vụ.

Đối chiếu cấu hình cuối với R2:

| Tiêu chí             | Yêu cầu | Kết quả |
| -------------------- | ------: | ------: |
| Errors Success Rate  |   ≥ 97% |    100% |
| Outage Success Rate  |   ≥ 95% |    100% |
| Errors Amplification |  ≤ 1,6× |  1,290× |
| Outage Amplification |  ≤ 1,6× |  1,203× |

Cấu hình cuối đáp ứng toàn bộ ngưỡng định lượng của R2 trong lượt đo. Nguồn: [Final Policy Evidence](../results/no-retry-429/chaos.json).

**B2.** Status được retry và lý do:

Policy cuối cùng sử dụng allowlist gồm các HTTP status có khả năng là lỗi tạm thời.

| HTTP status                 | Retry | Lý do                                                                       |
| --------------------------- | ----- | --------------------------------------------------------------------------- |
| 408 — Request Timeout       | Có    | Lỗi timeout có thể chỉ xảy ra tạm thời.                                     |
| 500 — Internal Server Error | Có    | Lỗi xử lý phía server có thể phục hồi ở lần thử tiếp theo.                  |
| 502 — Bad Gateway           | Có    | Lỗi giao tiếp với upstream có thể chỉ xảy ra tạm thời.                      |
| 503 — Service Unavailable   | Có    | Upstream có thể tạm thời không khả dụng hoặc quá tải.                       |
| 504 — Gateway Timeout       | Có    | Upstream có thể phản hồi thành công ở lần thử tiếp theo.                    |
| 400 — Bad Request           | Không | Gửi lại cùng payload thường lặp lại lỗi request.                            |
| 401 — Unauthorized          | Không | Retry với cùng thông tin xác thực thường không giải quyết được lỗi.         |
| 403 — Forbidden             | Không | Retry không làm thay đổi quyền truy cập.                                    |
| 404 — Not Found             | Không | Retry cùng yêu cầu thường không khắc phục được tài nguyên không tồn tại.    |
| 429 — Too Many Requests     | Không | Retry-After từ 1 giây đã vượt ngưỡng TTFT 800 ms chỉ riêng ở thời gian chờ. |

HTTP 429 ban đầu được đưa vào retry allowlist, nhưng sau khi đo thực nghiệm, status này được loại bỏ để ưu tiên latency SLO và Good Rate.

Việc không retry HTTP 429 chỉ áp dụng cho các lượt thử tiếp theo trên cùng model. Theo contract của gateway, hệ thống vẫn có thể chuyển sang fallback sau khi primary trả HTTP 429.

Nguồn minh chứng cho quyết định loại HTTP 429:
[Fallback](../results/fallback/chaos.json) và
[No Retry 429](../results/no-retry-429/chaos.json).

**B3.** Đánh đổi `retry-after` với TTFT ở `ratelimit`:

So sánh cấu hình có retry HTTP 429 với cấu hình cuối cùng không retry HTTP 429:

| Metric         | Có retry 429 (Fallback) | Không retry 429 |             Thay đổi |
| -------------- | ----------------------: | --------------: | -------------------: |
| Requests       |                      81 |              81 |                    0 |
| Success Rate   |                  88,89% |          85,19% | -3,70 điểm phần trăm |
| Good Rate      |                  81,48% |          85,19% | +3,71 điểm phần trăm |
| p95 TTFT       |              1.126,7 ms |        178,5 ms |            -948,2 ms |
| Provider Calls |                     104 |              87 |                  -17 |
| Amplification  |                  1,284× |          1,074× |              -0,210× |
| HTTP 200       |                      72 |              69 |                   -3 |
| HTTP 429       |                       9 |              12 |                   +3 |

Nguồn:

- [Có retry 429](../results/fallback/chaos.json).
- [Không retry 429](../results/no-retry-429/chaos.json).

Khi retry HTTP 429, gateway thực hiện backoff dựa trên Retry-After do provider trả về. Với Retry-After từ 1 giây, riêng thời gian chờ đã vượt ngưỡng TTFT 800 ms. Kết quả thực nghiệm cho thấy cấu hình có retry 429 đạt Success Rate cao hơn, nhưng p95 TTFT tăng lên 1.126,7 ms và Good Rate giảm xuống 81,48%.

Trong lượt đo có retry 429, có 72 request thành công, nhưng chỉ 66 request thành công trong ngưỡng TTFT 800 ms. Sáu request thành công sau retry đều vượt ngưỡng này.

Nguồn: [Fallback request logs](../results/fallback/chaos-ratelimit.requests.jsonl).

Sau khi loại HTTP 429 khỏi retry allowlist, p95 TTFT giảm 948,2 ms xuống còn 178,5 ms, Good Rate tăng 3,71 điểm phần trăm và số lượt gọi provider giảm từ 104 xuống 87.

Cấu hình này chấp nhận giảm ba request thành công và tăng ba phản hồi HTTP 429, nhưng số request vừa thành công vừa đạt ngưỡng TTFT tăng từ 66 lên 69.

Gateway vẫn có thể chuyển sang fallback sau HTTP 429. Log ghi nhận sáu request kết thúc bằng HTTP 429 sau hai lượt gọi provider. Fallback share bằng 0% vì không có request nào thành công qua fallback trong kịch bản này. Primary và fallback sử dụng chung hạn mức theo API key, nên chuyển model không giải quyết được giới hạn lưu lượng chung.

Nguồn:

- [No Retry 429 request logs](../results/no-retry-429/chaos-ratelimit.requests.jsonl).
- [No Retry 429 spans](../results/no-retry-429/chaos-ratelimit.spans.jsonl).

Quyết định cuối cùng: không retry HTTP 429 trên cùng model, giữ `max_attempts = 2` và fallback `fallback-small`. Lựa chọn này ưu tiên Good Rate, latency SLO và hạn chế tải bổ sung lên upstream, chấp nhận giảm Success Rate trong kịch bản ratelimit.

Cấu hình cuối vẫn duy trì Success Rate 100% trong cả errors và outage, đồng thời đáp ứng toàn bộ ngưỡng định lượng R2.

Nguồn: [Final Policy Evidence](../results/no-retry-429/chaos.json).

## Phần C: Công bằng giữa tenant và load shedding

**C1.** Cách chọn `tenant_rate_per_s`, `tenant_burst`:

Provider có 6 processing slots, mỗi slot được giữ từ khi bắt đầu xử lý request đến khi hoàn thành streaming. Với TTFT danh nghĩa 120 ms, TPOT danh nghĩa 8 ms và 32 output tokens, thời gian giữ một slot được ước tính:

`T_slot = 120 + (32 - 1) × 8 = 368 ms = 0,368 giây`

Capacity lý tưởng của provider:

`Capacity = 6 / 0,368 ≈ 16,3 req/s`

Capacity vận hành ước tính của bài lab là khoảng 15 req/s. Trong fairness workload, tenant `shop` gửi 5 req/s và tenant `noisy` gửi 30 req/s, tạo tổng offered load 35 req/s, vượt khả năng phục vụ của hệ thống.

Nguồn: [Provider implementation](../vlab/provider.py#L165) và [Fairness workload](../lab.py#L221).

Cấu hình admission control được lựa chọn:

| Tham số             |   Giá trị |
| ------------------- | --------: |
| `tenant_rate_per_s` | 6,0 req/s |
| `tenant_burst`      |         3 |
| `max_inflight`      |        12 |

Lý do lựa chọn:

- `tenant_rate_per_s = 6.0`: cao hơn lưu lượng trung bình 5 req/s của `shop`, tạo khoảng dự phòng 1 req/s. Khi cả hai tenant sử dụng hết quota, tổng lưu lượng là 12 req/s, tương đương khoảng 80% capacity vận hành ước tính. Điều này giúp hạn chế `noisy` chiếm dụng tài nguyên chung.
- `tenant_burst = 3`: cho phép mỗi tenant gửi tối đa ba request liên tiếp từ bucket đầy, giúp hấp thụ các đợt tăng tải ngắn mà không tạo hàng đợi quá lớn.
- `max_inflight = 12`: với 6 processing slots, ngưỡng này tương ứng khoảng 6 request đang được phục vụ và 6 request đang chờ trong mô hình đơn giản. Đây là lớp bảo vệ bổ sung nhằm hạn chế số request đang xử lý tại gateway. Tuy nhiên, `inflight` còn bao gồm thời gian chờ retry và fallback, nên cấu hình này không bảo đảm tuyệt đối TTFT.

Token Bucket được triển khai riêng cho từng tenant, khởi tạo đầy, nạp token dựa trên thời gian đã trôi qua bằng monotonic clock và giới hạn số token tối đa bằng burst. Mỗi request được bucket chấp nhận tiêu thụ một token. `threading.Lock` bảo đảm quá trình refill, kiểm tra và trừ token được thực hiện nguyên tử giữa các thread sử dụng cùng bucket.

Kết quả thực nghiệm sau khi triển khai Token Bucket cho thấy `shop.good_rate` đạt 100% và p95 TTFT đạt 176,8 ms. Sau khi bổ sung Load Shedding, `shop.good_rate` vẫn đạt 100%, đáp ứng ngưỡng R3 yêu cầu tối thiểu 90%.

Minh chứng:

- [Token Bucket benchmark](../results/token-bucket/fairness.json).
- [Load Shedding benchmark](../results/load-shedding/fairness.json).
- [Policy implementation](policy.py).

**C2.** 503 sớm so với xếp hàng, số `shop`/`noisy` trước và sau:

Kết quả thực nghiệm qua ba giai đoạn:

| Lượt đo       | Tenant  | Requests | Success Rate | Good Rate |   p95 TTFT |
| ------------- | ------- | -------: | -----------: | --------: | ---------: |
| Before        | `shop`  |       36 |         100% |    11,11% | 9.860,2 ms |
| Before        | `noisy` |      305 |       90,82% |     6,23% | 9.779,9 ms |
| Token Bucket  | `shop`  |       36 |         100% |      100% |   176,8 ms |
| Token Bucket  | `noisy` |      305 |       20,33% |    20,33% |   158,0 ms |
| Load Shedding | `shop`  |       36 |         100% |      100% |   179,2 ms |
| Load Shedding | `noisy` |      305 |       20,33% |    20,33% |   156,1 ms |

Nguồn số liệu:

- [Before](../results/before/fairness.json).
- [Token Bucket](../results/token-bucket/fairness.json).
- [Load Shedding](../results/load-shedding/fairness.json).

So sánh trước khi triển khai admission control và cấu hình cuối cùng:

| Metric          |     Before |    After |              Thay đổi |
| --------------- | ---------: | -------: | --------------------: |
| Shop Good Rate  |     11,11% |     100% | +88,89 điểm phần trăm |
| Shop p95 TTFT   | 9.860,2 ms | 179,2 ms |           -9.681,0 ms |
| Noisy Good Rate |      6,23% |   20,33% | +14,10 điểm phần trăm |
| Noisy p95 TTFT  | 9.779,9 ms | 156,1 ms |           -9.623,8 ms |

Trước khi triển khai admission control, mặc dù toàn bộ 36 request của `shop` đều thành công, chỉ có 4 request đáp ứng ngưỡng TTFT 800 ms. Lưu lượng lớn từ `noisy` gây cạnh tranh tài nguyên và làm tăng thời gian chờ trong hàng đợi, ảnh hưởng đến chất lượng phục vụ của cả hai tenant.

Sau khi triển khai Token Bucket, gateway từ chối 243/305 request của `noisy`, tương đương 79,67%, bằng HTTP 429 với `reason=tenant_rate_limit` và `attempts=0`. Những request này bị từ chối trước khi gọi provider, giúp giảm tải upstream. Toàn bộ 36 request của `shop` đều thành công trong ngưỡng TTFT 800 ms.

Số request bị từ chối tại gateway:

| Lượt đo       | Gateway rate limit (429) | Load shedding (503) |
| ------------- | -----------------------: | ------------------: |
| Before        |                        0 |                   0 |
| Token Bucket  |                      243 |                   0 |
| Load Shedding |                      243 |                   0 |

Minh chứng:

- [Before request logs](../results/before/fairness.requests.jsonl).
- [Token Bucket request logs](../results/token-bucket/fairness.requests.jsonl).
- [Load Shedding request logs](../results/load-shedding/fairness.requests.jsonl).

Load Shedding được triển khai bằng điều kiện:

`inflight >= CONFIG["max_inflight"]`

Khi số request đang xử lý đạt ngưỡng 12, gateway từ chối request mới bằng HTTP 503 với `reason=shed` và `attempts=0`, thay vì tiếp tục đưa request vào hàng đợi.

Trả HTTP 503 sớm giúp hạn chế hàng đợi tăng không kiểm soát, bảo vệ tài nguyên hệ thống và giảm nguy cơ các request đã được tiếp nhận phải chờ quá ngưỡng TTFT 800 ms. Cơ chế này chấp nhận từ chối một phần request mới để duy trì chất lượng phục vụ cho các request đang xử lý.

Kiểm thử có kiểm soát xác nhận gateway trả HTTP 503 tại ngưỡng concurrency, không gọi provider đối với request bị shed và tiếp tục nhận request khi `inflight` giảm.

Tuy nhiên, trong fairness benchmark cuối cùng không phát sinh HTTP 503 vì Token Bucket đã kiểm soát hiệu quả tải đầu vào. Do đó, sự cải thiện Good Rate và TTFT chủ yếu đến từ Token Bucket; không thể quy chênh lệch TTFT giữa hai lượt đo cuối cho Load Shedding.

Ngoài ra, frozen gateway thực hiện kiểm tra và tăng `inflight` trong hai critical sections riêng biệt. Vì vậy, khi nhiều request đến đồng thời, số request thực tế có thể vượt ngưỡng cấu hình. Trong production, có thể sử dụng atomic check-and-increment hoặc semaphore để bảo đảm giới hạn concurrency chặt chẽ hơn.

Kết luận: cấu hình cuối cùng bảo vệ hiệu quả tenant `shop`, với Good Rate tăng từ 11,11% lên 100% và p95 TTFT giảm từ 9.860,2 ms xuống 179,2 ms. Tenant `noisy` cũng có Good Rate tăng từ 6,23% lên 20,33%, mặc dù phần lớn request vượt quota bị từ chối. Kết quả đáp ứng ngưỡng định lượng R3 là `shop.good_rate >= 90%`.

Minh chứng: [Final fairness benchmark](../results/load-shedding/fairness.json).

**C3.** Token bucket khi có nhiều replica và bản production:

Token Bucket hiện tại được lưu trong bộ nhớ của từng gateway instance. Khi triển khai nhiều replica, mỗi replica duy trì một bucket độc lập cho cùng một tenant.

Với cấu hình hiện tại:

- Rate trên mỗi replica: 6 req/s.
- Burst trên mỗi replica: 3 request.
- Số replica giả định: 3.

Nếu request của cùng một tenant được phân phối qua cả ba replica, tenant có thể sử dụng quota tổng cộng lên tới:

`Global rate = 3 × 6 = 18 req/s`

`Global burst = 3 × 3 = 9 request`

Như vậy, quota thực tế có thể tăng gấp ba lần so với cấu hình mong muốn. Đây là giới hạn của local in-memory Token Bucket trong hệ thống phân tán.

Các giá trị trên được tính toán lý thuyết dựa trên [cấu hình policy hiện tại](policy.py), không phải kết quả benchmark trên ba replica.

Trong production, có thể sử dụng Redis làm shared state để quản lý Token Bucket chung cho từng tenant. Tất cả gateway replica truy cập cùng một Redis key tương ứng với tenant, lưu trữ số token hiện tại và thời điểm refill gần nhất.

Sử dụng Lua script để thực hiện nguyên tử các thao tác:

1. Đọc số token hiện tại và thời điểm refill gần nhất.
2. Tính thời gian đã trôi qua dựa trên nguồn thời gian thống nhất.
3. Nạp thêm token theo rate và giới hạn số token tối đa bằng burst.
4. Kiểm tra bucket có đủ token để chấp nhận request hay không.
5. Trừ token nếu request được chấp nhận.
6. Cập nhật trạng thái bucket và trả về kết quả allow hoặc reject.

Việc thực hiện toàn bộ quá trình trong một Lua script giúp tránh race condition khi nhiều replica đồng thời kiểm tra và tiêu thụ quota của cùng một tenant.

Đối với hệ thống AI, chỉ giới hạn theo số request là chưa đủ vì mỗi request có thể tiêu thụ lượng tài nguyên inference khác nhau. Do đó, cần kết hợp các loại quota:

- RPM (Requests Per Minute): giới hạn số request mỗi phút.
- ITPM (Input Tokens Per Minute): giới hạn số token đầu vào mỗi phút.
- OTPM (Output Tokens Per Minute): giới hạn số token đầu ra mỗi phút.

Khi tiếp nhận request, gateway xác định số input tokens và dự trữ ngân sách output tokens dựa trên giới hạn sinh token của request. Nếu không đủ quota, request bị từ chối trước khi gọi provider.

Sau khi streaming hoàn thành, gateway đối soát với số output tokens thực tế để hoàn trả phần ngân sách chưa sử dụng hoặc điều chỉnh quota tương ứng.

Các thao tác kiểm tra, dự trữ và đối soát quota cần bảo đảm tính nguyên tử và idempotency để tránh trừ hoặc hoàn trả quota nhiều lần.

Giải pháp Redis kết hợp Lua và token-based quota giúp duy trì giới hạn lưu lượng nhất quán giữa các replica, bảo đảm công bằng giữa các tenant và phản ánh chính xác hơn mức tiêu thụ tài nguyên của hệ thống AI.

## Phần D: Capacity, đầu gối, Little's law

**D1.** Đầu gối trước và sau, goodput theo offered:

Ramp benchmark được thực hiện trên hai policy:

- Starter Policy: policy nguyên bản trước khi triển khai Phần B và C, được trích xuất từ commit `0ea9233`. SHA-256 đã được xác minh khớp với starter policy sử dụng trong Phần B.
- Improved Policy: policy sau khi triển khai Retry, Backoff, Circuit Breaker, Fallback, Token Bucket và Load Shedding.

Ramp sử dụng Poisson open-loop workload, mỗi bậc tải kéo dài 6 giây, chia đều tốc độ kỳ vọng cho ba tenant `shop`, `bank` và `batch`. Mỗi request yêu cầu 32 output tokens.

Harness tính Goodput theo công thức:

`goodput_rps = round(good_rate × requests / 6, 2)`

Nguồn: [Ramp workload](../lab.py#L239), [Output tokens](../lab.py#L81).

Kết quả so sánh Goodput theo Offered Load:

| Offered Load (req/s) | Starter Goodput (req/s) | Improved Goodput (req/s) | Starter Good Rate | Improved Good Rate |
| -------------------: | ----------------------: | -----------------------: | ----------------: | -----------------: |
|                    4 |                    3,50 |                     3,50 |              100% |               100% |
|                    8 |                    6,33 |                     6,17 |              100% |             97,37% |
|                   12 |                   11,83 |                    11,33 |              100% |             95,77% |
|                   16 |                   17,17 |                    14,67 |            98,10% |             83,81% |
|                   20 |                    7,50 |                    15,50 |            38,79% |             80,17% |
|                   24 |                    8,17 |                    16,50 |            33,79% |             68,28% |
|                   28 |                    3,00 |                    16,83 |            10,17% |             57,06% |

Minh chứng:

- [Starter ramp CSV](../results/before/ramp.csv).
- [Improved ramp CSV](../results/ramp.csv).

Theo định nghĩa của harness, điểm đầu gối
(`first_step_below_slo_rps`) là bậc offered load đầu tiên
có Good Rate thấp hơn mục tiêu availability 99%.

| Metric                             | Starter Policy | Improved Policy |
| ---------------------------------- | -------------: | --------------: |
| `first_step_below_slo_rps`         |       16 req/s |         8 req/s |
| `max_goodput_rps`                  |    17,17 req/s |     16,83 req/s |
| Bậc tải có Goodput cao nhất        |       16 req/s |        28 req/s |
| Bậc tải cao nhất đã đo còn đạt SLO |       12 req/s |         4 req/s |

Minh chứng:

- [Starter ramp metadata](../results/before/ramp_meta.json).
- [Improved ramp metadata](../results/ramp_meta.json).

So sánh p95 TTFT:

| Offered Load (req/s) | Starter p95 TTFT | Improved p95 TTFT |
| -------------------: | ---------------: | ----------------: |
|                    4 |         168,5 ms |          152,9 ms |
|                    8 |         206,6 ms |          176,3 ms |
|                   12 |         388,7 ms |          303,3 ms |
|                   16 |         729,4 ms |          289,6 ms |
|                   20 |       1.490,0 ms |          351,0 ms |
|                   24 |       2.970,2 ms |          479,5 ms |
|                   28 |       5.077,7 ms |          452,1 ms |

Minh chứng: [Starter ramp CSV](../results/before/ramp.csv) và [Improved ramp CSV](../results/ramp.csv).

Improved Policy có điểm đầu gối xuất hiện sớm hơn Starter Policy. Tại bậc 8 req/s, Improved Policy xử lý thành công 37/38 request, và cả 37 request thành công đều đáp ứng ngưỡng TTFT 800 ms. Tuy nhiên, một request thất bại làm Good Rate giảm xuống 97,37%, thấp hơn mục tiêu 99%, mặc dù p95 TTFT chỉ là 176,3 ms.

Đối với Starter Policy, tại bậc 16 req/s, toàn bộ 105 request đều trả HTTP 200 nhưng có hai request vượt ngưỡng TTFT 800 ms, khiến Good Rate giảm xuống 98,10%, mặc dù p95 TTFT vẫn là 729,4 ms.

Sự khác biệt này xuất phát từ việc Good Rate được tính trên toàn bộ request, trong khi p95 TTFT chỉ được tính trên các request HTTP 200.

Admission Control trong Improved Policy được thiết kế để từ chối sớm request vượt quota hoặc ngưỡng concurrency nhằm bảo vệ hệ thống. Tuy nhiên, ramp benchmark chỉ lưu số liệu tổng hợp, không xuất request logs hoặc spans, nên không thể xác định chính xác các request thất bại đến từ Token Bucket, Load Shedding hay provider.

Khi offered load tăng cao, Starter Policy xảy ra hiện tượng Goodput collapse: Goodput giảm từ 17,17 req/s tại bậc 16 req/s xuống còn 3,00 req/s tại bậc 28 req/s.

Ngược lại, Improved Policy duy trì p95 TTFT dưới 800 ms trong tất cả các bậc tải đã đo. Tại bậc 28 req/s:

- Goodput tăng từ 3,00 req/s lên 16,83 req/s, tương đương 5,61 lần so với Starter.
- Good Rate tăng từ 10,17% lên 57,06%.
- p95 TTFT giảm từ 5.077,7 ms xuống 452,1 ms.

Minh chứng: [Starter ramp CSV](../results/before/ramp.csv) và [Improved ramp CSV](../results/ramp.csv).

Đối chiếu ngưỡng định lượng R4:

`Goodput tại 28 req/s / Maximum Goodput`

`= 16,83 / 16,83 × 100% = 100%`

Kết quả đạt yêu cầu tối thiểu 80% của R4.

Minh chứng:

- [Improved ramp CSV](../results/ramp.csv).
- [Improved ramp metadata](../results/ramp_meta.json).
- [Rubric R4](../RUBRIC.md#L11).

Kết luận: Improved Policy không làm tăng điểm đầu gối theo định nghĩa SLO của harness, nhưng duy trì Goodput tốt hơn và hạn chế sự gia tăng TTFT khi hệ thống quá tải. Đây là sự đánh đổi giữa tỷ lệ request thành công và khả năng duy trì chất lượng phục vụ.

**D2.** Kiểm Little's law:

Little's Law mô tả mối quan hệ giữa số request trung bình trong hệ thống, thông lượng và thời gian trung bình:

`L = λ × W`

Trong đó:

- `L`: số request trung bình đang giữ provider slot.
- `λ`: thông lượng trung bình, tính bằng request/giây.
- `W`: thời gian giữ provider slot trung bình, tính bằng giây.

Khi provider hoạt động trong điều kiện bão hòa và cả 6 processing slots được sử dụng liên tục, thông lượng có thể được ước tính:

`λ ≈ 6 / W`

Để xác định W từ dữ liệu thực nghiệm, thực hiện phép đo bổ sung với 30 request gửi tuần tự trực tiếp đến mock provider `main-large`. Mỗi request sinh đủ 32 output tokens và kết thúc bằng `[DONE]`.

Phương pháp đo:

- Bọc semaphore 6 slot của provider trong bộ nhớ, không thay đổi frozen files.
- Sử dụng `perf_counter_ns` để đo thời gian.
- Bắt đầu đo ngay sau khi acquire slot thành công.
- Kết thúc đo ngay trước khi release slot.
- Loại bỏ thời gian xếp hàng trước khi acquire slot.
- Tính trung bình từ 30 stream hoàn tất hợp lệ.

Kết quả đo thực tế:

| Thống kê                  |    Giá trị |
| ------------------------- | ---------: |
| Provider slots            |          6 |
| Số stream hợp lệ          |         30 |
| Output tokens mỗi stream  |         32 |
| Minimum slot holding time | 344,379 ms |
| Median slot holding time  | 369,482 ms |
| Mean slot holding time    | 373,148 ms |
| Maximum slot holding time | 412,889 ms |

Minh chứng: [Slot holding time measurement](../results/slot_holding_time.json).

Thời gian giữ slot trung bình đo được:

`W = 373,148 ms = 0,373148 giây`

Áp dụng Little's Law:

`λ ≈ 6 / 0,373148 ≈ 16,08 req/s`

So sánh với Maximum Goodput thực nghiệm của Improved Policy:

| Metric                                      |      Giá trị |
| ------------------------------------------- | -----------: |
| Capacity ước tính theo Little's Law         |  16,08 req/s |
| Maximum Goodput thực nghiệm                 |  16,83 req/s |
| Chênh lệch tuyệt đối                        |   0,75 req/s |
| Chênh lệch tương đối so với Maximum Goodput | Khoảng 4,46% |

Minh chứng:

- [Slot holding time measurement](../results/slot_holding_time.json).
- [Improved ramp metadata](../results/ramp_meta.json).

Capacity ước tính theo Little's Law tương đối gần với Maximum Goodput thực nghiệm. Sự chênh lệch có thể xuất phát từ:

- Thời gian giữ slot dao động do độ trễ mô phỏng đến token đầu tiên, lập lịch luồng và chi phí ghi stream.
- Phép đo 30 request tuần tự không tái tạo đầy đủ sự tranh chấp tài nguyên khi nhiều provider slots hoạt động đồng thời.
- Ramp tính Goodput bằng số request tốt chia cho cửa sổ phát tải 6 giây và có thể tính cả request hoàn thành sau cửa sổ đó. Vì vậy, Goodput đỉnh của ramp có thể cao hơn capacity duy trì được ước tính từ thời gian giữ slot trung bình.

Không sử dụng TTFT làm W vì TTFT chỉ đo đến token đầu tiên và có thể bao gồm thời gian xếp hàng trước khi acquire slot. Trong khi đó, provider slot được giữ cho đến khi toàn bộ streaming hoàn thành.

Kết luận: Với 6 processing slots và thời gian giữ slot trung bình 373,148 ms, Little's Law cho capacity ước tính khoảng 16,08 req/s, tương đối phù hợp với Maximum Goodput thực nghiệm 16,83 req/s. Tuy nhiên, đây không phải bằng chứng bảo đảm throughput duy trì dài hạn trong production.

**D3.** Số replica cho 60 req/s và giả định:

Để ước tính số replica cần thiết, sử dụng bậc offered load cao nhất đã đo mà Improved Policy vẫn đáp ứng SLO, thay vì sử dụng Maximum Goodput tại trạng thái quá tải.

SLO của bài lab:

- Good Rate tối thiểu: 99%.
- p95 TTFT tối đa: 800 ms.

Kết quả Improved Policy tại các bậc tải thấp:

| Offered Load | Requests | Good Rate | p95 TTFT | Đạt SLO |
| -----------: | -------: | --------: | -------: | ------- |
|      4 req/s |       21 |      100% | 152,9 ms | Có      |
|      8 req/s |       38 |    97,37% | 176,3 ms | Không   |
|     12 req/s |       71 |    95,77% | 303,3 ms | Không   |

Minh chứng:

- [Improved ramp CSV](../results/ramp.csv).
- [Improved ramp metadata](../results/ramp_meta.json).

Bậc offered load cao nhất đã đo còn đáp ứng SLO là 4 req/s. Sử dụng giá trị này làm capacity tham chiếu của mỗi cặp gateway–provider.

Công thức tính số replica:

`N = ceil(Target RPS / SLO-compliant capacity per pair)`

Với mục tiêu 60 req/s:

`N = ceil(60 / 4) = 15`

Số replica ước tính cần thiết:

| Thành phần | Số replica |
| ---------- | ---------: |
| Gateway    |         15 |
| Provider   |         15 |

Các giả định của phép tính:

- Mỗi gateway replica kết nối với một provider replica riêng.
- Mỗi provider replica có 6 processing slots và tài nguyên tương đương môi trường benchmark.
- Traffic được phân phối đều giữa các cặp gateway–provider.
- Phân bố tenant và số output tokens tương tự workload đã đo.
- Không có shared bottleneck hoặc global quota làm giới hạn tổng capacity.
- Capacity có thể tăng gần tuyến tính theo số cặp replica.

Không sử dụng Maximum Goodput 16,83 req/s để tính số replica đáp ứng SLO vì giá trị này được ghi nhận tại bậc 28 req/s, khi Good Rate chỉ đạt 57,06%, thấp hơn mục tiêu 99%.

Kết quả 15 cặp gateway–provider là ước tính dựa trên bậc offered load đã đo còn đáp ứng SLO, không phải số replica tối ưu tuyệt đối.

Tại bậc 4 req/s, harness thực tế phát 21 request trong cửa sổ 6 giây và ghi nhận Goodput 3,50 req/s. Do đó, chưa thể khẳng định mỗi cặp có thể duy trì ổn định 4 req/s trong thời gian dài.

Nếu gateway và provider được scale độc lập, cần đo capacity riêng của từng lớp để xác định số replica tương ứng. Benchmark hiện tại chỉ đánh giá năng lực của hệ thống tích hợp gateway–provider, chưa đủ dữ liệu để xác định capacity độc lập của gateway.

Minh chứng: [Improved ramp CSV](../results/ramp.csv) và [Improved ramp metadata](../results/ramp_meta.json).

## Phần E: Cảnh báo, runbook, postmortem

**E1.** Ngưỡng và % budget mỗi rule: _(điền)_

**E2.** Runbook cảnh báo page nhanh: _(điền)_

**E3.** Postmortem sự cố `fast_burn` (≤ 1 trang): _(điền)_

## Ghi chú dùng AI

_(điền)_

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

**A1.** Dùng p95 TTFT cho độ trễ tới token đầu và tỷ lệ HTTP 200 cho availability. TPOT đo thời gian trung bình giữa các token đầu ra, giúp phân biệt chờ phản hồi với tốc độ stream. Baseline tích hợp ghi nhận 137/137 HTTP 200, Success Rate 100.00%, Good Rate 100.00%, TTFT p50/p95/p99 126.4/174.6/292.4 ms và TPOT p50/p95 8.34/8.42 ms. Kết quả kiểm SLO là `meets_slo: true`. [Baseline tích hợp](../results/baseline.json)

**A2.** Lọc HTTP 200 và TTFT hợp lệ, sắp tăng dần. Với 137 mẫu, `min(n-1, int(0.95*n)) = 130` theo chỉ số từ 0. Kết quả **174.6 ms**, sai lệch 0 ms so với tổng hợp. [Log gốc](../results/baseline.requests.jsonl) · [Tổng hợp](../results/baseline.json)

**A3.** Theo đề bài, SLO 99% trong 30 ngày cho ngân sách lỗi 1%. Tương đương `30 × 24 × 60 × 0,01 = 432 phút` ngừng hoàn toàn nếu tải đều. Ở 300 request/phút, ngân sách là `432 × 300 = 129.600 request lỗi`. [Đề bài](../docs/GUIDE.md#phần-a-sli-slo-và-baseline-cp1)

## Phần B: Resilience dưới chaos

**B1.** Success Rate / p95 TTFT / amplification theo từng bước.

| Lượt đo | errors | outage | ratelimit |
| --- | --- | --- | --- |
| [Starter](../results/before/chaos.json) | 76.81% / 163.2 ms / 1.000× | 0.00% / N/A / 1.000× | 85.19% / 198.3 ms / 1.000× |
| [is_retryable](../results/retryable/chaos.json) | 76.81% / 155.0 ms / 1.000× | 0.00% / N/A / 1.000× | 85.19% / 179.8 ms / 1.000× |
| [backoff_delay](../results/backoff/chaos.json) | 76.81% / 157.2 ms / 1.000× | 0.00% / N/A / 1.000× | 85.19% / 167.6 ms / 1.000× |
| [Circuit Breaker](../results/circuit-breaker/chaos.json) | 76.81% / 161.0 ms / 1.000× | 0.00% / N/A / 0.130× | 85.19% / 169.4 ms / 1.000× |
| [Max Attempts](../results/max-attempts/chaos.json) | 94.20% / 197.7 ms / 1.232× | 0.00% / N/A / 0.203× | 88.89% / 1134.4 ms / 1.198× |
| [Fallback](../results/fallback/chaos.json) | 100.00% / 162.5 ms / 1.290× | 100.00% / 90.9 ms / 1.203× | 88.89% / 1126.7 ms / 1.284× |
| [Bỏ retry 429](../results/no-retry-429/chaos.json) | 100.00% / 169.2 ms / 1.290× | 100.00% / 105.7 ms / 1.203× | 85.19% / 178.5 ms / 1.074× |
| [Tích hợp trước sửa quota](../results/integration-before/chaos.json) | 73.91% / 170.3 ms / 0.957× | 73.91% / 106.8 ms / 0.942× | 71.60% / 167.7 ms / 0.716× |
| [Tích hợp cuối](../results/chaos.json) | 100.00% / 163.2 ms / 1.290× | 100.00% / 117.8 ms / 1.203× | 85.19% / 181.4 ms / 1.074× |

Hai hook retry/backoff chỉ phát huy sau khi tăng `max_attempts` lên 2. Breaker giảm 69 xuống 9 lượt gọi provider trong outage khi chưa bật fallback. Fallback sau đó duy trì availability cho primary outage. Khi ghép quota cũ, log ghi 49 lỗi baseline và 18 lỗi trong mỗi kịch bản errors/outage là `tenant_rate_limit` với `attempts=0`. Sau sửa quota, errors đạt 100.00% và 1.290×, outage đạt 100.00% và 1.203×. [Baseline regression](../results/integration-before/baseline.requests.jsonl) · [Errors regression](../results/integration-before/chaos-errors.requests.jsonl) · [Outage regression](../results/integration-before/chaos-outage.requests.jsonl) · [Chaos tích hợp cuối](../results/chaos.json)

**B2.** Retry 408, 500, 502, 503 và 504 vì timeout hoặc lỗi upstream có thể tạm thời. Gửi lại cùng payload khi gặp 400, hoặc cùng thông tin xác thực khi gặp 401, thường chỉ lặp lỗi và tốn thêm tải. 403 và 404 cũng không retry. Mỗi model có tối đa hai attempts, full jitter base 50 ms và trần 200 ms, breaker mở sau 5 lỗi liên tiếp và cooldown 2 giây. Khi primary thất bại, gateway có thể thử `fallback-small`. [Policy](policy.py)

**B3.** Trong thí nghiệm lịch sử chỉ đổi retry 429, Success Rate giảm từ 88,89% xuống 85,19%, Good Rate tăng từ 81,48% lên 85,19%, p95 giảm từ 1.126,7 xuống 178,5 ms và lượt gọi provider giảm từ 104 xuống 87. Retry-After từ 1 giây đã vượt mục tiêu TTFT 800 ms chỉ riêng thời gian chờ. Chọn bỏ retry 429 trên cùng model để ưu tiên Good Rate. Gateway vẫn có thể thử fallback, nhưng hai model dùng chung hạn mức provider theo key. Lượt tích hợp cuối ghi Success Rate 85.19%, Good Rate 85.19%, p95 181.4 ms. [Có retry 429](../results/fallback/chaos.json) · [Bỏ retry 429](../results/no-retry-429/chaos.json) · [Tích hợp cuối](../results/chaos.json)

## Phần C: Công bằng giữa tenant và load shedding

**C1.** Với 6 slot và thời gian giữ slot trung bình 373.15 ms, công suất ước tính 16.08 req/s. Quota cũ 6 req/s và burst 3 bảo vệ Shop trong fairness, nhưng tốc độ nạp thấp hơn tải danh nghĩa 8 req/s của baseline và chaos. Chọn 10 req/s để có headroom 25% trên tải này, burst 12 để hấp thụ cụm đến ngắn, và giữ ngưỡng inflight 12 để có lớp bảo vệ khi tổng quota các tenant vượt capacity. Quota bền vững mỗi tenant và capacity toàn provider là hai giới hạn khác nhau. Ứng viên đạt Good Rate Shop 94.44% và đạt ngưỡng chaos. [Đo slot](../results/slot_holding_time.json) · [Ứng viên fairness](../results/integration-candidate/fairness.json) · [Ứng viên chaos](../results/integration-candidate/chaos.json)

**C2.** Mỗi ô là Good Rate / p95 TTFT.

| Lượt fairness | Shop | Noisy |
| --- | --- | --- |
| [Before](../results/before/fairness.json) | 11.11% / 9860.2 ms | 6.23% / 9779.9 ms |
| [Token Bucket](../results/token-bucket/fairness.json) | 100.00% / 176.8 ms | 20.33% / 158.0 ms |
| [Load Shedding, quota cũ](../results/load-shedding/fairness.json) | 100.00% / 179.2 ms | 20.33% / 156.1 ms |
| [Tích hợp cuối](../results/fairness.json) | 94.44% / 328.8 ms | 34.75% / 444.7 ms |

Ở lượt cuối, quota từ chối 194 request Noisy và 0 request Shop. Shedding từ chối 5 request Noisy và 2 request Shop. Trả 503 sớm tại ngưỡng giúp tránh đưa thêm request vào hàng đợi upstream khi khả năng phục vụ trong 800 ms đã giảm. Gateway đọc và tăng inflight ở hai đoạn lock riêng, nên ngưỡng có thể bị vượt thoáng qua khi nhiều request đến đồng thời. [Log tích hợp](../results/fairness.requests.jsonl) · [Gateway](../vlab/gateway.py#L124)

**C3.** Ba replica với bucket riêng có thể cấp cộng dồn 30 req/s và burst 36 cho một tenant đi qua cả ba. Trong production, dùng bucket chung theo tenant trong Redis và Lua để nạp, kiểm tra và trừ quota nguyên tử. Tính chi phí token đầu vào, dự trữ cho đầu ra lúc admission và đối soát theo số token thực tế sau stream. [Quota mỗi replica](policy.py)

## Phần D: Capacity, đầu gối, Little’s Law

**D1.** Harness đánh dấu đầu gối ở bậc đầu tiên có Good Rate dưới 99%. Starter xuống ngưỡng ở 16 req/s, policy tích hợp ở 16 req/s. P95 chỉ xét HTTP 200, còn Good Rate xét mọi request, nên p95 thấp vẫn có thể đi kèm Good Rate dưới SLO. CSV ramp không lưu lý do thất bại. [Starter](../results/before/ramp_meta.json) · [Tích hợp cuối](../results/ramp_meta.json)

| Offered req/s | Goodput Starter | Goodput tích hợp | Good Rate tích hợp |
| ---: | ---: | ---: | ---: |
| 4 | 3.5 | 3.5 | 100.00% |
| 8 | 6.33 | 6.33 | 100.00% |
| 12 | 11.83 | 11.83 | 100.00% |
| 16 | 17.17 | 17.0 | 97.14% |
| 20 | 7.5 | 16.5 | 85.34% |
| 24 | 8.17 | 17.0 | 70.34% |
| 28 | 3.0 | 17.17 | 58.19% |

Nguồn bảng là [ramp Starter](../results/before/ramp.csv) và [ramp tích hợp](../results/ramp.csv). Ở bậc 28 req/s, tỷ lệ goodput so với đỉnh là 100.00%, đối chiếu ngưỡng R4 80%.

**D2.** Đo 30 stream `main-large` hoàn tất, 32 token/stream, trực tiếp qua loopback. Bọc semaphore trong bộ nhớ và đo bằng monotonic clock từ sau acquire đến trước release để loại chờ slot. Mean 373.148 ms (0.373148 s), median 369.482 ms, min/max 344.379/412.889 ms. Với 6 slot, `6 / W = 16.08 req/s`, thấp hơn goodput đỉnh 17.17 req/s khoảng 1.09 req/s (6.35% của đỉnh). Thời gian stream dao động, phép đo tuần tự có tải scheduling khác, và goodput ramp chia cho cửa sổ phát tải 6 giây dù một số request hoàn tất sau cửa sổ. [Mẫu đo](../results/slot_holding_time.json) · [Đỉnh goodput cuối](../results/ramp_meta.json)

**D3.** Bậc offered cao nhất đã đo đạt tiêu chí Good Rate là **12 req/s**. Ước tính `ceil(60 / 12) = 5` cặp gateway–provider, tức 5 replica mỗi lớp nếu ghép 1:1. Giả định tài nguyên ngang nhau, tải và tenant chia đều, cùng độ dài output và không có nút thắt dùng chung. Bậc 6 giây chưa chứng minh công suất duy trì hoặc năng lực riêng của gateway. [CSV tích hợp](../results/ramp.csv)

## Phần E: Cảnh báo theo burn rate, runbook, postmortem

**E1.** Phần ngân sách tiêu ở ngưỡng là `burn_rate × long_window_min / 43.200`. Với page-fast (60/5 phút, 14,4×), page-slow (360/30 phút, 6×), ticket-chronic (4.320/360 phút, 1×), tỷ lệ lần lượt là **2%, 5%, 10%**. Replay cuối page fast và slow, tạo ticket chronic, không page chronic hoặc blip, và có 0 noise page so với 5 của starter. [Replay cuối](../results/alerts.json) · [Starter](../results/before/alerts.json)

**E2. Runbook page-fast.**

1. Xác nhận burn của cả cửa sổ 60 và 5 phút vượt 14,4×. Xem lượng request, tỷ lệ lỗi, Good Rate và p95 TTFT để xác định phạm vi.
2. Nhóm log theo `tenant`, `status`, `reason`. Phân biệt quota `tenant_rate_limit`, shedding `shed`, breaker `breaker_open` và `provider_<status>`. Xem `attempts`, `model`, `fallback`, `ttft_ms`, `tpot_ms` và `total_ms`. Dùng `correlation_id` để nối span. Log ghi kết quả gateway, còn burn replay không có log riêng theo incident. [Log quota và shedding](../results/fairness.requests.jsonl) · [Log fallback](../results/chaos-outage.requests.jsonl) · [Gateway](../vlab/gateway.py#L119)
3. Nếu primary suy giảm, xác nhận breaker chặn gọi lỗi và fallback phục vụ được. Kiểm tra amplification, sau đó áp quota cho tenant ồn hoặc shedding khi gateway quá tải. Escalate provider on-call nếu cả hai model suy giảm hoặc burn vẫn cao, và gateway on-call nếu admission ảnh hưởng nhiều tenant.
4. Đóng khi page clear, lỗi và TTFT ổn định trong SLO, lưu lượng phục hồi và timeline được ghi lại. Trong production bổ sung trạng thái breaker theo model, độ sâu hàng đợi và mã upstream theo từng attempt.

**E3. Postmortem fast_burn.** Replay tạo sự cố 60 phút với tỷ lệ lỗi danh nghĩa 25%. Tái dựng seed 25 cho **4.385 lỗi/17.546 request**, tức 24,99%. Budget tiêu là `(4.385 − 0,001 × 17.546) / (9.378.150 × 0,01) = 4,66%` sau làm tròn. Lượt này rơi vào giờ lưu lượng cao nên tỷ lệ vượt mức danh nghĩa 3,47% theo thời gian. [Tái dựng](../results/fast_burn_reconstruction.json) · [Công thức harness](../lab.py#L351)

| Phút replay | Sự kiện |
| ---: | --- |
| 7800 | Bắt đầu sự cố mô phỏng |
| 7834 | page-fast sau 34 phút, burn dài 14,59× và ngắn 26,61× |
| 7853 | page-slow kích hoạt |
| 7860 | Kết thúc khoảng lỗi lập trình |

Nguồn timeline là [replay cuối](../results/alerts.json) và [tái dựng rule](../results/fast_burn_reconstruction.json). Giả thuyết vận hành là upstream suy giảm kéo dài, còn replay chỉ mô phỏng tỷ lệ lỗi. Điểm tốt là phát hiện trước khi khoảng lỗi kết thúc và loại page nhiễu. Cần cải thiện thời gian phát hiện và khả năng truy nguyên. Replay không ghi hành động giảm thiểu hay mốc phục hồi thực tế.

| Action item | Owner |
| --- | --- |
| Lưu thời điểm kích hoạt và hai burn rate theo rule | SRE Alerting |
| Bổ sung telemetry theo model, attempt và admission | Gateway team |
| Diễn tập runbook, ghi mốc xác nhận, giảm thiểu và phục hồi | Incident lead |

## Ghi chú dùng AI

ChatGPT hỗ trợ giải thích SRE và rà soát lập luận. Codex hỗ trợ triển khai hook, kiểm thử, chạy benchmark, đối chiếu log và đồng bộ số liệu. Số đo được đối chiếu với JSON/JSONL/CSV, p95 được tính lại từ log gốc, và evidence cuối được đối chiếu SHA-256 với cấu hình hiện tại.

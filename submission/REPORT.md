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

| Chỉ số                                 |  Kết quả |
| -------------------------------------- | -------: |
| Tổng số request                        |      137 |
| Số mẫu TTFT hợp lệ                     |      137 |
| P95 index (zero-based)                 |      130 |
| p95 TTFT tự tính                       | 191.5 ms |
| p95 TTFT trong [results/baseline.json](../results/baseline.json) | 191.5 ms |
| Sai lệch                               |   0.0 ms |
| Verification                           |     PASS |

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

| Thay đổi                              | errors: success / p95 / amp | outage: success / p95 / amp | ratelimit: success / p95 / amp |
| ------------------------------------- | --------------------------- | --------------------------- | ------------------------------ |
| starter (`results/before/chaos.json`) | _(điền)_                    | _(điền)_                    | _(điền)_                       |
| _(điền)_                              | _(điền)_                    | _(điền)_                    | _(điền)_                       |

**B2.** Status được retry và lý do: _(điền)_

**B3.** Đánh đổi `retry-after` với TTFT ở `ratelimit`: _(điền)_

## Phần C: Công bằng giữa tenant và load shedding

**C1.** Cách chọn `tenant_rate_per_s`, `tenant_burst`: _(điền)_

**C2.** 503 sớm so với xếp hàng, số `shop`/`noisy` trước và sau: _(điền)_

**C3.** Token bucket khi có nhiều replica và bản production: _(điền)_

## Phần D: Capacity, đầu gối, Little's law

**D1.** Đầu gối trước và sau, goodput theo offered: _(điền)_

**D2.** Kiểm Little's law: _(điền)_

**D3.** Số replica cho 60 req/s và giả định: _(điền)_

## Phần E: Cảnh báo, runbook, postmortem

**E1.** Ngưỡng và % budget mỗi rule: _(điền)_

**E2.** Runbook cảnh báo page nhanh: _(điền)_

**E3.** Postmortem sự cố `fast_burn` (≤ 1 trang): _(điền)_

## Ghi chú dùng AI

_(điền)_

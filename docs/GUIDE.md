# Hướng dẫn Day 25: SRE cho dịch vụ LLM

## Kịch bản

Bạn là SRE trực của một sàn thương mại điện tử. Agent chăm sóc khách hàng phục vụ ba tenant (`shop`, `bank`, `batch`) và một tenant ồn (`noisy`) qua một **AI gateway** đứng trước **LLM provider**. Provider có số decode slot hữu hạn, giới hạn input token mỗi phút theo key (429 + `retry-after`) và thỉnh thoảng sập. SLO đã cam kết với khách hàng:

- 95% request có TTFT ≤ 800 ms;
- 99% request thành công trong cửa sổ 30 ngày.

Gateway (`vlab/gateway.py`) đã khoá. Mọi quyết định độ tin cậy nằm trong `submission/policy.py`. Bạn đo, sửa từng hook, đo lại, rồi viết cảnh báo và runbook.

## Kiến thức nền

| Khái niệm                | Ý chính                                                                                                                                                                                                                       | Đọc thêm                                                                                                         |
| ------------------------ | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------- |
| SLI / SLO / error budget | SLI là tỉ lệ sự kiện tốt. SLO là mục tiêu của SLI trong một cửa sổ. Budget = 1 − SLO; 99% trong 30 ngày = 432 phút hoặc 1% số request.                                                                                        | [SRE Workbook: Implementing SLOs](https://sre.google/workbook/implementing-slos/)                                |
| TTFT, TPOT               | Với streaming, người dùng cảm nhận độ trễ đến token đầu (TTFT); tốc độ sinh (TPOT) quyết định tổng thời gian. Hai số tối ưu theo hai hướng khác nhau, nên tách SLI.                                                           | OTel GenAI metrics `gen_ai.server.time_to_first_token`                                                           |
| Percentile               | Trung bình che đuôi. Dùng p95/p99 và giữ số request trong mẫu.                                                                                                                                                                |                                                                                                                  |
| Retry, backoff, jitter   | Retry tức thời nhân tải đúng lúc provider yếu nhất. Backoff mũ + full jitter `sleep = U(0, min(cap, base·2^n))` trải đều retry. Tôn trọng `retry-after` khi có. Chỉ retry lỗi tạm thời.                                       | [AWS: Exponential backoff and jitter](https://aws.amazon.com/blogs/architecture/exponential-backoff-and-jitter/) |
| Amplification            | `provider_calls / requests`. >1 nghĩa là bạn đang tự tạo thêm tải.                                                                                                                                                            |                                                                                                                  |
| Circuit breaker          | Closed → open sau N lỗi liên tiếp → half-open sau `reset_s` cho một probe → closed nếu probe thành công. Ngắt nhanh để chuyển sang fallback thay vì chờ timeout.                                                              |                                                                                                                  |
| Fallback model           | Model nhỏ hơn, rẻ hơn, chất lượng thấp hơn. Ghi `fallback_share` để biết bạn đang "degrade" bao nhiêu.                                                                                                                        |                                                                                                                  |
| Token bucket             | Nạp `rate` token/giây, tối đa `burst`. Mỗi request lấy 1 token. Bản phân tán dùng Redis + Lua để nguyên tử; bản LLM thật giới hạn theo token (TPM) chứ không chỉ theo request.                                                |                                                                                                                  |
| Load shedding            | Từ chối sớm (503) khi request chắc chắn trễ SLO, để request còn lại vẫn đạt. Tín hiệu: số in-flight, độ trễ gần đây.                                                                                                          |                                                                                                                  |
| Open-loop load, knee     | Tải thực tế đến theo Poisson bất kể server chậm hay nhanh. Quá công suất, hàng đợi phình, goodput (request tốt/giây) **giảm**.                                                                                                |                                                                                                                  |
| Little's law             | `L = λ·W`: số request trong hệ thống = tốc độ đến × thời gian lưu. Với S slot và thời gian phục vụ W, thông lượng tối đa ≈ S / W.                                                                                             |                                                                                                                  |
| Burn rate                | Tốc độ tiêu budget so với mức "đều trong 30 ngày". Burn 14,4 trong 1 h tiêu 2% budget; 6 trong 6 h tiêu 5%; 1 trong 3 ngày tiêu 10%.                                                                                          | [SRE Workbook: Alerting on SLOs](https://sre.google/workbook/alerting-on-slos/)                                  |
| Multiwindow              | Một rule chỉ bắn khi cả cửa sổ dài và cửa sổ ngắn (≈ 1/12 cửa sổ dài) đều vượt ngưỡng: cửa sổ dài chống ồn, cửa sổ ngắn giúp tắt nhanh khi đã hết sự cố.                                                                      | như trên                                                                                                         |
| OTel GenAI               | Tên span `chat <model>`, thuộc tính `gen_ai.operation.name`, `gen_ai.provider.name`, `gen_ai.request.model`, `gen_ai.usage.input_tokens`… Quy ước còn ở trạng thái Development; lab ghim `semantic-conventions-genai v0.1.0`. | [OTel GenAI semconv](https://github.com/open-telemetry/semantic-conventions-genai)                               |

## Phần A: SLI, SLO và baseline (CP1)

```bash
make baseline
```

`results/baseline.json` cho `success_rate`, `good_rate` (thành công **và** TTFT trong SLO), `ttft_ms` p50/p95/p99, `tpot_ms`. Mỗi request có một dòng log JSON trong `baseline.requests.jsonl` và một span trong `baseline.spans.jsonl`.

- **A1.** Bạn chọn SLI nào cho latency và availability? Vì sao không gộp TTFT và TPOT thành một "latency"?
- **A2.** Tự tính lại p95 TTFT từ `baseline.requests.jsonl` (vài dòng Python). Có khớp `baseline.json` không? Nếu lệch, vì sao?
- **A3.** Budget 30 ngày của SLO 99% là bao nhiêu phút? Ở 300 request/phút, budget đó là bao nhiêu request lỗi?

## Phần B: Resilience dưới chaos (CP2)

```bash
mkdir -p results/before
python3 lab.py chaos --out results/before   # starter, giữ làm mốc
```

Ba kịch bản: `errors` (20% 503), `outage` (`main-large` sập hẳn), `ratelimit` (ITPM còn 15k/key). Xem `success_rate`, `ttft_ms`, `provider_calls`, `amplification`, `fallback_share`.

Sửa lần lượt `is_retryable`, `backoff_delay`, `CircuitBreaker`, `CONFIG["max_attempts"]`, `CONFIG["fallback_model"]`. Sau **mỗi** thay đổi chạy `make chaos` và ghi một dòng vào bảng trước/sau.

- **B1.** Bảng trước/sau theo từng hook (success, p95 TTFT, amplification) cho cả ba kịch bản.
- **B2.** Status nào bạn retry, status nào không, vì sao? Retry 400 hay 401 gây hại gì?
- **B3.** Ở `ratelimit`, `retry-after` thường ≥ 1 s. Chờ đúng `retry-after` cứu `success_rate` nhưng TTFT thì sao? Bạn chọn đánh đổi nào, dẫn số.

## Phần C: Công bằng giữa tenant và load shedding (CP3)

```bash
make fairness
```

`noisy` bắn dồn dập cùng lúc `shop` gửi tải bình thường. Với starter, `shop.good_rate` rất thấp: hàng đợi chung của provider bị `noisy` chiếm.

Sửa `TokenBucket`, `CONFIG["tenant_rate_per_s"]`, `CONFIG["tenant_burst"]`, `should_shed`, `CONFIG["max_inflight"]`.

- **C1.** Bạn chọn `tenant_rate_per_s` và `tenant_burst` thế nào từ capacity của provider (6 slot × thời gian phục vụ)?
- **C2.** Vì sao trả 503 ngay lại tốt hơn để request vào hàng đợi? Dẫn `shop` và `noisy` trước/sau.
- **C3.** Gateway chạy 3 replica thì token bucket trong bộ nhớ sai thế nào? Bản production cần gì (Redis + Lua nguyên tử, giới hạn theo token đầu vào/ra)?

## Phần D: Capacity, đầu gối, Little's law (CP4)

```bash
make ramp
```

Tải open-loop Poisson tăng dần từng bậc. `results/ramp.csv` có `offered_rps`, `goodput_rps`, TTFT p50/p95/p99 mỗi bậc; `ramp_meta.json` có `first_step_below_slo_rps` và `max_goodput_rps`.

- **D1.** Đầu gối ở đâu với starter và với policy của bạn? Vẽ goodput theo offered (bảng hoặc ảnh).
- **D2.** Kiểm Little: với 6 slot và thời gian phục vụ đo được, thông lượng tối đa lý thuyết là bao nhiêu? So với `max_goodput_rps`.
- **D3.** Cần bao nhiêu replica provider (và gateway) để phục vụ 60 req/s trong SLO? Nêu giả định.

## Phần E: Cảnh báo theo burn rate, runbook, postmortem (CP5)

```bash
make burn
```

`burn` phát lại 30 ngày lưu lượng mô phỏng (ngày/đêm) có 4 sự cố và vài spike ngắn, rồi chạy các rule trong `submission/alerts.json`:

```json
{
	"rules": [
		{
			"name": "page-fast",
			"severity": "page",
			"long_window_min": 60,
			"short_window_min": 5,
			"burn_rate": 14.4
		}
	]
}
```

Một rule bắn ở phút m khi burn của cả cửa sổ dài và cửa sổ ngắn đều vượt `burn_rate`. Kết quả ở `results/alerts.json`: rule nào bắt sự cố nào, sau bao nhiêu phút, và `noise_pages`.

- **E1.** Giải thích từng ngưỡng bạn chọn ra % budget bị tiêu trong cửa sổ dài.
- **E2.** Runbook cho cảnh báo page nhanh: triệu chứng, dashboard/log cần xem (field nào trong log JSON), các bước giảm thiểu theo thứ tự (bật fallback, siết bucket tenant ồn, …), khi nào escalate, khi nào đóng.
- **E3.** Postmortem không đổ lỗi, tối đa 1 trang, cho sự cố `fast_burn`: tóm tắt, tác động (budget tiêu), timeline, nguyên nhân gốc giả định, điều làm tốt, điều cần cải thiện, action item có chủ sở hữu.

## Chạy thử thủ công

```bash
make serve
curl -s -XPOST localhost:8025/chat -H "x-api-key: key-shop" -d '{"max_tokens":16}'
curl -s localhost:8025/readyz
```

## Mở rộng (không chấm)

`compose.yaml` chạy Jaeger v2 (`cr.jaegertracing.io/jaegertracing/jaeger:2.x`) và Redis để bạn thử đẩy span thật và token bucket phân tán. Thư mục `demos/` giữ các demo gốc của khoá (12-factor, probe, Nginx scale, Langfuse, structlog, PII).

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

- **B1.** Bảng trước/sau theo từng hook (success, p95 TTFT, amplification) cho cả ba kịch bản:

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

- **B2.** Status nào bạn retry, status nào không, vì sao? Retry 400 hay 401 gây hại gì?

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

- **B3.** Ở `ratelimit`, `retry-after` thường ≥ 1 s. Chờ đúng `retry-after` cứu `success_rate` nhưng TTFT thì sao? Bạn chọn đánh đổi nào, dẫn số.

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

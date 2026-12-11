"""Gateway reliability policy — THIS is the file you edit (Parts B and C).

The frozen gateway (vlab/gateway.py) imports this module and calls the hooks
below on every request. The starter version runs, but it is naive on purpose:
no retry, no circuit breaker, no per-tenant limit, no load shedding. Measure
it first (`make baseline`, `make chaos`), then improve one hook at a time and
measure again. Keep every change you can justify with a number.

Rules: standard library only; do not import from vlab/; keep hook signatures.
"""
from __future__ import annotations

import random
import threading
import time

# --------------------------------------------------------------------------
# Tunables. The lab reads these; justify each value in REPORT.md.
# --------------------------------------------------------------------------
CONFIG = {
    "primary_model": "main-large",
    "fallback_model": "fallback-small",          # None = no fallback
    "max_attempts": 2,               # total tries per model (1 = no retry)
    "request_timeout_s": 10.0,       # per provider call
    "max_inflight": 12,             # gateway concurrency threshold (C)
    "tenant_rate_per_s": 10.0,      # token-bucket refill per tenant, requests/s (C)
    "tenant_burst": 12,             # token-bucket capacity per tenant (C)
    "breaker_failure_threshold": 5,  # consecutive failures that open the breaker (B)
    "breaker_reset_s": 2.0,          # how long the breaker stays open (B)
}


# --------------------------------------------------------------------------
# B1 · Retry with backoff
# --------------------------------------------------------------------------
def backoff_delay(attempt: int, retry_after_s: float | None, rng: random.Random) -> float:
    """Seconds to wait before retry number `attempt` (1 = first retry).

    Cap the locally generated jitter at 200 ms and treat Retry-After as
    a minimum wait. The gateway handles the actual sleep.
    """
    # The 50 ms window doubles twice before it reaches the 200 ms cap.
    exponent = min(max(attempt - 1, 0), 2)
    delay = rng.uniform(0.0, 0.050 * 2 ** exponent)
    return max(delay, retry_after_s) if retry_after_s is not None else delay


def is_retryable(status: int) -> bool:
    """Allow retries for timeouts, rate limits and transient upstream errors."""
    return status in (408, 500, 502, 503, 504)


# --------------------------------------------------------------------------
# B2 · Circuit breaker (one instance per model)
# --------------------------------------------------------------------------
class CircuitBreaker:
    """Open after consecutive failures and admit one probe after cooldown."""

    def __init__(self, failure_threshold: int, reset_s: float):
        self.failure_threshold = failure_threshold
        self.reset_s = reset_s
        self.state = "closed"
        self._lock = threading.Lock()
        self._failures = 0
        self._reopen_at = 0.0
        self._generation = 0
        # The gateway calls allow() and record() on the same request thread.
        self._admission = threading.local()

    def allow(self) -> bool:
        with self._lock:
            if self.state == "half-open":
                return False
            if self.state == "open":
                if now() < self._reopen_at:
                    return False
                self.state = "half-open"
            self._admission.generation = self._generation
            return True

    def record(self, success: bool) -> None:
        with self._lock:
            if getattr(self._admission, "generation", None) != self._generation:
                return  # The call was admitted before the breaker opened.
            if success:
                self._failures = 0
                self.state = "closed"
                return
            if self.state == "closed":
                self._failures += 1
                if self._failures < self.failure_threshold:
                    return
            self.state = "open"
            self._failures = 0
            self._reopen_at = now() + self.reset_s
            self._generation += 1


# --------------------------------------------------------------------------
# C1 · Per-tenant token bucket
# --------------------------------------------------------------------------
class TokenBucket:
    """Requests-per-second limit with lazy refill for one tenant."""

    def __init__(self, rate_per_s: float, burst: int):
        self.rate_per_s = rate_per_s
        self.burst = burst
        self.lock = threading.Lock()
        self._tokens = float(burst)
        self._updated_at = now()

    def allow(self) -> bool:
        with self.lock:
            current = now()
            elapsed = current - self._updated_at
            self._tokens = min(self.burst, self._tokens + elapsed * self.rate_per_s)
            self._updated_at = current
            if self._tokens < 1.0:
                return False
            self._tokens -= 1.0
            return True


# --------------------------------------------------------------------------
# C2 · Admission control / load shedding
# --------------------------------------------------------------------------
def should_shed(inflight: int, recent_p95_ttft_ms: float | None) -> bool:
    """Shed when the pre-admission inflight count reaches the threshold."""
    return inflight >= CONFIG["max_inflight"]


def now() -> float:
    return time.monotonic()

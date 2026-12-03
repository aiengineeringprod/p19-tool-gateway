"""Policy: token-bucket rate limit per (tenant, caller, tool).

State is per process. Compose runs a single API worker. A multi-replica deployment needs a shared
limiter (for example Redis), which is listed as deferred in docs/security-and-runbook.md.
"""

import time
from collections.abc import Callable

MAX_TRACKED_KEYS = 10_000


class RateLimiter:
    def __init__(
        self,
        capacity: float,
        refill_per_second: float,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if capacity <= 0 or refill_per_second <= 0:
            raise ValueError("capacity and refill rate must be positive")
        self.capacity = capacity
        self.refill_per_second = refill_per_second
        self._clock = clock
        self._buckets: dict[str, tuple[float, float]] = {}

    def allow(self, key: str, cost: float = 1.0) -> bool:
        now = self._clock()
        tokens, last = self._buckets.get(key, (self.capacity, now))
        tokens = min(self.capacity, tokens + (now - last) * self.refill_per_second)
        allowed = tokens >= cost
        if allowed:
            tokens -= cost
        if key not in self._buckets and len(self._buckets) >= MAX_TRACKED_KEYS:
            self._buckets.pop(next(iter(self._buckets)))
        self._buckets[key] = (tokens, now)
        return allowed

"""Policy: deadlines, bounded retries and backoff.

Only read tools are retried automatically. A timed-out or failed write is never re-executed by
the gateway, because the side effect may already have happened. It is reported as
unknown_outcome, or as failed when the dependency declared it did not act. The caller can then
retry with the same Idempotency-Key, and the stored record or side-effect ledger prevents a
duplicate.
"""

from dataclasses import dataclass


def clamp_deadline(requested: float, maximum: float) -> float:
    return min(max(requested, 0.01), maximum)


@dataclass(frozen=True)
class RetryPolicy:
    max_retries: int
    backoff_base: float
    backoff_cap: float

    def backoff(self, attempt: int) -> float:
        return min(self.backoff_cap, self.backoff_base * (2 ** (attempt - 1)))

    def may_retry(self, *, attempt: int, action_class: str | None, retryable: bool, remaining: float) -> bool:
        """`attempt` is the number of attempts already made (1-based)."""
        if action_class != "read" or not retryable:
            return False
        if attempt > self.max_retries:
            return False
        return remaining > self.backoff(attempt)

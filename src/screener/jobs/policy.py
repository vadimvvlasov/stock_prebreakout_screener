"""Lease, heartbeat and retry timing. Defaults and rationale: ADR-033."""

from dataclasses import dataclass
from datetime import timedelta

DEFAULT_MAX_ATTEMPTS = 3


@dataclass(frozen=True)
class JobPolicy:
    lease_timeout: timedelta = timedelta(seconds=120)
    heartbeat_interval: timedelta = timedelta(seconds=30)
    backoff_base: timedelta = timedelta(seconds=30)
    backoff_cap: timedelta = timedelta(minutes=10)

    def retry_delay(self, attempt: int) -> timedelta:
        """``base * 2^(attempt-1)`` capped; ``attempt`` is the one that failed."""
        exponent = min(max(attempt, 1) - 1, 32)
        return min(self.backoff_base * (2**exponent), self.backoff_cap)

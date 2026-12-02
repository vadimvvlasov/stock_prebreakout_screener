"""Resumable batch fetcher: runs symbols through an injected fetch function.

Pieces are kept apart: ``RetryPolicy`` (attempts and backoff), ``FetchLog``
(append-only JSON lines, read for resume) and ``BatchFetcher`` (the runner).
Nothing here calls ``time.sleep`` or ``datetime.now``; ``sleep`` and ``clock``
are injected. A fetch failure is logged, never replaced by other data.
"""

import json
import logging
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Protocol

from screener.data.yfinance_adapter import (
    EmptyResultError,
    InvalidSymbolError,
    MalformedResultError,
    RateLimitError,
    SnapshotExistsError,
)

logger = logging.getLogger(__name__)

STATUS_OK = "ok"
STATUS_FAILED = "failed"
NON_RETRYABLE = (
    EmptyResultError,
    InvalidSymbolError,
    MalformedResultError,
    SnapshotExistsError,
)

Clock = Callable[[], datetime]
Sleep = Callable[[float], None]


class TickerFetcher(Protocol):
    def __call__(self, symbol: str) -> Path: ...


@dataclass(frozen=True)
class BatchConfig:
    max_attempts: int = 3
    backoff_base_seconds: float = 2.0
    pause_seconds: float = 2.0
    rate_limit_streak: int = 3


@dataclass(frozen=True)
class BatchResult:
    ok: int
    failed: int
    skipped: int
    corrupt_log_lines: int


class RateLimitStreakError(Exception):
    """Too many consecutive rate-limited tickers; the batch was stopped."""

    def __init__(
        self,
        ok: int,
        failed: int,
        skipped: int,
        corrupt_log_lines: int,
        not_attempted: list[str],
    ) -> None:
        super().__init__(
            f"batch stopped by rate limit: {len(not_attempted)} symbols not attempted"
        )
        self.ok = ok
        self.failed = failed
        self.skipped = skipped
        self.corrupt_log_lines = corrupt_log_lines
        self.not_attempted = not_attempted


@dataclass(frozen=True)
class Outcome:
    """Final result of one ticker after all attempts."""

    path: Path | None
    error: Exception | None
    attempts: int


class RetryPolicy:
    def __init__(self, config: BatchConfig, sleep: Sleep) -> None:
        self._config = config
        self._sleep = sleep

    def run(self, symbol: str, fetch: TickerFetcher) -> Outcome:
        attempt = 0
        while True:
            attempt += 1
            try:
                return Outcome(fetch(symbol), None, attempt)
            except NON_RETRYABLE as error:
                return Outcome(None, error, attempt)
            except Exception as error:  # noqa: BLE001 - any failure is retried
                if attempt >= self._config.max_attempts:
                    return Outcome(None, error, attempt)
                self._sleep(self._config.backoff_base_seconds * 2 ** (attempt - 1))


class FetchLog:
    """Append-only JSON-lines log of per-ticker outcomes."""

    def __init__(self, path: Path, clock: Clock) -> None:
        self._path = path
        self._clock = clock

    def read_done(self) -> tuple[set[str], int]:
        """Return symbols with an ``ok`` line and the number of corrupt lines."""
        done: set[str] = set()
        corrupt = 0
        if not self._path.exists():
            return done, corrupt
        text = self._path.read_text(encoding="utf-8", errors="replace")
        for number, line in enumerate(text.split("\n"), start=1):
            if not line.strip():
                continue
            record = self._parse(line)
            if record is None:
                corrupt += 1
                logger.warning(
                    "%s line %d: corrupt fetch log line skipped", self._path, number
                )
            elif record["status"] == STATUS_OK:
                done.add(record["symbol"])
        return done, corrupt

    @staticmethod
    def _parse(line: str) -> dict[str, str] | None:
        try:
            record = json.loads(line)
        except ValueError:
            return None
        if not isinstance(record, dict):
            return None
        if not isinstance(record.get("symbol"), str):
            return None
        if record.get("status") not in (STATUS_OK, STATUS_FAILED):
            return None
        return record

    def append(self, symbol: str, outcome: Outcome) -> None:
        error = outcome.error
        reason = None
        if error is not None:
            reason = str(error)
            if symbol not in reason:
                reason = f"{symbol}: {reason}"
        record = {
            "symbol": symbol,
            "status": STATUS_OK if error is None else STATUS_FAILED,
            "reason": reason,
            "error": None if error is None else type(error).__name__,
            "attempts": outcome.attempts,
            "logged_at": self._clock().astimezone(UTC).isoformat(),
            "path": None if outcome.path is None else str(outcome.path),
        }
        self._path.parent.mkdir(parents=True, exist_ok=True)
        prefix = b"\n" if self._needs_newline() else b""
        data = prefix + json.dumps(record).encode("utf-8") + b"\n"
        with self._path.open("ab") as handle:
            handle.write(data)
            handle.flush()

    def _needs_newline(self) -> bool:
        if not self._path.exists() or self._path.stat().st_size == 0:
            return False
        with self._path.open("rb") as handle:
            handle.seek(-1, 2)
            return handle.read(1) != b"\n"


class BatchFetcher:
    def __init__(
        self,
        fetch: TickerFetcher,
        log: FetchLog,
        sleep: Sleep,
        config: BatchConfig,
    ) -> None:
        self._fetch = fetch
        self._log = log
        self._sleep = sleep
        self._config = config
        self._retry = RetryPolicy(config, sleep)

    def run(self, symbols: Iterable[str]) -> BatchResult:
        unique = list(dict.fromkeys(symbols))
        if not unique:
            return BatchResult(0, 0, 0, 0)
        done, corrupt = self._log.read_done()
        ok = failed = skipped = streak = 0
        fetched_any = False
        for index, symbol in enumerate(unique):
            if symbol in done:
                skipped += 1
                continue
            if fetched_any:
                self._sleep(self._config.pause_seconds)
            fetched_any = True
            outcome = self._retry.run(symbol, self._fetch)
            self._log.append(symbol, outcome)
            if outcome.error is None:
                ok += 1
                streak = 0
                continue
            failed += 1
            streak = streak + 1 if isinstance(outcome.error, RateLimitError) else 0
            if streak >= self._config.rate_limit_streak:
                rest = [s for s in unique[index + 1 :] if s not in done]
                raise RateLimitStreakError(ok, failed, skipped, corrupt, rest)
        return BatchResult(ok, failed, skipped, corrupt)


def fetch_batch(
    symbols: Iterable[str],
    fetch: TickerFetcher,
    log_path: Path,
    sleep: Sleep,
    clock: Clock,
    config: BatchConfig = BatchConfig(),
) -> BatchResult:
    """Fetch ``symbols`` one by one, resuming from the log at ``log_path``."""
    return BatchFetcher(fetch, FetchLog(log_path, clock), sleep, config).run(symbols)

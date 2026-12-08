"""API settings read from ``SCREENER_*`` environment variables."""

import re
from collections.abc import Mapping
from dataclasses import dataclass

PREFIX = "SCREENER_"
LOG_LEVELS = ("DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL")
DEFAULT_IDEMPOTENCY_TTL_SECONDS = 24 * 60 * 60
DEFAULT_HEALTH_PROBE_TIMEOUT_SECONDS = 3
DEFAULT_WORKER_STALE_AFTER_SECONDS = 30
_COMMIT = re.compile(r"[0-9a-f]{7,40}")


class SettingsError(ValueError):
    """An environment variable has an invalid value. The message names it."""


@dataclass(frozen=True)
class Settings:
    cors_origins: tuple[str, ...] = ()
    log_level: str = "INFO"
    host: str = "127.0.0.1"
    port: int = 8000
    # Run endpoints (#68). Without a database URL the run and job routes answer
    # 503 JOB_QUEUE_UNAVAILABLE; creation answers 503 RUN_HANDLER_NOT_AVAILABLE.
    database_url: str | None = None
    snapshots_dir: str = "data/snapshots"
    idempotency_ttl_seconds: int = DEFAULT_IDEMPOTENCY_TTL_SECONDS
    # Git SHA of the running build, stored in run provenance; None when unknown.
    algorithm_commit: str | None = None
    # Readiness (#271, ADR-037): each probe answers within this bound, and a
    # worker whose newest liveness beat is older than the threshold is degraded.
    health_probe_timeout_seconds: int = DEFAULT_HEALTH_PROBE_TIMEOUT_SECONDS
    worker_stale_after_seconds: int = DEFAULT_WORKER_STALE_AFTER_SECONDS

    @classmethod
    def from_env(cls, environ: Mapping[str, str]) -> "Settings":
        defaults = cls()
        return cls(
            cors_origins=_origins(environ.get(PREFIX + "CORS_ORIGINS", "")),
            log_level=_log_level(environ.get(PREFIX + "LOG_LEVEL")) or defaults.log_level,
            host=environ.get(PREFIX + "HOST") or defaults.host,
            port=_port(environ.get(PREFIX + "PORT"), defaults.port),
            database_url=environ.get(PREFIX + "DATABASE_URL") or None,
            snapshots_dir=environ.get(PREFIX + "SNAPSHOTS_DIR") or defaults.snapshots_dir,
            idempotency_ttl_seconds=_positive(
                environ.get(PREFIX + "IDEMPOTENCY_TTL_SECONDS"),
                "IDEMPOTENCY_TTL_SECONDS",
                defaults.idempotency_ttl_seconds,
            ),
            algorithm_commit=_commit(environ.get(PREFIX + "ALGORITHM_COMMIT")),
            health_probe_timeout_seconds=_positive(
                environ.get(PREFIX + "HEALTH_PROBE_TIMEOUT_SECONDS"),
                "HEALTH_PROBE_TIMEOUT_SECONDS",
                defaults.health_probe_timeout_seconds,
            ),
            worker_stale_after_seconds=_positive(
                environ.get(PREFIX + "WORKER_STALE_AFTER_SECONDS"),
                "WORKER_STALE_AFTER_SECONDS",
                defaults.worker_stale_after_seconds,
            ),
        )


def _origins(raw: str) -> tuple[str, ...]:
    return tuple(part.strip() for part in raw.split(",") if part.strip())


def _log_level(raw: str | None) -> str | None:
    if not raw:
        return None
    level = raw.strip().upper()
    if level not in LOG_LEVELS:
        raise SettingsError(
            f"{PREFIX}LOG_LEVEL must be one of {', '.join(LOG_LEVELS)}, got {raw!r}"
        )
    return level


def _port(raw: str | None, default: int) -> int:
    if not raw:
        return default
    try:
        port = int(raw)
    except ValueError:
        raise SettingsError(f"{PREFIX}PORT must be an integer, got {raw!r}") from None
    if not 1 <= port <= 65535:
        raise SettingsError(f"{PREFIX}PORT must be between 1 and 65535, got {raw!r}")
    return port


def _positive(raw: str | None, name: str, default: int) -> int:
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        raise SettingsError(f"{PREFIX}{name} must be a positive integer, got {raw!r}") from None
    if value < 1:
        raise SettingsError(f"{PREFIX}{name} must be a positive integer, got {raw!r}")
    return value


def _commit(raw: str | None) -> str | None:
    if not raw:
        return None
    value = raw.strip().lower()
    if not _COMMIT.fullmatch(value):
        raise SettingsError(f"{PREFIX}ALGORITHM_COMMIT must be a git SHA (7-40 hex characters)")
    return value

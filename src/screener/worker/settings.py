"""Worker settings from ``SCREENER_*`` environment variables.

A variable that is not set takes its default; one that is set but empty or
invalid is an error at startup, never silently replaced.
"""

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import timedelta

from screener.jobs.policy import DEFAULT_MAX_ATTEMPTS, JobPolicy

PREFIX = "SCREENER_"


class WorkerSettingsError(ValueError):
    """An environment variable is missing or has an invalid value."""


@dataclass(frozen=True)
class WorkerSettings:
    database_url: str
    concurrency: int = 1
    poll_interval: timedelta = timedelta(seconds=2)
    shutdown_grace: timedelta = timedelta(seconds=30)
    max_attempts: int = DEFAULT_MAX_ATTEMPTS
    policy: JobPolicy = field(default_factory=JobPolicy)

    @classmethod
    def from_env(cls, environ: Mapping[str, str]) -> "WorkerSettings":
        defaults = cls(database_url="")
        policy_defaults = defaults.policy
        policy = JobPolicy(
            lease_timeout=_seconds(environ, "JOB_LEASE_TIMEOUT_SECONDS", policy_defaults.lease_timeout),
            heartbeat_interval=_seconds(
                environ, "JOB_HEARTBEAT_INTERVAL_SECONDS", policy_defaults.heartbeat_interval
            ),
            backoff_base=_seconds(environ, "JOB_BACKOFF_BASE_SECONDS", policy_defaults.backoff_base),
            backoff_cap=_seconds(environ, "JOB_BACKOFF_CAP_SECONDS", policy_defaults.backoff_cap),
        )
        if policy.heartbeat_interval >= policy.lease_timeout:
            raise WorkerSettingsError(
                f"{PREFIX}JOB_HEARTBEAT_INTERVAL_SECONDS must be below "
                f"{PREFIX}JOB_LEASE_TIMEOUT_SECONDS"
            )
        if policy.backoff_cap < policy.backoff_base:
            raise WorkerSettingsError(
                f"{PREFIX}JOB_BACKOFF_CAP_SECONDS must not be below "
                f"{PREFIX}JOB_BACKOFF_BASE_SECONDS"
            )
        return cls(
            database_url=_required(environ, "DATABASE_URL"),
            concurrency=_integer(environ, "WORKER_CONCURRENCY", defaults.concurrency),
            poll_interval=_seconds(environ, "WORKER_POLL_INTERVAL_SECONDS", defaults.poll_interval),
            shutdown_grace=_seconds(
                environ, "WORKER_SHUTDOWN_GRACE_SECONDS", defaults.shutdown_grace
            ),
            max_attempts=_integer(environ, "JOB_MAX_ATTEMPTS", defaults.max_attempts),
            policy=policy,
        )


def _raw(environ: Mapping[str, str], name: str) -> str | None:
    value = environ.get(PREFIX + name)
    if value is not None and not value.strip():
        raise WorkerSettingsError(f"{PREFIX}{name} is set but empty")
    return value


def _required(environ: Mapping[str, str], name: str) -> str:
    value = _raw(environ, name)
    if value is None:
        raise WorkerSettingsError(f"{PREFIX}{name} is required")
    return value.strip()


def _parse(environ: Mapping[str, str], name: str, kind: Callable[[str], float], what: str):
    raw = _raw(environ, name)
    if raw is None:
        return None
    try:
        value = kind(raw.strip())
    except ValueError:
        raise WorkerSettingsError(f"{PREFIX}{name} must be {what}, got {raw!r}") from None
    if not value > 0 or value == float("inf"):
        raise WorkerSettingsError(f"{PREFIX}{name} must be {what}, got {raw!r}")
    return value


def _integer(environ: Mapping[str, str], name: str, default: int) -> int:
    value = _parse(environ, name, int, "a positive integer")
    return default if value is None else value


def _seconds(environ: Mapping[str, str], name: str, default: timedelta) -> timedelta:
    value = _parse(environ, name, float, "a positive number of seconds")
    return default if value is None else timedelta(seconds=value)

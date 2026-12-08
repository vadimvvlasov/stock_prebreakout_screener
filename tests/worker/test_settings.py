from datetime import timedelta

import pytest

from screener.worker.settings import WorkerSettings, WorkerSettingsError

URL = {"SCREENER_DATABASE_URL": "postgresql://x/y"}


def test_defaults_match_adr_033():
    s = WorkerSettings.from_env(URL)
    assert (s.concurrency, s.poll_interval, s.max_attempts) == (1, timedelta(seconds=2), 3)
    assert (s.policy.lease_timeout, s.policy.heartbeat_interval) == (
        timedelta(seconds=120), timedelta(seconds=30),
    )
    assert (s.policy.backoff_base, s.policy.backoff_cap) == (
        timedelta(seconds=30), timedelta(minutes=10),
    )


def test_every_variable_is_read():
    s = WorkerSettings.from_env({
        **URL,
        "SCREENER_WORKER_CONCURRENCY": "4",
        "SCREENER_WORKER_POLL_INTERVAL_SECONDS": "0.5",
        "SCREENER_WORKER_SHUTDOWN_GRACE_SECONDS": "7",
        "SCREENER_JOB_LEASE_TIMEOUT_SECONDS": "60",
        "SCREENER_JOB_HEARTBEAT_INTERVAL_SECONDS": "10",
        "SCREENER_JOB_BACKOFF_BASE_SECONDS": "5",
        "SCREENER_JOB_BACKOFF_CAP_SECONDS": "50",
        "SCREENER_JOB_MAX_ATTEMPTS": "9",
    })
    assert (s.concurrency, s.poll_interval, s.shutdown_grace, s.max_attempts) == (
        4, timedelta(seconds=0.5), timedelta(seconds=7), 9,
    )
    assert (s.policy.lease_timeout, s.policy.heartbeat_interval) == (
        timedelta(seconds=60), timedelta(seconds=10),
    )
    assert (s.policy.backoff_base, s.policy.backoff_cap) == (
        timedelta(seconds=5), timedelta(seconds=50),
    )


def test_missing_database_url_is_rejected():
    with pytest.raises(WorkerSettingsError, match="SCREENER_DATABASE_URL"):
        WorkerSettings.from_env({})


@pytest.mark.parametrize(
    "name",
    [
        "SCREENER_DATABASE_URL", "SCREENER_WORKER_CONCURRENCY",
        "SCREENER_WORKER_POLL_INTERVAL_SECONDS", "SCREENER_JOB_LEASE_TIMEOUT_SECONDS",
        "SCREENER_JOB_HEARTBEAT_INTERVAL_SECONDS", "SCREENER_JOB_BACKOFF_BASE_SECONDS",
        "SCREENER_JOB_BACKOFF_CAP_SECONDS", "SCREENER_JOB_MAX_ATTEMPTS",
    ],
)
@pytest.mark.parametrize("bad", ["", "  "])
def test_empty_value_is_rejected_not_defaulted(name, bad):
    with pytest.raises(WorkerSettingsError, match=name):
        WorkerSettings.from_env({**URL, name: bad})


@pytest.mark.parametrize(
    ("name", "bad"),
    [
        ("SCREENER_WORKER_CONCURRENCY", "0"),
        ("SCREENER_WORKER_CONCURRENCY", "-1"),
        ("SCREENER_WORKER_CONCURRENCY", "two"),
        ("SCREENER_WORKER_CONCURRENCY", "1.5"),
        ("SCREENER_JOB_MAX_ATTEMPTS", "0"),
        ("SCREENER_WORKER_POLL_INTERVAL_SECONDS", "abc"),
        ("SCREENER_WORKER_POLL_INTERVAL_SECONDS", "0"),
        ("SCREENER_WORKER_POLL_INTERVAL_SECONDS", "inf"),
        ("SCREENER_WORKER_POLL_INTERVAL_SECONDS", "nan"),
    ],
)
def test_invalid_value_is_rejected(name, bad):
    with pytest.raises(WorkerSettingsError, match=name):
        WorkerSettings.from_env({**URL, name: bad})


def test_heartbeat_interval_not_below_lease_is_rejected():
    env = {**URL, "SCREENER_JOB_HEARTBEAT_INTERVAL_SECONDS": "120"}
    with pytest.raises(WorkerSettingsError, match="HEARTBEAT"):
        WorkerSettings.from_env(env)


def test_backoff_cap_below_base_is_rejected():
    env = {**URL, "SCREENER_JOB_BACKOFF_CAP_SECONDS": "10"}
    with pytest.raises(WorkerSettingsError, match="BACKOFF_CAP"):
        WorkerSettings.from_env(env)

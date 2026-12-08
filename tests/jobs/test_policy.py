from datetime import timedelta

import pytest

from screener.jobs.policy import JobPolicy


@pytest.mark.parametrize(
    ("attempt", "seconds"),
    [(1, 30), (2, 60), (3, 120), (4, 240), (5, 480), (6, 600), (7, 600), (1000, 600)],
)
def test_retry_delay_doubles_from_base_and_is_capped_at_ten_minutes(attempt, seconds):
    assert JobPolicy().retry_delay(attempt) == timedelta(seconds=seconds)

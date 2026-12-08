import pytest

from screener.jobs.params import decode_request, encode_request, params_hash
from screener.services.errors import InvalidRunParamsError
from screener.services.models import RunType
from tests.support.jobs import BACKTEST_PARAMS, SCREENER_PARAMS


def test_params_hash_ignores_key_order():
    assert params_hash({"a": 1, "b": {"x": 1, "y": 2}}) == params_hash({"b": {"y": 2, "x": 1}, "a": 1})


def test_params_hash_differs_for_different_params():
    assert params_hash({"a": 1}) != params_hash({"a": 2})


def test_params_hash_is_sha256_of_canonical_json():
    # sha256 of the bytes {"a":1} (compact, sorted), computed with `printf '{"a":1}' | sha256sum`
    assert params_hash({"a": 1}) == (
        "015abd7f5cc57a2dd94b7590f04ad8084273905ee33ec5cebeae62276a97f862"
    )


@pytest.mark.parametrize(
    ("run_type", "params"),
    [(RunType.SCREENER, SCREENER_PARAMS), (RunType.BACKTEST, BACKTEST_PARAMS)],
)
def test_encode_decode_round_trip(run_type, params):
    request = decode_request(run_type, params)
    assert encode_request(request) == params


@pytest.mark.parametrize(
    "params",
    [{}, {"snapshot_id": 1}, {**SCREENER_PARAMS, "as_of_date": "not-a-date"}],
)
def test_decode_malformed_params_raises_invalid_params(params):
    with pytest.raises(InvalidRunParamsError):
        decode_request(RunType.SCREENER, params)

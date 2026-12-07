"""Tests for the versioned execution-model config (task 50, ADR-022)."""

import math

import pytest

from screener.execution.execution_model import (
    DEFAULT_EXECUTION_MODEL,
    ExecutionModel,
)


def test_default_model_is_exec_v1_with_10_bps_slippage_and_no_commission():
    assert DEFAULT_EXECUTION_MODEL == ExecutionModel(
        version="exec-v1", slippage_bps=10.0, commission_bps=0.0
    )


def test_rates_are_bps_divided_by_ten_thousand():
    # 10 bps -> 0.001, 5 bps -> 0.0005
    model = ExecutionModel(version="x", slippage_bps=10.0, commission_bps=5.0)
    assert model.slippage_rate == pytest.approx(0.001)
    assert model.commission_rate == pytest.approx(0.0005)


def test_model_is_frozen():
    with pytest.raises(AttributeError):
        DEFAULT_EXECUTION_MODEL.slippage_bps = 0.0  # type: ignore[misc]


def test_zero_bps_is_allowed_for_both_rates():
    model = ExecutionModel(version="zero", slippage_bps=0.0, commission_bps=0.0)
    assert (model.slippage_rate, model.commission_rate) == (0.0, 0.0)


@pytest.mark.parametrize("version", ["", "   "], ids=["empty", "blank"])
def test_empty_version_raises(version):
    with pytest.raises(ValueError, match="version"):
        ExecutionModel(version=version, slippage_bps=10.0, commission_bps=0.0)


def test_non_str_version_raises():
    with pytest.raises(TypeError, match="version"):
        ExecutionModel(version=1, slippage_bps=10.0, commission_bps=0.0)  # type: ignore[arg-type]


@pytest.mark.parametrize("field", ["slippage_bps", "commission_bps"])
@pytest.mark.parametrize("bad", [math.nan, math.inf, -math.inf, -0.01], ids=repr)
def test_nan_infinite_or_negative_bps_raises(field, bad):
    kwargs = {"slippage_bps": 10.0, "commission_bps": 0.0, field: bad}
    with pytest.raises(ValueError, match=field):
        ExecutionModel(version="exec-v1", **kwargs)


@pytest.mark.parametrize("field", ["slippage_bps", "commission_bps"])
@pytest.mark.parametrize("bad", ["10", None, True], ids=repr)
def test_non_number_bps_raises(field, bad):
    kwargs = {"slippage_bps": 10.0, "commission_bps": 0.0, field: bad}
    with pytest.raises(TypeError, match=field):
        ExecutionModel(version="exec-v1", **kwargs)

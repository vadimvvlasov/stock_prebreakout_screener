import pytest

from screener.services.errors import (
    DuplicateRegistrationError,
    InvalidProgressError,
    RunHandlerNotAvailableError,
    SyntheticHandlerError,
)
from screener.services.handlers import (
    HandlerRegistry,
    Progress,
    RunCancelled,
    build_production_handler_registry,
    raise_if_cancelled,
)
from screener.services.models import BacktestRunRequest, RunType
from tests.support.services import FakeHandler, FakeRunContext, SyntheticAllowedRegistry

REQUEST = BacktestRunRequest("s", "r", "m", *(__import__("datetime").date(2024, 1, d) for d in (1, 2)))


@pytest.mark.parametrize(
    ("completed", "total"), [(0, 0), (0, 5), (5, 5), (3, None)]
)
def test_progress_valid_values_accepted(completed, total):
    assert Progress(completed, total, "bars").total == total


@pytest.mark.parametrize(
    ("completed", "total", "unit"),
    [(6, 5, "bars"), (-1, 5, "bars"), (0, -1, "bars"), (1, 2, " "), (True, 2, "bars"), (1.5, 2, "bars")],
)
def test_progress_violations_raise(completed, total, unit):
    with pytest.raises(InvalidProgressError):
        Progress(completed, total, unit)


def test_context_rejects_bad_progress_call():
    with pytest.raises(InvalidProgressError):
        FakeRunContext().report_progress(3, 2, "step")


def test_fake_run_completes_and_reports_synthetic_result():
    ctx = FakeRunContext()
    ref = FakeHandler(steps=3).execute(REQUEST, ctx)
    assert ref.synthetic is True
    assert [(p.completed, p.total) for p in ctx.progress] == [(1, 3), (2, 3), (3, 3)]


def test_cancel_before_run_raises_before_any_progress():
    ctx = FakeRunContext()
    ctx.cancel_requested = True
    with pytest.raises(RunCancelled):
        FakeHandler().execute(REQUEST, ctx)
    assert ctx.progress == []


def test_cancel_during_run_stops_after_current_step():
    ctx = FakeRunContext(cancel_after_heartbeats=2)
    with pytest.raises(RunCancelled):
        FakeHandler(steps=5).execute(REQUEST, ctx)
    assert len(ctx.progress) == 2


def test_raise_if_cancelled_is_silent_when_not_requested():
    raise_if_cancelled(FakeRunContext())


def test_new_handler_registry_has_no_handlers():
    registry = HandlerRegistry()
    assert not registry.has(RunType.SCREENER)
    with pytest.raises(RunHandlerNotAvailableError) as caught:
        registry.get(RunType.SCREENER)
    assert caught.value.code == "RUN_HANDLER_NOT_AVAILABLE"


def test_production_registry_refuses_synthetic_handler():
    with pytest.raises(SyntheticHandlerError):
        build_production_handler_registry({RunType.SCREENER: FakeHandler()})


def test_production_registry_refuses_synthetic_on_direct_register():
    with pytest.raises(SyntheticHandlerError):
        HandlerRegistry().register(RunType.BACKTEST, FakeHandler())


def test_production_registry_builder_with_nothing_is_empty():
    assert not build_production_handler_registry().has(RunType.SCREENER)


def test_registering_a_type_twice_raises():
    registry = SyntheticAllowedRegistry()
    registry.register(RunType.SCREENER, FakeHandler())
    with pytest.raises(DuplicateRegistrationError):
        registry.register(RunType.SCREENER, FakeHandler())

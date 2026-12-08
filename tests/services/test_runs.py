from datetime import date

import pytest

from screener.domain.enums import PitLabel
from screener.services.errors import (
    ExecutionModelNotFoundError,
    InvalidRunParamsError,
    RuleVersionNotFoundError,
    RunHandlerNotAvailableError,
    RunNotFoundError,
    ServiceError,
    SnapshotInvalidError,
    SnapshotNotFoundError,
)
from screener.services.handlers import HandlerRegistry
from screener.services.models import (
    BacktestResult,
    BacktestRunRequest,
    DataKind,
    RunReceipt,
    RunType,
    ScreenerRunRequest,
    ScreenerRunResult,
    SnapshotInfo,
    SnapshotStatus,
)
from screener.services.registries import (
    ExecutionModelRegistry,
    ExecutionModelVersion,
    RuleSetRegistry,
    RuleSetVersion,
)
from screener.services.runs import RunCreationService, RunQueryService
from tests.support.services import (
    FakeRunStore,
    FakeSnapshotCatalog,
    RecordingSubmitter,
    registry_with_fakes,
)

D1, D2 = date(2024, 1, 1), date(2024, 1, 31)
OK = SnapshotInfo("snap", SnapshotStatus.OK, DataKind.REAL, None)
BAD = SnapshotInfo("bad", SnapshotStatus.INVALID, None, None)


def build(handlers=None, rules=True, models=True):
    rule_sets, execution_models = RuleSetRegistry(), ExecutionModelRegistry()
    if rules:
        rule_sets.register("r1", RuleSetVersion("r1"))
    if models:
        execution_models.register("m1", ExecutionModelVersion("m1"))
    submitter = RecordingSubmitter()
    service = RunCreationService(
        FakeSnapshotCatalog([OK, BAD]),
        rule_sets,
        execution_models,
        handlers if handlers is not None else registry_with_fakes(RunType.SCREENER, RunType.BACKTEST),
        submitter,
    )
    return service, submitter


def screener(service, **over):
    args = {"snapshot_id": "snap", "rule_set_version_id": "r1", "as_of_date": D1} | over
    return service.create_screener_run(**args)


def backtest(service, **over):
    args = {
        "snapshot_id": "snap",
        "rule_set_version_id": "r1",
        "execution_model_version_id": "m1",
        "start_date": D1,
        "end_date": D2,
    } | over
    return service.create_backtest_run(**args)


def test_create_screener_run_submits_immutable_request_and_returns_receipt():
    service, submitter = build()
    assert screener(service) == RunReceipt("run-1", RunType.SCREENER)
    assert submitter.submitted == [ScreenerRunRequest("snap", "r1", D1)]
    with pytest.raises(AttributeError):
        submitter.submitted[0].snapshot_id = "x"


def test_create_backtest_run_submits_request():
    service, submitter = build()
    assert backtest(service).run_type is RunType.BACKTEST
    assert submitter.submitted == [BacktestRunRequest("snap", "r1", "m1", D1, D2)]


def test_empty_registries_reject_runs_and_submit_nothing():
    service, submitter = build(rules=False, models=False)
    with pytest.raises(RuleVersionNotFoundError):
        screener(service)
    with pytest.raises(RuleVersionNotFoundError):
        backtest(service)
    assert submitter.submitted == []


def test_unknown_execution_model_rejected():
    service, submitter = build(models=False)
    with pytest.raises(ExecutionModelNotFoundError):
        backtest(service)
    assert submitter.submitted == []


def test_unknown_snapshot_raises_not_found():
    service, submitter = build()
    with pytest.raises(SnapshotNotFoundError):
        screener(service, snapshot_id="nope")
    assert submitter.submitted == []


def test_invalid_snapshot_raises_distinct_error_not_not_found():
    service, submitter = build()
    with pytest.raises(SnapshotInvalidError) as caught:
        backtest(service, snapshot_id="bad")
    assert not isinstance(caught.value, SnapshotNotFoundError)
    assert submitter.submitted == []


@pytest.mark.parametrize("over", [{"rule_set_version_id": None}, {"rule_set_version_id": " "}, {"snapshot_id": ""}, {"as_of_date": "2024-01-01"}])
def test_screener_missing_or_malformed_params_are_validation_errors(over):
    service, submitter = build()
    with pytest.raises(InvalidRunParamsError) as caught:
        screener(service, **over)
    assert caught.value.code == "VALIDATION_ERROR"
    assert submitter.submitted == []


@pytest.mark.parametrize("over", [{"execution_model_version_id": None}, {"start_date": D2, "end_date": D1}, {"end_date": None}])
def test_backtest_missing_or_malformed_params_are_validation_errors(over):
    service, submitter = build()
    with pytest.raises(InvalidRunParamsError):
        backtest(service, **over)
    assert submitter.submitted == []


def test_backtest_same_start_and_end_date_is_accepted():
    service, _ = build()
    assert backtest(service, start_date=D1, end_date=D1).run_id == "run-1"


@pytest.mark.parametrize("create", [screener, backtest])
def test_no_handler_registered_raises_and_submits_nothing(create):
    service, submitter = build(handlers=HandlerRegistry())
    with pytest.raises(RunHandlerNotAvailableError):
        create(service)
    assert submitter.submitted == []


def test_only_registered_run_type_is_creatable():
    service, submitter = build(handlers=registry_with_fakes(RunType.SCREENER))
    screener(service)
    with pytest.raises(RunHandlerNotAvailableError):
        backtest(service)
    assert len(submitter.submitted) == 1


def test_get_runs_return_stored_results_with_provenance():
    s = ScreenerRunResult("a", "snap", "r1", (PitLabel.PIT_PARTIAL,), None)
    b = BacktestResult("b", "snap", None, None, None)
    query = RunQueryService(FakeRunStore([s], [b]))
    assert query.get_screener_run("a") == s
    assert query.get_backtest("b").rule_version is None
    assert query.get_backtest("b").pit_labels is None


def test_get_runs_unknown_id_raises_run_not_found():
    query = RunQueryService(FakeRunStore())
    for call in (query.get_screener_run, query.get_backtest):
        with pytest.raises(RunNotFoundError) as caught:
            call("missing")
        assert caught.value.code == "RUN_NOT_FOUND"


def test_screener_id_is_not_found_as_backtest():
    s = ScreenerRunResult("a", "snap", "r1", None, None)
    with pytest.raises(RunNotFoundError):
        RunQueryService(FakeRunStore([s])).get_backtest("a")


def test_all_service_errors_share_base_and_have_string_code():
    from screener.services import errors

    classes = [c for c in vars(errors).values() if isinstance(c, type) and issubclass(c, ServiceError) and c is not ServiceError]
    assert len(classes) >= 10
    assert all(isinstance(c.code, str) and c.code for c in classes)

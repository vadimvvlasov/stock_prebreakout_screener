from datetime import date

import pytest

from screener.domain.enums import AdjustmentMode, PitLabel
from screener.services.errors import (
    DateAfterDataThroughError,
    ExecutionModelNotFoundError,
    IdempotencyConflictError,
    InvalidRunParamsError,
    RuleVersionNotFoundError,
    RunHandlerNotAvailableError,
    ServiceError,
    SnapshotInvalidError,
    SnapshotNotFoundError,
)
from screener.services.handlers import HandlerRegistry
from screener.services.models import (
    BacktestRunRequest,
    DataKind,
    DataQualitySummary,
    IdempotencyKey,
    JobStatus,
    PitInfo,
    RunReceipt,
    RunType,
    ScreenerRunRequest,
    SnapshotInfo,
    SnapshotStatus,
)
from screener.services.provenance import BuildInfo, ProvenanceBuilder
from screener.services.registries import (
    ExecutionModelRegistry,
    ExecutionModelVersion,
    RuleSetRegistry,
    RuleSetVersion,
)
from screener.services.runs import RunCreationService
from tests.support.services import (
    CREATED_AT,
    FakeSnapshotCatalog,
    RecordingSubmitter,
    registry_with_fakes,
)

D1, D2 = date(2024, 1, 1), date(2024, 1, 31)
OK = SnapshotInfo("snap", SnapshotStatus.OK, DataKind.REAL, None)
BAD = SnapshotInfo("bad", SnapshotStatus.INVALID, None, None)
# data_through 2024-01-31: D2 is exactly on it, 2024-02-01 is one session past.
FULL = SnapshotInfo(
    "full",
    SnapshotStatus.OK,
    DataKind.SYNTHETIC,
    (PitLabel.SURVIVORSHIP_BIASED,),
    snapshot_hash="h" * 64,
    provider_id="yfinance",
    provider_version="1.0",
    universe_snapshot_id="u1",
    adjustment_mode=AdjustmentMode.SPLIT_ADJUSTED,
    data_through=D2,
    pit_limitations=("Current universe only",),
    data_quality=DataQualitySummary(3, 1, 30, 29),
)
KEY = IdempotencyKey("local", "k1")


def build(handlers=None, rules=True, models=True, commit=None):
    rule_sets, execution_models = RuleSetRegistry(), ExecutionModelRegistry()
    if rules:
        rule_sets.register("r1", RuleSetVersion("r1"))
    if models:
        execution_models.register("m1", ExecutionModelVersion("m1"))
    submitter = RecordingSubmitter()
    service = RunCreationService(
        FakeSnapshotCatalog([OK, BAD, FULL]),
        rule_sets,
        execution_models,
        handlers if handlers is not None else registry_with_fakes(RunType.SCREENER, RunType.BACKTEST),
        submitter,
        ProvenanceBuilder(BuildInfo(commit)),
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
    assert screener(service) == RunReceipt(
        "run-1", RunType.SCREENER, "job-1", JobStatus.QUEUED, CREATED_AT
    )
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


def test_all_service_errors_share_base_and_have_string_code():
    from screener.services import errors

    classes = [c for c in vars(errors).values() if isinstance(c, type) and issubclass(c, ServiceError) and c is not ServiceError]
    assert len(classes) >= 10
    assert all(isinstance(c.code, str) and c.code for c in classes)


def test_provenance_copies_snapshot_request_and_build_facts():
    service, submitter = build(commit="abc1234")
    backtest(service, snapshot_id="full")
    p = submitter.submissions[0].provenance
    assert (p.snapshot_id, p.snapshot_hash, p.provider_id, p.provider_version) == (
        "full", "h" * 64, "yfinance", "1.0",
    )
    assert (p.universe_snapshot_id, p.rule_set_version_id, p.execution_model_version_id) == (
        "u1", "r1", "m1",
    )
    assert (p.algorithm_commit, p.as_of_date, p.start_date, p.end_date) == ("abc1234", None, D1, D2)
    assert (p.data_through, p.adjustment_mode, p.data_kind) == (
        D2, AdjustmentMode.SPLIT_ADJUSTED, DataKind.SYNTHETIC,
    )
    assert p.pit == PitInfo((PitLabel.SURVIVORSHIP_BIASED,), ("Current universe only",))
    assert p.data_quality == DataQualitySummary(3, 1, 30, 29)


def test_provenance_unknown_facts_stay_none_not_defaulted():
    service, submitter = build()
    screener(service)
    p = submitter.submissions[0].provenance
    assert (p.snapshot_hash, p.provider_id, p.algorithm_commit, p.data_through) == (None,) * 4
    assert (p.adjustment_mode, p.pit, p.data_quality) == (None, PitInfo(None, None), None)
    assert (p.as_of_date, p.start_date, p.execution_model_version_id) == (D1, None, None)


@pytest.mark.parametrize(
    ("as_of", "accepted"), [(date(2024, 1, 30), True), (D2, True), (date(2024, 2, 1), False)]
)
def test_as_of_date_after_data_through_is_rejected(as_of, accepted):
    service, submitter = build()
    if accepted:
        screener(service, snapshot_id="full", as_of_date=as_of)
    else:
        with pytest.raises(DateAfterDataThroughError) as caught:
            screener(service, snapshot_id="full", as_of_date=as_of)
        assert caught.value.code == "VALIDATION_ERROR"
    assert len(submitter.submissions) == int(accepted)


def test_backtest_end_date_after_data_through_is_rejected():
    service, submitter = build()
    with pytest.raises(DateAfterDataThroughError):
        backtest(service, snapshot_id="full", end_date=date(2024, 2, 1))
    assert submitter.submissions == []


def test_same_key_same_request_replays_without_second_submission():
    service, submitter = build()
    first = screener(service, idempotency=KEY)
    assert screener(service, idempotency=KEY) == first
    assert len(submitter.submissions) == 1


def test_same_key_other_payload_conflicts():
    service, submitter = build()
    screener(service, idempotency=KEY)
    with pytest.raises(IdempotencyConflictError) as caught:
        screener(service, idempotency=KEY, as_of_date=date(2024, 1, 2))
    assert caught.value.code == "IDEMPOTENCY_CONFLICT"
    assert len(submitter.submissions) == 1


def test_same_key_on_other_run_type_conflicts_not_replays():
    service, submitter = build()
    screener(service, idempotency=KEY)
    with pytest.raises(IdempotencyConflictError):
        backtest(service, idempotency=KEY)
    assert len(submitter.submissions) == 1


def test_other_key_or_no_key_creates_new_runs():
    service, submitter = build()
    ids = {
        screener(service, idempotency=KEY).run_id,
        screener(service, idempotency=IdempotencyKey("local", "k2")).run_id,
        screener(service).run_id,
        screener(service).run_id,
    }
    assert len(ids) == 4


def test_same_key_of_another_owner_is_a_different_record():
    service, submitter = build()
    screener(service, idempotency=KEY)
    screener(service, idempotency=IdempotencyKey("other", "k1"), as_of_date=date(2024, 1, 2))
    assert len(submitter.submissions) == 2


def test_request_hash_equal_for_equal_requests_differs_otherwise():
    service, submitter = build()
    screener(service)
    screener(service)
    screener(service, as_of_date=date(2024, 1, 2))
    hashes = [s.request_hash for s in submitter.submissions]
    assert hashes[0] == hashes[1] != hashes[2]

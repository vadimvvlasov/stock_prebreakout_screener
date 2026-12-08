"""Run lookup and run creation services."""

from datetime import date

from screener.services.errors import (
    InvalidRunParamsError,
    RunNotFoundError,
    SnapshotInvalidError,
    SnapshotNotFoundError,
)
from screener.services.handlers import HandlerRegistry
from screener.services.models import (
    BacktestResult,
    BacktestRunRequest,
    RunReceipt,
    RunType,
    ScreenerRunRequest,
    ScreenerRunResult,
    SnapshotStatus,
)
from screener.services.ports import RunStore, RunSubmitter, SnapshotCatalog
from screener.services.registries import ExecutionModelRegistry, RuleSetRegistry


class RunQueryService:
    def __init__(self, store: RunStore) -> None:
        self._store = store

    def get_screener_run(self, run_id: str) -> ScreenerRunResult:
        result = self._store.get_screener_run(run_id)
        if result is None:
            raise RunNotFoundError
        return result

    def get_backtest(self, run_id: str) -> BacktestResult:
        result = self._store.get_backtest(run_id)
        if result is None:
            raise RunNotFoundError
        return result


def _require_id(value: object) -> None:
    if not isinstance(value, str) or not value.strip():
        raise InvalidRunParamsError


def _require_date(value: object) -> None:
    if not isinstance(value, date):
        raise InvalidRunParamsError


class RunCreationService:
    """Validates, then hands an immutable request to the submitter."""

    def __init__(
        self,
        catalog: SnapshotCatalog,
        rule_sets: RuleSetRegistry,
        execution_models: ExecutionModelRegistry,
        handlers: HandlerRegistry,
        submitter: RunSubmitter,
    ) -> None:
        self._catalog = catalog
        self._rule_sets = rule_sets
        self._execution_models = execution_models
        self._handlers = handlers
        self._submitter = submitter

    def create_screener_run(
        self, *, snapshot_id: str, rule_set_version_id: str, as_of_date: date
    ) -> RunReceipt:
        for value in (snapshot_id, rule_set_version_id):
            _require_id(value)
        _require_date(as_of_date)
        self._check_common(RunType.SCREENER, snapshot_id, rule_set_version_id)
        return self._submitter.submit(
            ScreenerRunRequest(snapshot_id, rule_set_version_id, as_of_date)
        )

    def create_backtest_run(
        self,
        *,
        snapshot_id: str,
        rule_set_version_id: str,
        execution_model_version_id: str,
        start_date: date,
        end_date: date,
    ) -> RunReceipt:
        for value in (snapshot_id, rule_set_version_id, execution_model_version_id):
            _require_id(value)
        _require_date(start_date)
        _require_date(end_date)
        if start_date > end_date:
            raise InvalidRunParamsError
        self._check_common(RunType.BACKTEST, snapshot_id, rule_set_version_id)
        self._execution_models.get(execution_model_version_id)
        return self._submitter.submit(
            BacktestRunRequest(
                snapshot_id,
                rule_set_version_id,
                execution_model_version_id,
                start_date,
                end_date,
            )
        )

    def _check_common(
        self, run_type: RunType, snapshot_id: str, rule_set_version_id: str
    ) -> None:
        self._handlers.get(run_type)
        snapshot = self._catalog.get(snapshot_id)
        if snapshot is None:
            raise SnapshotNotFoundError
        if snapshot.status is not SnapshotStatus.OK:
            raise SnapshotInvalidError
        self._rule_sets.get(rule_set_version_id)

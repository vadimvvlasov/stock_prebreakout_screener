"""Service errors: one base class, a stable string ``code``, a safe message.

Messages never carry paths or request params. Mapping codes to HTTP statuses is
the job of ``screener.api.errors``, not of this package.
"""


class ServiceError(Exception):
    code = "SERVICE_ERROR"
    message = "The request could not be processed."

    def __init__(self) -> None:
        super().__init__(self.message)


class RunNotFoundError(ServiceError):
    code = "RUN_NOT_FOUND"
    message = "Run not found."


class SnapshotNotFoundError(ServiceError):
    code = "SNAPSHOT_NOT_FOUND"
    message = "Snapshot not found."


class SnapshotInvalidError(ServiceError):
    code = "SNAPSHOT_INVALID"
    message = "Snapshot is invalid or failed verification."


class RuleVersionNotFoundError(ServiceError):
    code = "RULE_VERSION_NOT_FOUND"
    message = "Rule set version not found."


class ExecutionModelNotFoundError(ServiceError):
    code = "EXECUTION_MODEL_NOT_FOUND"
    message = "Execution model version not found."


class InvalidRunParamsError(ServiceError):
    code = "VALIDATION_ERROR"
    message = "Run parameters are invalid."


class RunHandlerNotAvailableError(ServiceError):
    code = "RUN_HANDLER_NOT_AVAILABLE"
    message = "No handler is registered for this run type."


class DuplicateRegistrationError(ServiceError):
    code = "DUPLICATE_REGISTRATION"
    message = "An entry with this id is already registered."


class SyntheticHandlerError(ServiceError):
    code = "SYNTHETIC_HANDLER_REFUSED"
    message = "Synthetic handlers cannot be registered in production."


class SyntheticEntryError(ServiceError):
    code = "SYNTHETIC_ENTRY_REFUSED"
    message = "Synthetic rule sets and execution models cannot be registered in production."


class InvalidProgressError(ServiceError):
    code = "INVALID_PROGRESS"
    message = "Progress values are invalid."


class DateAfterDataThroughError(InvalidRunParamsError):
    message = "The requested date is after the snapshot's data-through date."


class DateRangeError(InvalidRunParamsError):
    message = "start_date must not be after end_date."


class InvalidQueryError(ServiceError):
    """A query value that is well-formed but not valid for this run."""

    code = "VALIDATION_ERROR"
    message = "A query parameter is not valid for this resource."


class JobNotFoundError(ServiceError):
    code = "JOB_NOT_FOUND"
    message = "Job not found."


class CandidateNotFoundError(ServiceError):
    code = "CANDIDATE_NOT_FOUND"
    message = "Candidate not found."


class TradeNotFoundError(ServiceError):
    code = "TRADE_NOT_FOUND"
    message = "Trade not found."


class JobNotCancellableError(ServiceError):
    code = "JOB_NOT_CANCELLABLE"
    message = "The job has already finished and cannot be cancelled."


class RunNotCompletedError(ServiceError):
    code = "RUN_NOT_COMPLETED"
    message = "The run has not succeeded; its results are not available."


class InvalidCursorError(ServiceError):
    code = "INVALID_CURSOR"
    message = "The cursor is not valid for this query."


class IdempotencyConflictError(ServiceError):
    code = "IDEMPOTENCY_CONFLICT"
    message = "The Idempotency-Key was already used with a different request."


class JobQueueUnavailableError(ServiceError):
    code = "JOB_QUEUE_UNAVAILABLE"
    message = "The job store is temporarily unavailable."


class InvalidResultError(ServiceError):
    """A handler tried to publish a result that breaks the ADR-016 shape."""

    code = "INVALID_RESULT"
    message = "The run result does not match the result schema."


class TransientJobError(ServiceError):
    """A failure worth retrying (for example a provider outage)."""

    code = "TRANSIENT_ERROR"
    message = "A temporary error occurred; the job may be retried."

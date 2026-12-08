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


class InvalidProgressError(ServiceError):
    code = "INVALID_PROGRESS"
    message = "Progress values are invalid."


class TransientJobError(ServiceError):
    """A failure worth retrying (for example a provider outage)."""

    code = "TRANSIENT_ERROR"
    message = "A temporary error occurred; the job may be retried."

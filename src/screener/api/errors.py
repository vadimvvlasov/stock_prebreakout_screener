"""RFC 9457 problem details: code table, schema, response builders, handlers."""

from enum import StrEnum

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from starlette.exceptions import HTTPException as StarletteHTTPException

from screener.services.errors import ServiceError

PROBLEM_MEDIA_TYPE = "application/problem+json"


class ErrorCode(StrEnum):
    BAD_REQUEST = "BAD_REQUEST"
    NOT_FOUND = "NOT_FOUND"
    METHOD_NOT_ALLOWED = "METHOD_NOT_ALLOWED"
    VALIDATION_ERROR = "VALIDATION_ERROR"
    INTERNAL_ERROR = "INTERNAL_ERROR"
    RESOURCE_NOT_FOUND = "RESOURCE_NOT_FOUND"
    SNAPSHOT_NOT_FOUND = "SNAPSHOT_NOT_FOUND"
    SNAPSHOT_INVALID = "SNAPSHOT_INVALID"
    RULE_VERSION_NOT_FOUND = "RULE_VERSION_NOT_FOUND"
    EXECUTION_MODEL_NOT_FOUND = "EXECUTION_MODEL_NOT_FOUND"
    RUN_HANDLER_NOT_AVAILABLE = "RUN_HANDLER_NOT_AVAILABLE"
    IDEMPOTENCY_CONFLICT = "IDEMPOTENCY_CONFLICT"
    JOB_NOT_CANCELLABLE = "JOB_NOT_CANCELLABLE"
    RUN_NOT_COMPLETED = "RUN_NOT_COMPLETED"
    INVALID_CURSOR = "INVALID_CURSOR"
    JOB_QUEUE_UNAVAILABLE = "JOB_QUEUE_UNAVAILABLE"


# The single place where error codes meet HTTP statuses: code -> (status, title).
ERROR_TABLE: dict[ErrorCode, tuple[int, str]] = {
    ErrorCode.BAD_REQUEST: (400, "Bad request"),
    ErrorCode.NOT_FOUND: (404, "Not found"),
    ErrorCode.METHOD_NOT_ALLOWED: (405, "Method not allowed"),
    ErrorCode.VALIDATION_ERROR: (422, "Request validation failed"),
    ErrorCode.INTERNAL_ERROR: (500, "Internal server error"),
    ErrorCode.RESOURCE_NOT_FOUND: (404, "Resource not found"),
    ErrorCode.SNAPSHOT_NOT_FOUND: (422, "Snapshot not found"),
    ErrorCode.SNAPSHOT_INVALID: (422, "Snapshot invalid"),
    ErrorCode.RULE_VERSION_NOT_FOUND: (422, "Rule set version not found"),
    ErrorCode.EXECUTION_MODEL_NOT_FOUND: (422, "Execution model not found"),
    ErrorCode.RUN_HANDLER_NOT_AVAILABLE: (503, "Run handler not available"),
    ErrorCode.IDEMPOTENCY_CONFLICT: (409, "Idempotency key conflict"),
    ErrorCode.JOB_NOT_CANCELLABLE: (409, "Job not cancellable"),
    ErrorCode.RUN_NOT_COMPLETED: (409, "Run not completed"),
    ErrorCode.INVALID_CURSOR: (400, "Invalid cursor"),
    ErrorCode.JOB_QUEUE_UNAVAILABLE: (503, "Job queue unavailable"),
}

# Framework errors (unknown route, wrong method, ...) carry only a status.
_CODE_BY_STATUS = {
    400: ErrorCode.BAD_REQUEST,
    404: ErrorCode.NOT_FOUND,
    405: ErrorCode.METHOD_NOT_ALLOWED,
    422: ErrorCode.VALIDATION_ERROR,
    500: ErrorCode.INTERNAL_ERROR,
}

# Service error code -> API error code. A code missing here is a 500.
SERVICE_ERROR_CODES: dict[str, ErrorCode] = {
    "VALIDATION_ERROR": ErrorCode.VALIDATION_ERROR,
    "RUN_NOT_FOUND": ErrorCode.RESOURCE_NOT_FOUND,
    "JOB_NOT_FOUND": ErrorCode.RESOURCE_NOT_FOUND,
    "CANDIDATE_NOT_FOUND": ErrorCode.RESOURCE_NOT_FOUND,
    "TRADE_NOT_FOUND": ErrorCode.RESOURCE_NOT_FOUND,
    "SNAPSHOT_NOT_FOUND": ErrorCode.SNAPSHOT_NOT_FOUND,
    "SNAPSHOT_INVALID": ErrorCode.SNAPSHOT_INVALID,
    "RULE_VERSION_NOT_FOUND": ErrorCode.RULE_VERSION_NOT_FOUND,
    "EXECUTION_MODEL_NOT_FOUND": ErrorCode.EXECUTION_MODEL_NOT_FOUND,
    "RUN_HANDLER_NOT_AVAILABLE": ErrorCode.RUN_HANDLER_NOT_AVAILABLE,
    "IDEMPOTENCY_CONFLICT": ErrorCode.IDEMPOTENCY_CONFLICT,
    "JOB_NOT_CANCELLABLE": ErrorCode.JOB_NOT_CANCELLABLE,
    "RUN_NOT_COMPLETED": ErrorCode.RUN_NOT_COMPLETED,
    "INVALID_CURSOR": ErrorCode.INVALID_CURSOR,
    "JOB_QUEUE_UNAVAILABLE": ErrorCode.JOB_QUEUE_UNAVAILABLE,
}
_MALFORMED_JSON = "json_invalid"
_INTERNAL_DETAIL = "An internal error occurred."


class FieldError(BaseModel):
    location: str
    message: str
    code: str


class ProblemDetail(BaseModel):
    type: str
    title: str
    status: int
    code: ErrorCode
    request_id: str
    detail: str | None = None
    errors: list[FieldError] | None = None


def problem_response(
    code: ErrorCode,
    request_id: str,
    *,
    status: int | None = None,
    detail: str | None = None,
    errors: list[FieldError] | None = None,
) -> JSONResponse:
    table_status, title = ERROR_TABLE[code]
    problem = ProblemDetail(
        type=f"urn:screener:problem:{code.value.lower().replace('_', '-')}",
        title=title,
        status=status or table_status,
        code=code,
        request_id=request_id,
        detail=detail,
        errors=errors,
    )
    return JSONResponse(
        problem.model_dump(mode="json", exclude_none=True),
        status_code=problem.status,
        media_type=PROBLEM_MEDIA_TYPE,
    )


def internal_error_response(request_id: str) -> JSONResponse:
    return problem_response(ErrorCode.INTERNAL_ERROR, request_id, detail=_INTERNAL_DETAIL)


def _request_id(request: Request) -> str:
    return request.state.request_id


async def _http_exception(request: Request, exc: StarletteHTTPException) -> JSONResponse:
    code = _CODE_BY_STATUS.get(
        exc.status_code,
        ErrorCode.INTERNAL_ERROR if exc.status_code >= 500 else ErrorCode.BAD_REQUEST,
    )
    return problem_response(code, _request_id(request), status=exc.status_code)


def service_error_response(error: ServiceError, request_id: str) -> JSONResponse:
    code = SERVICE_ERROR_CODES.get(error.code)
    if code is None:
        return internal_error_response(request_id)
    return problem_response(code, request_id, detail=error.message)


async def _service_error(request: Request, exc: ServiceError) -> JSONResponse:
    return service_error_response(exc, _request_id(request))


async def _validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
    if any(err["type"] == _MALFORMED_JSON for err in exc.errors()):
        return problem_response(
            ErrorCode.BAD_REQUEST, _request_id(request), detail="The body is not valid JSON."
        )
    # Only location, message and error type: never the submitted input.
    errors = [
        FieldError(
            location=".".join(str(part) for part in err["loc"]),
            message=err["msg"],
            code=err["type"],
        )
        for err in exc.errors()
    ]
    return problem_response(ErrorCode.VALIDATION_ERROR, _request_id(request), errors=errors)


def install_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(StarletteHTTPException, _http_exception)
    app.add_exception_handler(RequestValidationError, _validation_error)
    app.add_exception_handler(ServiceError, _service_error)

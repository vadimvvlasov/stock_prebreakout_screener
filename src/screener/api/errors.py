"""RFC 9457 problem details: code table, schema, response builders, handlers."""

from enum import StrEnum

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from starlette.exceptions import HTTPException as StarletteHTTPException

PROBLEM_MEDIA_TYPE = "application/problem+json"


class ErrorCode(StrEnum):
    BAD_REQUEST = "BAD_REQUEST"
    NOT_FOUND = "NOT_FOUND"
    METHOD_NOT_ALLOWED = "METHOD_NOT_ALLOWED"
    VALIDATION_ERROR = "VALIDATION_ERROR"
    INTERNAL_ERROR = "INTERNAL_ERROR"


# The single place where error codes meet HTTP statuses: code -> (status, title).
ERROR_TABLE: dict[ErrorCode, tuple[int, str]] = {
    ErrorCode.BAD_REQUEST: (400, "Bad request"),
    ErrorCode.NOT_FOUND: (404, "Not found"),
    ErrorCode.METHOD_NOT_ALLOWED: (405, "Method not allowed"),
    ErrorCode.VALIDATION_ERROR: (422, "Request validation failed"),
    ErrorCode.INTERNAL_ERROR: (500, "Internal server error"),
}
_CODE_BY_STATUS = {status: code for code, (status, _) in ERROR_TABLE.items()}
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


async def _validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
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

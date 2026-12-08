import pytest

from screener.api.errors import (
    ERROR_TABLE,
    SERVICE_ERROR_CODES,
    ErrorCode,
    service_error_response,
)

PROBLEM = "application/problem+json"


def _assert_problem(response, status, code):
    assert response.headers["content-type"] == PROBLEM
    body = response.json()
    assert body["status"] == status
    assert body["code"] == code
    assert body["title"]
    assert body["type"]
    assert body["request_id"] == response.headers["X-Request-ID"]
    return body


def test_unknown_path_returns_404_problem(client):
    _assert_problem(client.get("/api/v1/nope"), 404, "NOT_FOUND")


def test_wrong_method_returns_405_problem(client):
    _assert_problem(client.post("/api/v1/health/live"), 405, "METHOD_NOT_ALLOWED")


def test_unhandled_exception_returns_generic_500_problem(client):
    response = client.get("/test/boom")
    body = _assert_problem(response, 500, "INTERNAL_ERROR")
    for leaked in ("secret-host", "passwd", "postgres", "RuntimeError", "Traceback"):
        assert leaked not in response.text
    assert body["detail"] == "An internal error occurred."


def test_unhandled_exception_detail_is_logged_with_request_id(client, caplog):
    with caplog.at_level("ERROR", logger="screener.api.error"):
        response = client.get("/test/boom", headers={"X-Request-ID": "rid-7"})
    record = caplog.records[0]
    assert "rid-7" in record.getMessage()
    assert "secret-host.internal" in str(record.exc_info[1])
    assert response.headers["X-Request-ID"] == "rid-7"


def test_validation_failure_returns_422_without_input_values(client):
    response = client.post("/test/items", json={"quantity": "SUBMITTED-SECRET"})
    body = _assert_problem(response, 422, "VALIDATION_ERROR")
    assert body["errors"] == [
        {
            "location": "body.quantity",
            "message": "Input should be a valid integer, unable to parse string as an integer",
            "code": "int_parsing",
        }
    ]
    assert "SUBMITTED-SECRET" not in response.text
    assert "Traceback" not in response.text


def test_error_table_covers_every_code_once():
    assert set(ERROR_TABLE) == set(ErrorCode)
    assert ERROR_TABLE[ErrorCode.NOT_FOUND][0] == 404
    assert ERROR_TABLE[ErrorCode.VALIDATION_ERROR][0] == 422
    assert ERROR_TABLE[ErrorCode.INTERNAL_ERROR][0] == 500


# The #68 mapping table: situation -> (status, code).
ISSUE_TABLE = {
    "VALIDATION_ERROR": (422, "VALIDATION_ERROR"),
    "RUN_NOT_FOUND": (404, "RESOURCE_NOT_FOUND"),
    "JOB_NOT_FOUND": (404, "RESOURCE_NOT_FOUND"),
    "CANDIDATE_NOT_FOUND": (404, "RESOURCE_NOT_FOUND"),
    "TRADE_NOT_FOUND": (404, "RESOURCE_NOT_FOUND"),
    "SNAPSHOT_NOT_FOUND": (422, "SNAPSHOT_NOT_FOUND"),
    "SNAPSHOT_INVALID": (422, "SNAPSHOT_INVALID"),
    "RULE_VERSION_NOT_FOUND": (422, "RULE_VERSION_NOT_FOUND"),
    "EXECUTION_MODEL_NOT_FOUND": (422, "EXECUTION_MODEL_NOT_FOUND"),
    "RUN_HANDLER_NOT_AVAILABLE": (503, "RUN_HANDLER_NOT_AVAILABLE"),
    "IDEMPOTENCY_CONFLICT": (409, "IDEMPOTENCY_CONFLICT"),
    "JOB_NOT_CANCELLABLE": (409, "JOB_NOT_CANCELLABLE"),
    "RUN_NOT_COMPLETED": (409, "RUN_NOT_COMPLETED"),
    "INVALID_CURSOR": (400, "INVALID_CURSOR"),
    "JOB_QUEUE_UNAVAILABLE": (503, "JOB_QUEUE_UNAVAILABLE"),
}


def test_service_error_mapping_matches_issue_table():
    mapped = {
        service: (ERROR_TABLE[code][0], code.value) for service, code in SERVICE_ERROR_CODES.items()
    }
    assert mapped == ISSUE_TABLE


def test_every_service_error_code_used_by_the_api_is_mapped():
    from screener.services import errors

    used = {
        cls.code
        for cls in vars(errors).values()
        if isinstance(cls, type) and issubclass(cls, errors.ServiceError)
    }
    internal = {
        "SERVICE_ERROR", "DUPLICATE_REGISTRATION", "SYNTHETIC_HANDLER_REFUSED",
        "SYNTHETIC_ENTRY_REFUSED", "INVALID_PROGRESS", "TRANSIENT_ERROR", "INVALID_RESULT",
    }
    assert used - internal == set(SERVICE_ERROR_CODES)


def test_unmapped_service_error_is_a_plain_500():
    from screener.services.errors import InvalidResultError

    response = service_error_response(InvalidResultError(), "rid")
    assert response.status_code == 500
    assert b"INTERNAL_ERROR" in response.body
    assert b"INVALID_RESULT" not in response.body


@pytest.mark.parametrize("code", list(ErrorCode))
def test_openapi_lists_every_error_code(client, code):
    schema = client.get("/api/v1/openapi.json").json()
    assert code.value in schema["components"]["schemas"]["ErrorCode"]["enum"]

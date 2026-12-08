import pytest

from screener.api.errors import ERROR_TABLE, ErrorCode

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
    assert len({status for status, _ in ERROR_TABLE.values()}) == len(ERROR_TABLE)


@pytest.mark.parametrize("code", list(ErrorCode))
def test_openapi_lists_every_error_code(client, code):
    schema = client.get("/api/v1/openapi.json").json()
    assert code.value in schema["components"]["schemas"]["ErrorCode"]["enum"]

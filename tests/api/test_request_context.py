import json
import re

import pytest

ACCESS = "screener.api.access"


def test_response_without_incoming_id_gets_generated_id(client):
    rid = client.get("/api/v1/health/live").headers["X-Request-ID"]
    assert re.fullmatch(r"[0-9a-f]{32}", rid)


@pytest.mark.parametrize("value", ["abc-123_X.y", "a", "x" * 64])
def test_valid_incoming_id_is_reused(client, value):
    response = client.get("/api/v1/health/live", headers={"X-Request-ID": value})
    assert response.headers["X-Request-ID"] == value


@pytest.mark.parametrize("value", ["x" * 65, "bad id", "a/b", "<script>", "a;b"])
def test_invalid_incoming_id_is_replaced_not_echoed(client, value):
    response = client.get("/api/v1/health/live", headers={"X-Request-ID": value})
    rid = response.headers["X-Request-ID"]
    assert rid != value
    assert re.fullmatch(r"[0-9a-f]{32}", rid)


def test_error_responses_carry_request_id(client):
    response = client.get("/api/v1/nope", headers={"X-Request-ID": "r1"})
    assert response.headers["X-Request-ID"] == "r1"
    assert response.json()["request_id"] == "r1"


def test_each_request_logs_one_json_line_with_fields(client, caplog):
    with caplog.at_level("INFO", logger=ACCESS):
        client.get("/api/v1/health/live", headers={"X-Request-ID": "log-1"})
    records = [r for r in caplog.records if r.name == ACCESS]
    assert len(records) == 1
    line = records[0].getMessage()
    assert "\n" not in line
    entry = json.loads(line)
    assert set(entry) == {"request_id", "method", "path", "status", "duration_ms"}
    assert entry["request_id"] == "log-1"
    assert entry["method"] == "GET"
    assert entry["path"] == "/api/v1/health/live"
    assert entry["status"] == 200
    assert entry["duration_ms"] >= 0


def test_log_omits_query_string_and_authorization(client, caplog):
    with caplog.at_level("INFO", logger=ACCESS):
        client.get(
            "/api/v1/health/live?token=QUERY-SECRET",
            headers={"Authorization": "Bearer HEADER-SECRET"},
        )
    text = " ".join(r.getMessage() for r in caplog.records)
    assert "QUERY-SECRET" not in text
    assert "HEADER-SECRET" not in text
    assert "Bearer" not in text


def test_log_records_500_status_for_unhandled_exception(client, caplog):
    with caplog.at_level("INFO", logger=ACCESS):
        client.get("/test/boom")
    entry = json.loads(next(r for r in caplog.records if r.name == ACCESS).getMessage())
    assert entry["status"] == 500


def test_non_ascii_incoming_id_is_replaced(client):
    response = client.get(
        "/api/v1/health/live", headers={"X-Request-ID": "é".encode("latin-1")}
    )
    assert re.fullmatch(r"[0-9a-f]{32}", response.headers["X-Request-ID"])

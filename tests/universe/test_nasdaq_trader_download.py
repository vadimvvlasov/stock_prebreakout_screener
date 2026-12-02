import hashlib
import json
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import pytest

from screener.universe import (
    EmptyBodyError,
    HttpResponse,
    SnapshotExistsError,
    UnexpectedStatusError,
    download_nasdaq_trader,
    parse_nasdaq_listed,
    parse_other_listed,
)

FIXTURES = Path(__file__).parent.parent / "fixtures" / "nasdaq_trader"
NASDAQ_URL = "https://www.nasdaqtrader.com/dynamic/symdir/nasdaqlisted.txt"
OTHER_URL = "https://www.nasdaqtrader.com/dynamic/symdir/otherlisted.txt"
MOMENT = datetime(2026, 12, 2, 14, 30, 5, tzinfo=UTC)
# BOM, CRLF and non-ASCII must survive untouched.
NASDAQ_BYTES = b"\xef\xbb\xbfSymbol|Name\r\nAAPL|Caf\xc3\xa9\r\n"
OTHER_BYTES = b"ACT Symbol|Name\r\nAA|Alpha\r\n"


class FakeClient:
    def __init__(self, responses: dict[str, HttpResponse]) -> None:
        self.responses = responses
        self.requested: list[str] = []

    def get(self, url: str) -> HttpResponse:
        self.requested.append(url)
        return self.responses[url]


def ok(body: bytes, headers: dict[str, str] | None = None) -> HttpResponse:
    return HttpResponse(200, headers or {"Content-Type": "text/plain"}, body)


def good_client() -> FakeClient:
    return FakeClient({NASDAQ_URL: ok(NASDAQ_BYTES), OTHER_URL: ok(OTHER_BYTES)})


def run(client: FakeClient, root: Path, moment: datetime = MOMENT) -> Path:
    return download_nasdaq_trader(client, lambda: moment, root)


def test_download_stores_bytes_unaltered(tmp_path: Path) -> None:
    out = run(good_client(), tmp_path)
    assert out == tmp_path / "20261202T143005Z"
    assert (out / "nasdaqlisted.txt").read_bytes() == NASDAQ_BYTES
    assert (out / "otherlisted.txt").read_bytes() == OTHER_BYTES


def test_download_requests_exact_urls(tmp_path: Path) -> None:
    client = good_client()
    run(client, tmp_path)
    assert client.requested == [NASDAQ_URL, OTHER_URL]


def test_sidecar_has_provenance_keys_and_values(tmp_path: Path) -> None:
    headers = {"Content-Type": "text/plain", "X-Test": "1"}
    client = FakeClient(
        {NASDAQ_URL: ok(NASDAQ_BYTES, headers), OTHER_URL: ok(OTHER_BYTES)}
    )
    out = run(client, tmp_path)
    sidecar = json.loads((out / "nasdaqlisted.txt.json").read_text(encoding="utf-8"))
    assert set(sidecar) == {"url", "downloaded_at", "http_status", "headers", "sha256"}
    assert sidecar["url"] == NASDAQ_URL
    assert sidecar["http_status"] == 200
    assert sidecar["headers"] == headers
    other = json.loads((out / "otherlisted.txt.json").read_text(encoding="utf-8"))
    assert other["url"] == OTHER_URL


def test_sha256_matches_hand_computed_digest(tmp_path: Path) -> None:
    # sha256(b"abc") is the well-known NIST test vector.
    client = FakeClient({NASDAQ_URL: ok(b"abc"), OTHER_URL: ok(OTHER_BYTES)})
    out = run(client, tmp_path)
    sidecar = json.loads((out / "nasdaqlisted.txt.json").read_text(encoding="utf-8"))
    assert (
        sidecar["sha256"]
        == "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
    )
    assert sidecar["sha256"] == hashlib.sha256(b"abc").hexdigest()


def test_downloaded_at_comes_from_clock_in_utc(tmp_path: Path) -> None:
    out = run(good_client(), tmp_path)
    sidecar = json.loads((out / "nasdaqlisted.txt.json").read_text(encoding="utf-8"))
    assert sidecar["downloaded_at"] == "2026-12-02T14:30:05+00:00"


def test_non_utc_clock_is_converted_to_utc(tmp_path: Path) -> None:
    moment = datetime(2026, 12, 2, 16, 30, 5, tzinfo=timezone(timedelta(hours=2)))
    out = run(good_client(), tmp_path, moment)
    sidecar = json.loads((out / "otherlisted.txt.json").read_text(encoding="utf-8"))
    assert out.name == "20261202T143005Z"
    assert sidecar["downloaded_at"] == "2026-12-02T14:30:05+00:00"


def test_directory_names_sort_chronologically(tmp_path: Path) -> None:
    early = run(good_client(), tmp_path, datetime(2026, 1, 9, 23, 59, 59, tzinfo=UTC))
    late = run(good_client(), tmp_path, datetime(2026, 12, 2, 0, 0, 0, tzinfo=UTC))
    assert early.name < late.name
    assert ":" not in early.name


@pytest.mark.parametrize("status", [301, 404, 503])
def test_non_200_raises_naming_url_and_status(tmp_path: Path, status: int) -> None:
    client = FakeClient(
        {NASDAQ_URL: HttpResponse(status, {}, b"x"), OTHER_URL: ok(OTHER_BYTES)}
    )
    with pytest.raises(UnexpectedStatusError) as info:
        run(client, tmp_path)
    assert NASDAQ_URL in str(info.value)
    assert str(status) in str(info.value)
    assert info.value.status == status


def test_empty_body_raises_naming_url(tmp_path: Path) -> None:
    client = FakeClient({NASDAQ_URL: ok(NASDAQ_BYTES), OTHER_URL: ok(b"")})
    with pytest.raises(EmptyBodyError) as info:
        run(client, tmp_path)
    assert OTHER_URL in str(info.value)


def test_second_file_failure_leaves_no_output(tmp_path: Path) -> None:
    client = FakeClient(
        {NASDAQ_URL: ok(NASDAQ_BYTES), OTHER_URL: HttpResponse(503, {}, b"down")}
    )
    with pytest.raises(UnexpectedStatusError):
        run(client, tmp_path)
    assert not (tmp_path / "20261202T143005Z").exists()
    assert list(tmp_path.iterdir()) == []


def test_write_failure_removes_partial_directory(tmp_path: Path) -> None:
    # Non-JSON-serialisable header value makes the sidecar write of file 2 fail.
    bad = HttpResponse(200, {"X": b"bytes"}, OTHER_BYTES)  # type: ignore[dict-item]
    client = FakeClient({NASDAQ_URL: ok(NASDAQ_BYTES), OTHER_URL: bad})
    with pytest.raises(TypeError):
        run(client, tmp_path)
    assert list(tmp_path.iterdir()) == []


def test_existing_directory_raises_and_is_not_overwritten(tmp_path: Path) -> None:
    existing = tmp_path / "20261202T143005Z"
    existing.mkdir()
    (existing / "keep.txt").write_bytes(b"keep")
    client = good_client()
    with pytest.raises(SnapshotExistsError):
        run(client, tmp_path)
    assert (existing / "keep.txt").read_bytes() == b"keep"
    assert sorted(p.name for p in existing.iterdir()) == ["keep.txt"]
    assert client.requested == []


def test_stored_fixture_bytes_round_trip_through_parsers(tmp_path: Path) -> None:
    nasdaq = (FIXTURES / "nasdaqlisted_valid.txt").read_bytes()
    other = (FIXTURES / "otherlisted_valid.txt").read_bytes()
    out = run(FakeClient({NASDAQ_URL: ok(nasdaq), OTHER_URL: ok(other)}), tmp_path)
    stored_nasdaq = (out / "nasdaqlisted.txt").read_bytes().decode("utf-8")
    stored_other = (out / "otherlisted.txt").read_bytes().decode("utf-8")
    assert parse_nasdaq_listed(stored_nasdaq) == parse_nasdaq_listed(
        nasdaq.decode("utf-8")
    )
    assert parse_other_listed(stored_other) == parse_other_listed(other.decode("utf-8"))
    assert len(parse_nasdaq_listed(stored_nasdaq).listings) > 0
    assert len(parse_other_listed(stored_other).listings) > 0

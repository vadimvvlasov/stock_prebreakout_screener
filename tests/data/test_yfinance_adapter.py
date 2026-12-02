import ast
import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from yfinance.exceptions import (
    YFPricesMissingError,
    YFRateLimitError,
    YFTickerMissingError,
    YFTzMissingError,
)

from screener.data import (
    EXPECTED_COLUMNS,
    EmptyResultError,
    FetchError,
    MalformedResultError,
    RateLimitError,
    SnapshotExistsError,
    YfinanceAdapterError,
    fetch_yfinance_history,
)
from screener.data.yfinance_adapter import InvalidSymbolError, yfinance_fetch

MOMENT = datetime(2026, 12, 2, 14, 30, 5, tzinfo=UTC)
SRC = Path(__file__).parent.parent.parent / "src" / "screener"


def synthetic_frame() -> pd.DataFrame:
    """Synthetic frame (synthetic=True): 3 bars, one NaN close and one zero-volume bar."""
    index = pd.DatetimeIndex(
        ["2024-01-02", "2024-01-03", "2024-01-04"], tz="America/New_York", name="Date"
    )
    return pd.DataFrame(
        {
            "Open": [10.0, 11.0, 12.0],
            "High": [11.0, 12.0, 13.0],
            "Low": [9.0, 10.0, 11.0],
            "Close": [10.5, np.nan, 12.5],
            "Adj Close": [10.5, 11.5, 12.5],
            "Volume": [100, 0, 300],
            "Dividends": [0.0, 0.0, 0.25],
            "Stock Splits": [0.0, 0.0, 0.0],
        },
        index=index,
    )


class FakeFetch:
    def __init__(self, result: pd.DataFrame | BaseException) -> None:
        self.result = result
        self.calls: list[tuple[str, dict[str, object]]] = []

    def __call__(self, symbol: str, **kwargs: object) -> pd.DataFrame:
        self.calls.append((symbol, kwargs))
        if isinstance(self.result, BaseException):
            raise self.result
        return self.result


def run(fetch: FakeFetch, root: Path, symbol: str = "AAPL") -> Path:
    return fetch_yfinance_history(symbol, lambda: MOMENT, root, fetch)


def test_fetch_passes_agreed_arguments(tmp_path: Path) -> None:
    fetch = FakeFetch(synthetic_frame())
    run(fetch, tmp_path)
    assert fetch.calls == [
        ("AAPL", {"start": "2000-01-01", "auto_adjust": False, "actions": True})
    ]


def test_default_fetch_wraps_ticker_history(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, object] = {}

    class FakeTicker:
        def __init__(self, symbol: str) -> None:
            seen["symbol"] = symbol

        def history(self, **kwargs: object) -> pd.DataFrame:
            seen["kwargs"] = kwargs
            return synthetic_frame()

    monkeypatch.setattr("yfinance.Ticker", FakeTicker)
    yfinance_fetch("MSFT", start="2000-01-01", auto_adjust=False, actions=True)
    assert seen == {
        "symbol": "MSFT",
        "kwargs": {"start": "2000-01-01", "auto_adjust": False, "actions": True},
    }


def test_parquet_round_trip_equals_frame(tmp_path: Path) -> None:
    frame = synthetic_frame()
    path = run(FakeFetch(frame), tmp_path)
    back = pd.read_parquet(path)
    pd.testing.assert_frame_equal(back, frame, check_freq=False)
    assert list(back.columns) == list(EXPECTED_COLUMNS)
    assert back.index.tz is not None and str(back.index.tz) == "America/New_York"
    assert np.isnan(back["Close"].iloc[1])
    assert back["Volume"].iloc[1] == 0


def test_output_path_layout(tmp_path: Path) -> None:
    path = run(FakeFetch(synthetic_frame()), tmp_path)
    assert path == tmp_path / "20261202T143005Z" / "AAPL.parquet"
    assert Path(f"{path}.json").is_file()


def test_sidecar_fields(tmp_path: Path) -> None:
    path = run(FakeFetch(synthetic_frame()), tmp_path)
    sidecar = json.loads(Path(f"{path}.json").read_text(encoding="utf-8"))
    import yfinance

    assert sidecar == {
        "provider": "yfinance",
        "provider_version": yfinance.__version__,
        "symbol": "AAPL",
        "fetched_at": "2026-12-02T14:30:05+00:00",
        "request": {"start": "2000-01-01", "auto_adjust": False, "actions": True},
        "row_count": 3,
        "first_date": "2024-01-02T00:00:00-05:00",
        "last_date": "2024-01-04T00:00:00-05:00",
        "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
    }


def test_sidecar_does_not_claim_adjustment(tmp_path: Path) -> None:
    path = run(FakeFetch(synthetic_frame()), tmp_path)
    text = Path(f"{path}.json").read_text(encoding="utf-8").lower()
    assert "adjusted" not in text


@pytest.mark.parametrize("symbol", ["", "   ", "A/B", "A\\B", "..", "a..b"])
def test_invalid_symbol_raises_before_fetch(tmp_path: Path, symbol: str) -> None:
    fetch = FakeFetch(synthetic_frame())
    with pytest.raises(InvalidSymbolError):
        run(fetch, tmp_path, symbol)
    assert fetch.calls == []
    assert not tmp_path.exists() or list(tmp_path.iterdir()) == []


def test_symbol_used_as_given(tmp_path: Path) -> None:
    path = run(FakeFetch(synthetic_frame()), tmp_path, "BRK-B")
    assert path.name == "BRK-B.parquet"


def test_empty_frame_raises_empty_result_and_writes_nothing(tmp_path: Path) -> None:
    empty = synthetic_frame().iloc[0:0]
    with pytest.raises(EmptyResultError, match="AAPL"):
        run(FakeFetch(empty), tmp_path)
    assert list(tmp_path.iterdir()) == []


def test_empty_frame_without_columns_is_empty_not_malformed(tmp_path: Path) -> None:
    with pytest.raises(EmptyResultError):
        run(FakeFetch(pd.DataFrame()), tmp_path)


def test_rate_limit_error_raises_rate_limit(tmp_path: Path) -> None:
    with pytest.raises(RateLimitError, match="AAPL") as info:
        run(FakeFetch(YFRateLimitError()), tmp_path)
    assert not isinstance(info.value, EmptyResultError)
    assert list(tmp_path.iterdir()) == []


def test_http_429_failure_raises_rate_limit(tmp_path: Path) -> None:
    with pytest.raises(RateLimitError):
        run(FakeFetch(RuntimeError("HTTP Error 429: Too Many Requests")), tmp_path)


@pytest.mark.parametrize(
    "error",
    [
        YFTzMissingError("AAPL"),
        YFPricesMissingError("AAPL", "1d"),
        YFTickerMissingError("AAPL", "delisted"),
    ],
)
def test_delisted_errors_raise_empty_result_keeping_message(
    tmp_path: Path, error: Exception
) -> None:
    with pytest.raises(EmptyResultError) as info:
        run(FakeFetch(error), tmp_path)
    assert str(error) in str(info.value)
    assert info.value.__cause__ is error
    assert list(tmp_path.iterdir()) == []


def test_other_exception_wrapped_in_fetch_error(tmp_path: Path) -> None:
    original = ValueError("boom")
    with pytest.raises(FetchError, match="AAPL") as info:
        run(FakeFetch(original), tmp_path)
    assert info.value.__cause__ is original


@pytest.mark.parametrize("column", EXPECTED_COLUMNS)
def test_missing_column_raises_malformed_and_writes_nothing(
    tmp_path: Path, column: str
) -> None:
    frame = synthetic_frame().drop(columns=[column])
    with pytest.raises(MalformedResultError, match="AAPL") as info:
        run(FakeFetch(frame), tmp_path)
    assert info.value.missing == [column]
    assert list(tmp_path.iterdir()) == []


def test_existing_snapshot_directory_raises_and_stays_untouched(
    tmp_path: Path,
) -> None:
    existing = tmp_path / "20261202T143005Z"
    existing.mkdir()
    (existing / "keep.txt").write_text("x")
    fetch = FakeFetch(synthetic_frame())
    with pytest.raises(SnapshotExistsError):
        run(fetch, tmp_path)
    assert [p.name for p in existing.iterdir()] == ["keep.txt"]
    assert (existing / "keep.txt").read_text() == "x"


def test_write_failure_leaves_no_partial_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(*args: object, **kwargs: object) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(pd.DataFrame, "to_parquet", broken)
    with pytest.raises(OSError):
        run(FakeFetch(synthetic_frame()), tmp_path)
    assert list(tmp_path.iterdir()) == []


def test_all_errors_share_base_class() -> None:
    for cls in (
        EmptyResultError,
        RateLimitError,
        FetchError,
        MalformedResultError,
        SnapshotExistsError,
        InvalidSymbolError,
    ):
        assert issubclass(cls, YfinanceAdapterError)


def test_only_adapter_imports_yfinance() -> None:
    importers = []
    for path in SRC.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            names = []
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom):
                names = [node.module or ""]
            if any(n == "yfinance" or n.startswith("yfinance.") for n in names):
                importers.append(path.name)
    assert set(importers) == {"yfinance_adapter.py"}

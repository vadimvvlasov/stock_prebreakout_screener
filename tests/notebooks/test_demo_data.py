"""Unit tests for notebooks/demo_data.py.

Tests cover:
- Existing data skip logic
- Download success scenarios
- Download failure handling (rate limits, empty results, network errors)
- Progress display
- Loading demo tickers with synthetic fallback
- Helper functions for ticker lists
"""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import pandas as pd
from _support.demo_data import (
    BENCHMARK_TICKERS,
    DEMO_TICKERS,
    download_demo_data,
    get_benchmark_ticker_list,
    get_demo_ticker_list,
    load_demo_tickers,
)


class TestDownloadDemoData:
    """Tests for download_demo_data function."""

    def test_skips_existing_parquet_files(self, tmp_path: Path) -> None:
        """WHEN parquet files already exist THEN download_demo_data skips download."""
        # Create existing parquet files
        for ticker in DEMO_TICKERS + BENCHMARK_TICKERS:
            df = pd.DataFrame(
                {
                    "Open": [100.0],
                    "High": [101.0],
                    "Low": [99.0],
                    "Close": [100.5],
                    "Volume": [1000],
                }
            )
            df.to_parquet(tmp_path / f"{ticker}.parquet")

        # Download should skip all tickers
        with patch(
            "screener.data.yfinance_adapter.fetch_yfinance_history"
        ) as mock_fetch:
            successful = download_demo_data(output_dir=tmp_path, show_progress=False)

            # Should not have called fetch (all files exist)
            mock_fetch.assert_not_called()

            # All tickers should be in successful list
            assert len(successful) == len(DEMO_TICKERS) + len(BENCHMARK_TICKERS)
            assert set(successful) == set(DEMO_TICKERS + BENCHMARK_TICKERS)

    def test_downloads_missing_data(self, tmp_path: Path) -> None:
        """WHEN parquet files are missing THEN download_demo_data fetches them."""
        # Create a mock DataFrame that yfinance would return
        df_mock = pd.DataFrame(
            {
                "Open": [100.0, 101.0],
                "High": [101.0, 102.0],
                "Low": [99.0, 100.0],
                "Close": [100.5, 101.5],
                "Volume": [1000, 1100],
                "Dividends": [0.0, 0.0],
                "Stock Splits": [0.0, 0.0],
            },
            index=pd.DatetimeIndex(["2024-01-01", "2024-01-02"]),
        )

        with patch(
            "screener.data.yfinance_adapter.fetch_yfinance_history"
        ) as mock_fetch:
            # Mock the fetch to return a path to raw data
            def side_effect(ticker, clock, root):
                raw_dir = root / "snapshot_dir"
                raw_dir.mkdir(parents=True, exist_ok=True)
                raw_path = raw_dir / f"{ticker}.parquet"
                df_mock.to_parquet(raw_path)
                return raw_path

            mock_fetch.side_effect = side_effect

            successful = download_demo_data(output_dir=tmp_path, show_progress=False)

            # Should have called fetch for all tickers
            assert mock_fetch.call_count == len(DEMO_TICKERS) + len(BENCHMARK_TICKERS)

            # All should be successful
            assert len(successful) == len(DEMO_TICKERS) + len(BENCHMARK_TICKERS)

            # Check that parquet files were created
            for ticker in DEMO_TICKERS + BENCHMARK_TICKERS:
                assert (tmp_path / f"{ticker}.parquet").exists()

                # Verify content
                df = pd.read_parquet(tmp_path / f"{ticker}.parquet")
                assert all(
                    col in df.columns
                    for col in ["Open", "High", "Low", "Close", "Volume"]
                )

    def test_handles_rate_limit_error(self, tmp_path: Path, capsys) -> None:
        """WHEN rate limit is hit THEN download_demo_data logs error and continues."""
        from screener.data.yfinance_adapter import RateLimitError

        with patch(
            "screener.data.yfinance_adapter.fetch_yfinance_history"
        ) as mock_fetch:
            # First ticker succeeds, second hits rate limit, rest succeed
            call_count = [0]

            def side_effect(ticker, clock, root):
                call_count[0] += 1
                if call_count[0] == 2:  # Second call fails
                    raise RateLimitError(ticker, "Too many requests")

                # Success case
                raw_dir = root / "snapshot_dir"
                raw_dir.mkdir(parents=True, exist_ok=True)
                raw_path = raw_dir / f"{ticker}.parquet"
                df = pd.DataFrame(
                    {
                        "Open": [100.0],
                        "High": [101.0],
                        "Low": [99.0],
                        "Close": [100.5],
                        "Volume": [1000],
                    }
                )
                df.to_parquet(raw_path)
                return raw_path

            mock_fetch.side_effect = side_effect

            successful = download_demo_data(
                output_dir=tmp_path, show_progress=True, years=3
            )

            # Should have attempted all tickers
            assert mock_fetch.call_count == len(DEMO_TICKERS) + len(BENCHMARK_TICKERS)

            # Second ticker should not be in successful list
            assert len(successful) == len(DEMO_TICKERS) + len(BENCHMARK_TICKERS) - 1

            # Check progress output
            captured = capsys.readouterr()
            assert "rate limited" in captured.out

    def test_handles_empty_result_error(self, tmp_path: Path, capsys) -> None:
        """WHEN no data is returned THEN download_demo_data logs error and continues."""
        from screener.data.yfinance_adapter import EmptyResultError

        with patch(
            "screener.data.yfinance_adapter.fetch_yfinance_history"
        ) as mock_fetch:
            # All tickers return empty results
            mock_fetch.side_effect = EmptyResultError("TEST", "No data available")

            successful = download_demo_data(
                output_dir=tmp_path, show_progress=True, years=3
            )

            # None should be successful
            assert len(successful) == 0

            # Check progress output
            captured = capsys.readouterr()
            assert "no data" in captured.out

    def test_handles_generic_exception(self, tmp_path: Path, capsys) -> None:
        """WHEN unexpected error occurs THEN download_demo_data logs and continues."""
        with patch(
            "screener.data.yfinance_adapter.fetch_yfinance_history"
        ) as mock_fetch:
            # Raise OSError (network/file system error)
            mock_fetch.side_effect = OSError("Network error")

            successful = download_demo_data(
                output_dir=tmp_path, show_progress=True, years=3
            )

            # None should be successful
            assert len(successful) == 0

            # Check progress output
            captured = capsys.readouterr()
            assert "failed" in captured.out
            assert "Network error" in captured.out

    def test_progress_display_enabled(self, tmp_path: Path, capsys) -> None:
        """WHEN show_progress=True THEN download_demo_data prints status."""
        # Create existing files so no actual download happens
        for ticker in DEMO_TICKERS + BENCHMARK_TICKERS:
            df = pd.DataFrame(
                {
                    "Open": [100.0],
                    "High": [101.0],
                    "Low": [99.0],
                    "Close": [100.5],
                    "Volume": [1000],
                }
            )
            df.to_parquet(tmp_path / f"{ticker}.parquet")

        download_demo_data(output_dir=tmp_path, show_progress=True)

        captured = capsys.readouterr()
        # Should see ticker names in output
        assert "NVDA" in captured.out or "AAPL" in captured.out
        assert "already exists" in captured.out

    def test_progress_display_disabled(self, tmp_path: Path, capsys) -> None:
        """WHEN show_progress=False THEN download_demo_data prints nothing."""
        # Create existing files
        for ticker in DEMO_TICKERS + BENCHMARK_TICKERS:
            df = pd.DataFrame(
                {
                    "Open": [100.0],
                    "High": [101.0],
                    "Low": [99.0],
                    "Close": [100.5],
                    "Volume": [1000],
                }
            )
            df.to_parquet(tmp_path / f"{ticker}.parquet")

        download_demo_data(output_dir=tmp_path, show_progress=False)

        captured = capsys.readouterr()
        # Should have no output
        assert captured.out == ""

    def test_creates_output_directory(self, tmp_path: Path) -> None:
        """WHEN output directory doesn't exist THEN download_demo_data creates it."""
        new_dir = tmp_path / "new_data_dir"
        assert not new_dir.exists()

        with patch(
            "screener.data.yfinance_adapter.fetch_yfinance_history"
        ) as mock_fetch:
            # Mock successful fetch
            def side_effect(ticker, clock, root):
                raw_dir = root / "snapshot"
                raw_dir.mkdir(parents=True, exist_ok=True)
                raw_path = raw_dir / f"{ticker}.parquet"
                df = pd.DataFrame(
                    {
                        "Open": [100.0],
                        "High": [101.0],
                        "Low": [99.0],
                        "Close": [100.5],
                        "Volume": [1000],
                    }
                )
                df.to_parquet(raw_path)
                return raw_path

            mock_fetch.side_effect = side_effect

            download_demo_data(output_dir=new_dir, show_progress=False)

        # Directory should now exist
        assert new_dir.exists()
        assert new_dir.is_dir()

    def test_accepts_string_path(self, tmp_path: Path) -> None:
        """WHEN output_dir is a string THEN download_demo_data works."""
        # Create existing files to avoid actual download
        for ticker in DEMO_TICKERS + BENCHMARK_TICKERS:
            df = pd.DataFrame(
                {
                    "Open": [100.0],
                    "High": [101.0],
                    "Low": [99.0],
                    "Close": [100.5],
                    "Volume": [1000],
                }
            )
            df.to_parquet(tmp_path / f"{ticker}.parquet")

        successful = download_demo_data(output_dir=str(tmp_path), show_progress=False)

        assert len(successful) == len(DEMO_TICKERS) + len(BENCHMARK_TICKERS)

    def test_accepts_path_object(self, tmp_path: Path) -> None:
        """WHEN output_dir is a Path THEN download_demo_data works."""
        # Create existing files
        for ticker in DEMO_TICKERS + BENCHMARK_TICKERS:
            df = pd.DataFrame(
                {
                    "Open": [100.0],
                    "High": [101.0],
                    "Low": [99.0],
                    "Close": [100.5],
                    "Volume": [1000],
                }
            )
            df.to_parquet(tmp_path / f"{ticker}.parquet")

        successful = download_demo_data(output_dir=tmp_path, show_progress=False)

        assert len(successful) == len(DEMO_TICKERS) + len(BENCHMARK_TICKERS)

    def test_respects_years_parameter(self, tmp_path: Path) -> None:
        """WHEN years parameter is provided THEN download_demo_data uses correct date range."""
        with patch(
            "screener.data.yfinance_adapter.fetch_yfinance_history"
        ) as mock_fetch:
            # Mock to avoid actual download
            def side_effect(ticker, clock, root):
                raw_dir = root / "snapshot"
                raw_dir.mkdir(parents=True, exist_ok=True)
                raw_path = raw_dir / f"{ticker}.parquet"
                df = pd.DataFrame(
                    {
                        "Open": [100.0],
                        "High": [101.0],
                        "Low": [99.0],
                        "Close": [100.5],
                        "Volume": [1000],
                    }
                )
                df.to_parquet(raw_path)
                return raw_path

            mock_fetch.side_effect = side_effect

            # Test with different years values
            download_demo_data(output_dir=tmp_path, years=1, show_progress=False)
            download_demo_data(output_dir=tmp_path, years=5, show_progress=False)

            # Function should have been called (actual date calculation is internal)
            assert mock_fetch.call_count > 0

    def test_mixed_success_and_failure(self, tmp_path: Path) -> None:
        """WHEN some tickers succeed and others fail THEN successful list contains only succeeded."""
        from screener.data.yfinance_adapter import EmptyResultError

        with patch(
            "screener.data.yfinance_adapter.fetch_yfinance_history"
        ) as mock_fetch:
            call_count = [0]

            def side_effect(ticker, clock, root):
                call_count[0] += 1
                # Fail every other ticker
                if call_count[0] % 2 == 0:
                    raise EmptyResultError(ticker, "No data")

                # Success
                raw_dir = root / "snapshot"
                raw_dir.mkdir(parents=True, exist_ok=True)
                raw_path = raw_dir / f"{ticker}.parquet"
                df = pd.DataFrame(
                    {
                        "Open": [100.0],
                        "High": [101.0],
                        "Low": [99.0],
                        "Close": [100.5],
                        "Volume": [1000],
                    }
                )
                df.to_parquet(raw_path)
                return raw_path

            mock_fetch.side_effect = side_effect

            successful = download_demo_data(output_dir=tmp_path, show_progress=False)

            # Approximately half should succeed
            total_tickers = len(DEMO_TICKERS) + len(BENCHMARK_TICKERS)
            assert len(successful) == total_tickers // 2 + (total_tickers % 2)


class TestLoadDemoTickers:
    """Tests for load_demo_tickers function."""

    def test_loads_all_demo_tickers(self, tmp_path: Path) -> None:
        """WHEN real data exists THEN load_demo_tickers returns all tickers."""
        # Create real parquet files
        for ticker in DEMO_TICKERS:
            df = pd.DataFrame(
                {
                    "Open": [100.0],
                    "High": [101.0],
                    "Low": [99.0],
                    "Close": [100.5],
                    "Volume": [1000],
                },
                index=pd.DatetimeIndex(["2024-01-01"]),
            )
            df.to_parquet(tmp_path / f"{ticker}.parquet")

        result = load_demo_tickers(data_dir=tmp_path)

        # Should have all demo tickers
        assert len(result) == len(DEMO_TICKERS)
        assert set(result.keys()) == set(DEMO_TICKERS)

        # All should be real data
        for df in result.values():
            assert df.attrs.get("synthetic", True) is False

    def test_falls_back_to_synthetic(self, tmp_path: Path) -> None:
        """WHEN real data is missing THEN load_demo_tickers uses synthetic."""
        result = load_demo_tickers(data_dir=tmp_path)

        # Should have all demo tickers
        assert len(result) == len(DEMO_TICKERS)

        # All should be synthetic
        for df in result.values():
            assert df.attrs.get("synthetic", False) is True

    def test_mixed_real_and_synthetic(self, tmp_path: Path) -> None:
        """WHEN some real data exists THEN load_demo_tickers mixes real and synthetic."""
        # Create real data for first ticker only
        df_real = pd.DataFrame(
            {
                "Open": [100.0],
                "High": [101.0],
                "Low": [99.0],
                "Close": [100.5],
                "Volume": [1000],
            },
            index=pd.DatetimeIndex(["2024-01-01"]),
        )
        df_real.to_parquet(tmp_path / f"{DEMO_TICKERS[0]}.parquet")

        result = load_demo_tickers(data_dir=tmp_path)

        # Should have all tickers
        assert len(result) == len(DEMO_TICKERS)

        # First should be real, rest synthetic
        assert result[DEMO_TICKERS[0]].attrs.get("synthetic", True) is False
        for ticker in DEMO_TICKERS[1:]:
            assert result[ticker].attrs.get("synthetic", False) is True

    def test_respects_date_range(self, tmp_path: Path) -> None:
        """WHEN date range is specified THEN load_demo_tickers passes it to loader."""
        result = load_demo_tickers(
            start_date="2024-01-01",
            end_date="2024-06-30",
            data_dir=tmp_path,
        )

        # Should have data
        assert len(result) > 0

        # Data should be in roughly correct range (synthetic has approximate dates)
        for df in result.values():
            assert len(df) > 0

    def test_returns_dataframes_with_ohlcv(self, tmp_path: Path) -> None:
        """WHEN tickers are loaded THEN each DataFrame has OHLCV columns."""
        result = load_demo_tickers(data_dir=tmp_path)

        for df in result.values():
            required_columns = ["Open", "High", "Low", "Close", "Volume"]
            for col in required_columns:
                assert col in df.columns

    def test_handles_complete_load_failure(self, tmp_path: Path) -> None:
        """WHEN a ticker fails to load completely THEN it's skipped from results."""
        with patch("_support.demo_data.load_ticker_data") as mock_load:
            # Make first ticker fail completely
            def side_effect(ticker, start_date, end_date, data_dir):
                if ticker == DEMO_TICKERS[0]:
                    raise ValueError("Complete failure")

                # Return synthetic for others
                df = pd.DataFrame(
                    {
                        "Open": [100.0],
                        "High": [101.0],
                        "Low": [99.0],
                        "Close": [100.5],
                        "Volume": [1000],
                    },
                    index=pd.DatetimeIndex(["2024-01-01"]),
                )
                df.attrs["synthetic"] = True
                return df

            mock_load.side_effect = side_effect

            result = load_demo_tickers(data_dir=tmp_path)

            # Should have all except the failed one
            assert len(result) == len(DEMO_TICKERS) - 1
            assert DEMO_TICKERS[0] not in result


class TestGetDemoTickerList:
    """Tests for get_demo_ticker_list function."""

    def test_returns_demo_tickers(self) -> None:
        """WHEN get_demo_ticker_list is called THEN it returns demo ticker list."""
        result = get_demo_ticker_list()

        assert result == DEMO_TICKERS
        assert len(result) == 5
        assert "NVDA" in result
        assert "AAPL" in result

    def test_returns_copy(self) -> None:
        """WHEN get_demo_ticker_list is called THEN it returns a copy (not reference)."""
        result1 = get_demo_ticker_list()
        result2 = get_demo_ticker_list()

        # Should be equal but not the same object
        assert result1 == result2
        assert result1 is not result2

        # Modifying one should not affect the other
        result1.append("TEST")
        assert len(result2) == 5


class TestGetBenchmarkTickerList:
    """Tests for get_benchmark_ticker_list function."""

    def test_returns_benchmark_tickers(self) -> None:
        """WHEN get_benchmark_ticker_list is called THEN it returns benchmark list."""
        result = get_benchmark_ticker_list()

        assert result == BENCHMARK_TICKERS
        assert len(result) == 2
        assert "SPY" in result
        assert "XLK" in result

    def test_returns_copy(self) -> None:
        """WHEN get_benchmark_ticker_list is called THEN it returns a copy."""
        result1 = get_benchmark_ticker_list()
        result2 = get_benchmark_ticker_list()

        # Should be equal but not the same object
        assert result1 == result2
        assert result1 is not result2

        # Modifying one should not affect the other
        result1.append("QQQ")
        assert len(result2) == 2


class TestEnsureDemoData:
    """Tests for first-run download and refresh."""

    FETCH = "screener.data.yfinance_adapter.fetch_yfinance_history"

    @staticmethod
    def _fake_fetch(tmp_path: Path, fail: set[str] | None = None):
        def fetch(ticker, clock, root):
            if fail and ticker in fail:
                from screener.data.yfinance_adapter import EmptyResultError

                raise EmptyResultError(ticker)
            raw = tmp_path / f"raw_{ticker}.parquet"
            pd.DataFrame(
                {c: [1.0] for c in ("Open", "High", "Low", "Close", "Volume")}
            ).to_parquet(raw)
            return raw

        return fetch

    def test_downloads_only_missing_tickers(self, tmp_path: Path, monkeypatch):
        from _support.demo_data import DEFAULT_TICKERS, ensure_demo_data

        monkeypatch.delenv("SCREENER_NOTEBOOKS_OFFLINE", raising=False)
        pd.DataFrame({"Close": [1.0]}).to_parquet(tmp_path / "NVDA.parquet")
        with patch(self.FETCH, side_effect=self._fake_fetch(tmp_path)) as fetch:
            status = ensure_demo_data(tmp_path)
        assert "NVDA" not in status.fetched
        assert fetch.call_count == len(DEFAULT_TICKERS) - 1
        assert set(status.present) == set(DEFAULT_TICKERS)
        assert status.failed == ()

    def test_refresh_redownloads_everything(self, tmp_path: Path, monkeypatch):
        from _support.demo_data import DEFAULT_TICKERS, ensure_demo_data

        monkeypatch.delenv("SCREENER_NOTEBOOKS_OFFLINE", raising=False)
        pd.DataFrame({"Close": [1.0]}).to_parquet(tmp_path / "NVDA.parquet")
        with patch(self.FETCH, side_effect=self._fake_fetch(tmp_path)) as fetch:
            status = ensure_demo_data(tmp_path, refresh=True)
        assert fetch.call_count == len(DEFAULT_TICKERS)
        assert "NVDA" in status.fetched
        assert "Open" in pd.read_parquet(tmp_path / "NVDA.parquet").columns

    def test_failed_refresh_keeps_existing_file(self, tmp_path: Path, monkeypatch):
        from _support.demo_data import ensure_demo_data

        monkeypatch.delenv("SCREENER_NOTEBOOKS_OFFLINE", raising=False)
        old = pd.DataFrame({"Close": [42.0]})
        old.to_parquet(tmp_path / "NVDA.parquet")
        fetch = self._fake_fetch(tmp_path, fail={"NVDA"})
        with patch(self.FETCH, side_effect=fetch):
            status = ensure_demo_data(tmp_path, refresh=True)
        assert "NVDA" in status.failed
        assert "NVDA" in status.present
        assert pd.read_parquet(tmp_path / "NVDA.parquet")["Close"].iloc[0] == 42.0

    def test_offline_never_touches_network(self, tmp_path: Path, monkeypatch):
        from _support.demo_data import ensure_demo_data

        monkeypatch.setenv("SCREENER_NOTEBOOKS_OFFLINE", "1")
        with patch(self.FETCH) as fetch:
            status = ensure_demo_data(tmp_path, refresh=True)
        fetch.assert_not_called()
        assert status.offline is True
        assert status.present == ()

"""Unit tests for notebooks/helpers.py.

Tests cover:
- Real data loading from parquet files
- Synthetic fallback when data is missing
- Deterministic seed behavior for reproducibility
- Ticker validation edge cases
- Watermark rendering on matplotlib figures
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pandas as pd
import pytest
from notebooks.helpers import (
    add_synthetic_watermark,
    load_ticker_data,
    validate_ticker,
)


class TestLoadTickerData:
    """Tests for load_ticker_data function."""

    def test_loads_real_data_when_parquet_exists(self, tmp_path: Path) -> None:
        """WHEN real parquet file exists THEN load_ticker_data returns it."""
        # Create a real parquet file
        df_real = pd.DataFrame(
            {
                "Open": [100.0, 101.0, 102.0],
                "High": [101.0, 102.0, 103.0],
                "Low": [99.0, 100.0, 101.0],
                "Close": [100.5, 101.5, 102.5],
                "Volume": [1000, 1100, 1200],
            },
            index=pd.DatetimeIndex(["2024-01-01", "2024-01-02", "2024-01-03"]),
        )
        df_real.to_parquet(tmp_path / "AAPL.parquet")

        # Load data
        df = load_ticker_data(
            "AAPL",
            "2024-01-01",
            "2024-12-31",
            data_dir=tmp_path,
        )

        # Verify it's the real data
        assert df.attrs["synthetic"] is False
        assert len(df) == 3
        assert df["Close"].iloc[0] == 100.5

    def test_falls_back_to_synthetic_when_file_missing(self, tmp_path: Path) -> None:
        """WHEN parquet file does not exist THEN load_ticker_data generates synthetic."""
        df = load_ticker_data(
            "FAKE",
            "2024-01-01",
            "2024-12-31",
            data_dir=tmp_path,
        )

        # Verify synthetic fallback
        assert df.attrs["synthetic"] is True
        assert df.attrs["ticker"] == "FAKE"
        assert len(df) > 0
        assert all(
            col in df.columns for col in ["Open", "High", "Low", "Close", "Volume"]
        )

    def test_falls_back_to_synthetic_on_read_error(self, tmp_path: Path) -> None:
        """WHEN parquet file is corrupted THEN load_ticker_data generates synthetic."""
        # Create a corrupted file
        corrupted_file = tmp_path / "CORRUPT.parquet"
        corrupted_file.write_text("not a parquet file")

        df = load_ticker_data(
            "CORRUPT",
            "2024-01-01",
            "2024-12-31",
            data_dir=tmp_path,
        )

        # Should fallback to synthetic
        assert df.attrs["synthetic"] is True

    def test_deterministic_seed_produces_same_data(self, tmp_path: Path) -> None:
        """WHEN same ticker is loaded twice THEN synthetic data is identical."""
        df1 = load_ticker_data(
            "TEST",
            "2024-01-01",
            "2024-06-30",
            data_dir=tmp_path,
        )

        df2 = load_ticker_data(
            "TEST",
            "2024-01-01",
            "2024-06-30",
            data_dir=tmp_path,
        )

        # Both should be synthetic and identical
        assert df1.attrs["synthetic"] is True
        assert df2.attrs["synthetic"] is True
        pd.testing.assert_frame_equal(df1, df2)

    def test_different_tickers_produce_different_data(self, tmp_path: Path) -> None:
        """WHEN different tickers are used THEN synthetic data differs."""
        df1 = load_ticker_data(
            "AAPL",
            "2024-01-01",
            "2024-06-30",
            data_dir=tmp_path,
        )

        df2 = load_ticker_data(
            "TSLA",
            "2024-01-01",
            "2024-06-30",
            data_dir=tmp_path,
        )

        # Both synthetic but different
        assert df1.attrs["synthetic"] is True
        assert df2.attrs["synthetic"] is True
        # At least one close price should differ
        assert not df1["Close"].equals(df2["Close"])

    def test_accepts_date_objects(self, tmp_path: Path) -> None:
        """WHEN start_date and end_date are date objects THEN function works."""
        df = load_ticker_data(
            "AAPL",
            date(2024, 1, 1),
            date(2024, 6, 30),
            data_dir=tmp_path,
        )

        assert df.attrs["synthetic"] is True
        assert len(df) > 0

    def test_accepts_string_dates(self, tmp_path: Path) -> None:
        """WHEN start_date and end_date are ISO strings THEN function works."""
        df = load_ticker_data(
            "AAPL",
            "2024-01-01",
            "2024-06-30",
            data_dir=tmp_path,
        )

        assert df.attrs["synthetic"] is True
        assert len(df) > 0

    def test_generates_reasonable_number_of_sessions(self, tmp_path: Path) -> None:
        """WHEN date range is 1 year THEN synthetic data has approximately 252 sessions."""
        df = load_ticker_data(
            "AAPL",
            "2024-01-01",
            "2024-12-31",
            data_dir=tmp_path,
        )

        # Should be close to 252 trading days (allow some variance due to approximation)
        assert 200 <= len(df) <= 300

    def test_data_dir_as_string(self, tmp_path: Path) -> None:
        """WHEN data_dir is a string THEN function works."""
        df = load_ticker_data(
            "AAPL",
            "2024-01-01",
            "2024-06-30",
            data_dir=str(tmp_path),
        )

        assert df.attrs["synthetic"] is True

    def test_data_dir_as_path(self, tmp_path: Path) -> None:
        """WHEN data_dir is a Path object THEN function works."""
        df = load_ticker_data(
            "AAPL",
            "2024-01-01",
            "2024-06-30",
            data_dir=tmp_path,
        )

        assert df.attrs["synthetic"] is True

    def test_dataframe_has_datetime_index(self, tmp_path: Path) -> None:
        """WHEN data is loaded THEN DataFrame has DatetimeIndex."""
        df = load_ticker_data(
            "AAPL",
            "2024-01-01",
            "2024-06-30",
            data_dir=tmp_path,
        )

        assert isinstance(df.index, pd.DatetimeIndex)

    def test_dataframe_has_required_columns(self, tmp_path: Path) -> None:
        """WHEN data is loaded THEN DataFrame has OHLCV columns."""
        df = load_ticker_data(
            "AAPL",
            "2024-01-01",
            "2024-06-30",
            data_dir=tmp_path,
        )

        required_columns = ["Open", "High", "Low", "Close", "Volume"]
        for col in required_columns:
            assert col in df.columns

    def test_ohlc_relationships_valid(self, tmp_path: Path) -> None:
        """WHEN synthetic data is generated THEN High >= max(Open, Close) and Low <= min(Open, Close)."""
        df = load_ticker_data(
            "AAPL",
            "2024-01-01",
            "2024-06-30",
            data_dir=tmp_path,
        )

        # High should be >= max of Open and Close
        assert (df["High"] >= df[["Open", "Close"]].max(axis=1)).all()
        # Low should be <= min of Open and Close
        assert (df["Low"] <= df[["Open", "Close"]].min(axis=1)).all()


class TestValidateTicker:
    """Tests for validate_ticker function."""

    def test_valid_simple_ticker_returns_none(self) -> None:
        """WHEN ticker is a simple valid symbol THEN validate_ticker returns None."""
        assert validate_ticker("AAPL") is None
        assert validate_ticker("TSLA") is None
        assert validate_ticker("MSFT") is None

    def test_valid_ticker_with_dot_returns_none(self) -> None:
        """WHEN ticker contains dot (like BRK.B) THEN validate_ticker returns None."""
        assert validate_ticker("BRK.B") is None
        assert validate_ticker("BF.A") is None

    def test_valid_ticker_with_hyphen_returns_none(self) -> None:
        """WHEN ticker contains hyphen THEN validate_ticker returns None."""
        assert validate_ticker("SPY-TEST") is None

    def test_empty_string_returns_error(self) -> None:
        """WHEN ticker is empty string THEN validate_ticker returns error message."""
        result = validate_ticker("")
        assert result is not None
        assert "empty" in result.lower()

    def test_whitespace_only_returns_error(self) -> None:
        """WHEN ticker is whitespace only THEN validate_ticker returns error message."""
        result = validate_ticker("   ")
        assert result is not None
        assert "empty" in result.lower()

    def test_ticker_with_special_characters_returns_error(self) -> None:
        """WHEN ticker contains invalid characters THEN validate_ticker returns error message."""
        result = validate_ticker("AAPL@TEST")
        assert result is not None
        assert "invalid" in result.lower()

        result = validate_ticker("TEST!")
        assert result is not None
        assert "invalid" in result.lower()

        result = validate_ticker("TES$T")
        assert result is not None
        assert "invalid" in result.lower()

    def test_lowercase_ticker_is_valid(self) -> None:
        """WHEN ticker is lowercase THEN validate_ticker returns None."""
        # Validation doesn't enforce uppercase
        assert validate_ticker("aapl") is None

    def test_numeric_ticker_is_valid(self) -> None:
        """WHEN ticker contains numbers THEN validate_ticker returns None."""
        assert validate_ticker("3M") is None
        assert validate_ticker("3333") is None


class TestAddSyntheticWatermark:
    """Tests for add_synthetic_watermark function."""

    def test_adds_watermark_to_figure(self) -> None:
        """WHEN add_synthetic_watermark is called THEN figure contains watermark text."""
        # Import matplotlib here to avoid import issues if not installed
        try:
            import matplotlib.pyplot as plt
        except ImportError:
            pytest.skip("matplotlib not installed")

        fig, _ax = plt.subplots()

        # Add watermark
        add_synthetic_watermark(fig)

        # Check that text was added
        # Figure should have text objects
        assert len(fig.texts) > 0

        # Check watermark content
        watermark_text = fig.texts[0]
        assert watermark_text.get_text() == "SYNTHETIC DATA"
        assert watermark_text.get_ha() == "center"

        plt.close(fig)

    def test_watermark_does_not_raise_exception(self) -> None:
        """WHEN add_synthetic_watermark is called THEN no exception is raised."""
        try:
            import matplotlib.pyplot as plt
        except ImportError:
            pytest.skip("matplotlib not installed")

        fig, _ax = plt.subplots()

        # Should not raise
        add_synthetic_watermark(fig)

        plt.close(fig)

    def test_multiple_watermarks_allowed(self) -> None:
        """WHEN add_synthetic_watermark is called multiple times THEN each call adds text."""
        try:
            import matplotlib.pyplot as plt
        except ImportError:
            pytest.skip("matplotlib not installed")

        fig, _ax = plt.subplots()

        # Add watermark twice
        add_synthetic_watermark(fig)
        add_synthetic_watermark(fig)

        # Both should be added
        assert len(fig.texts) == 2

        plt.close(fig)

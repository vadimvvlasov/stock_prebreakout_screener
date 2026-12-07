import json
from datetime import UTC, date, datetime
from pathlib import Path

import pandas as pd
import pytest

from screener.calendars.nyse import NyseCalendar
from screener.data.build_directory import (
    BarQualityWriter,
    BuildInputs,
    BuildMetadata,
    NoBarsError,
    OutputExistsError,
    RawFileError,
    UnsupportedModeError,
    build_directory,
)
from screener.data.corporate_actions import (
    COLUMNS,
    CorporateAction,
    CorporateActionsStore,
)
from screener.data.panel_loader import (
    BarFrameValidator,
    BarsFormatError,
    ParquetBarSource,
    load_panel,
)
from screener.data.quality_report import DuplicateSymbolError
from screener.data.snapshot_freeze import SnapshotMetadata, SourceUrl, freeze
from screener.data.snapshot_verify import verify
from screener.domain.enums import AdjustmentMode, CorporateActionType

# Synthetic data (synthetic=True): tiny hand-made bars, not from any provider.
# Sessions: Tue 2024-01-02 .. Fri 2024-01-05.
CAL = NyseCalendar()
RAW = AdjustmentMode.RAW
SPLIT = AdjustmentMode.SPLIT_ADJUSTED
DAYS = ["2024-01-02", "2024-01-03", "2024-01-04", "2024-01-05"]
NOW = datetime(2024, 2, 1, tzinfo=UTC)
START, END = date(2024, 1, 2), date(2024, 1, 5)


def make_bars(base: float, tz: str | None = None) -> pd.DataFrame:
    rows = [
        (base + i, base + i + 2, base + i - 1, base + i + 1, 1000.0 + i)
        for i in range(4)
    ]
    index = pd.DatetimeIndex(DAYS)
    if tz:
        index = index.tz_localize(tz)
    frame = pd.DataFrame(
        rows, index=index, columns=["Open", "High", "Low", "Close", "Volume"]
    )
    frame["Adj Close"] = frame["Close"]
    return frame


def log_line(symbol: str, status: str, path: Path | None, at: str = "1") -> str:
    return json.dumps(
        {
            "symbol": symbol,
            "status": status,
            "reason": None if status == "ok" else f"{symbol}: no data",
            "error": None if status == "ok" else "KeyError",
            "attempts": 1,
            "logged_at": f"2024-01-10T00:00:0{at}+00:00",
            "path": None if path is None else str(path),
        }
    )


class World:
    def __init__(self, tmp: Path) -> None:
        self.tmp = tmp
        self.raw = tmp / "raw"
        self.raw.mkdir()
        self.log = tmp / "fetch_log.jsonl"
        self.actions = tmp / "actions.parquet"
        self.out = tmp / "build"
        self.lines: list[str] = []

    def add_ok(self, symbol: str, frame: pd.DataFrame, at: str = "1") -> Path:
        path = self.raw / f"{symbol}-{at}.parquet"
        frame.to_parquet(path)
        self.lines.append(log_line(symbol, "ok", path, at))
        self.flush()
        return path

    def add_failed(self, symbol: str, at: str = "2") -> None:
        self.lines.append(log_line(symbol, "failed", None, at))
        self.flush()

    def flush(self) -> None:
        self.log.write_text("\n".join(self.lines) + "\n", encoding="utf-8")

    def split(self, symbol: str, day: date, ratio: float) -> None:
        action = CorporateAction(symbol, day, CorporateActionType.SPLIT, ratio)
        CorporateActionsStore(self.actions).upsert([action], NOW)

    def inputs(self, **changes) -> BuildInputs:
        values = {
            "fetch_log_path": self.log,
            "actions_path": self.actions,
            "output_dir": self.out,
            "modes": [RAW, SPLIT],
            "calendar": CAL,
            "start": START,
            "end": END,
            "clock": lambda: NOW,
            "metadata": BuildMetadata(
                "synthetic",
                "1.0",
                [SourceUrl("https://example.test/a", "2024-01-01T00:00:00+00:00")],
                "u-1",
                "n-1",
            ),
        }
        values.update(changes)
        return BuildInputs(**values)


@pytest.fixture
def world(tmp_path: Path) -> World:
    return World(tmp_path)


def files(root: Path) -> list[str]:
    return sorted(
        p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file()
    )


def test_build_writes_exactly_the_standard_layout(world):
    world.add_ok("AAA", make_bars(10))
    build_directory(world.inputs())
    assert files(world.out) == [
        "bar_quality/AAA.parquet",
        "bars/raw/AAA.parquet",
        "bars/split_adjusted/AAA.parquet",
        "build_metadata.json",
        "corporate_actions.parquet",
        "fetch_log.jsonl",
        "quality_report.json",
    ]


def test_single_mode_still_uses_mode_subdirectory(world):
    world.add_ok("AAA", make_bars(10))
    build_directory(world.inputs(modes=[RAW]))
    assert (world.out / "bars" / "raw" / "AAA.parquet").is_file()
    assert not (world.out / "bars" / "split_adjusted").exists()


def test_total_return_mode_is_rejected(world):
    world.add_ok("AAA", make_bars(10))
    with pytest.raises(UnsupportedModeError):
        build_directory(world.inputs(modes=[AdjustmentMode.TOTAL_RETURN]))
    assert not world.out.exists()


def test_bars_files_read_back_through_panel_source_and_validator(world):
    world.add_ok("AAA", make_bars(10))
    world.split("AAA", date(2024, 1, 4), 2.0)
    build_directory(world.inputs())
    for mode in (RAW, SPLIT):
        frame = ParquetBarSource().read(world.out, mode, "AAA")
        assert BarFrameValidator().validate("AAA", frame) == [
            date(2024, 1, 2),
            date(2024, 1, 3),
            date(2024, 1, 4),
            date(2024, 1, 5),
        ]
        assert list(frame.columns) == ["Open", "High", "Low", "Close", "Volume"]
        assert set(frame.dtypes.astype(str)) == {"float64"}


def test_raw_bars_are_the_raw_close_untouched(world):
    raw = make_bars(10)
    raw["Adj Close"] = 1.0  # must not leak into Close
    world.add_ok("AAA", raw)
    build_directory(world.inputs())
    frame = ParquetBarSource().read(world.out, RAW, "AAA")
    assert frame["Close"].tolist() == [11.0, 12.0, 13.0, 14.0]
    assert frame["Volume"].tolist() == [1000.0, 1001.0, 1002.0, 1003.0]


def test_split_adjusted_bars_use_the_symbol_splits(world):
    world.add_ok("AAA", make_bars(10))
    world.add_ok("BBB", make_bars(10))
    world.split("AAA", date(2024, 1, 4), 2.0)
    build_directory(world.inputs())
    # 2:1 on Jan 4: bars before it have prices / 2 and volume * 2.
    aaa = ParquetBarSource().read(world.out, SPLIT, "AAA")
    assert aaa["Close"].tolist() == [5.5, 6.0, 13.0, 14.0]
    assert aaa["Volume"].tolist() == [2000.0, 2002.0, 1002.0, 1003.0]
    bbb = ParquetBarSource().read(world.out, SPLIT, "BBB")
    assert bbb["Close"].tolist() == [11.0, 12.0, 13.0, 14.0]


def test_tz_aware_raw_index_keeps_calendar_date(world):
    world.add_ok("AAA", make_bars(10, tz="America/New_York"))
    build_directory(world.inputs(modes=[RAW]))
    frame = ParquetBarSource().read(world.out, RAW, "AAA")
    assert frame.index.tz is None
    assert frame.index[0] == pd.Timestamp("2024-01-02")


def test_corporate_actions_file_is_the_store_contents(world):
    world.add_ok("AAA", make_bars(10))
    world.split("AAA", date(2024, 1, 4), 2.0)
    world.split("ZZZ", date(2024, 1, 3), 3.0)
    build_directory(world.inputs())
    written = pd.read_parquet(world.out / "corporate_actions.parquet")
    assert list(written.columns) == COLUMNS
    assert sorted(written["instrument"]) == ["AAA", "ZZZ"]
    pd.testing.assert_frame_equal(written, CorporateActionsStore(world.actions).read())


def test_missing_actions_store_gives_empty_table_with_columns(world):
    world.add_ok("AAA", make_bars(10))
    build_directory(world.inputs())
    written = pd.read_parquet(world.out / "corporate_actions.parquet")
    assert len(written) == 0
    assert list(written.columns) == COLUMNS


def test_fetch_log_copy_is_byte_identical(world):
    world.add_ok("AAA", make_bars(10))
    world.log.write_bytes(world.log.read_bytes() + b"not json\n")
    build_directory(world.inputs())
    assert (world.out / "fetch_log.jsonl").read_bytes() == world.log.read_bytes()


def test_quality_report_has_coverage_and_failed_symbols(world):
    world.add_ok("AAA", make_bars(10))
    world.add_failed("BBB")
    build_directory(world.inputs(symbols=["AAA", "BBB", "CCC"]))
    report = json.loads((world.out / "quality_report.json").read_text())
    by_symbol = {t["symbol"]: t for t in report["tickers"]}
    assert by_symbol["AAA"]["present_sessions"] == 4
    assert by_symbol["AAA"]["expected_sessions"] == 4
    assert by_symbol["BBB"]["fetch_status"] == "failed"
    assert by_symbol["CCC"]["fetch_status"] == "not_fetched"
    assert [f["symbol"] for f in report["failed_tickers"]] == ["BBB"]
    assert report["generated_at"] == NOW.isoformat()
    assert not (world.out / "bars" / "raw" / "BBB.parquet").exists()
    assert not (world.out / "bars" / "raw" / "CCC.parquet").exists()


def test_build_metadata_content_and_format(world):
    world.add_ok("AAA", make_bars(10))
    build_directory(world.inputs(modes=[SPLIT, RAW]))
    text = (world.out / "build_metadata.json").read_text()
    assert text.endswith("}\n")
    data = json.loads(text)
    assert text == json.dumps(data, indent=2, sort_keys=True) + "\n"
    assert data == {
        "schema_version": 1,
        "provider": {"name": "synthetic", "version": "1.0"},
        "source_urls": [
            {
                "url": "https://example.test/a",
                "retrieved_at": "2024-01-01T00:00:00+00:00",
            }
        ],
        "universe_snapshot_id": "u-1",
        "adjustment_modes": ["split_adjusted", "raw"],
        "normalization_version": "n-1",
    }


def test_default_symbols_are_those_with_latest_ok_line(world):
    world.add_ok("AAA", make_bars(10))
    world.add_ok("BBB", make_bars(20), at="1")
    world.add_failed("BBB", at="3")  # latest line failed
    build_directory(world.inputs())
    assert (world.out / "bars" / "raw" / "AAA.parquet").is_file()
    assert not (world.out / "bars" / "raw" / "BBB.parquet").exists()


def test_latest_ok_line_selects_the_raw_file(world):
    world.add_ok("AAA", make_bars(10), at="1")
    world.add_ok("AAA", make_bars(50), at="2")
    build_directory(world.inputs(modes=[RAW]))
    frame = ParquetBarSource().read(world.out, RAW, "AAA")
    assert frame["Close"].iloc[0] == 51.0


def test_ok_line_with_missing_raw_file_raises_and_writes_nothing(world):
    world.add_ok("AAA", make_bars(10))
    path = world.add_ok("BBB", make_bars(10))
    path.unlink()
    with pytest.raises(RawFileError, match="BBB"):
        build_directory(world.inputs())
    assert not world.out.exists()
    assert not [p for p in world.tmp.iterdir() if p.name.startswith(".build")]


def test_raw_file_missing_columns_raises_naming_symbol(world):
    world.add_ok("AAA", make_bars(10).drop(columns=["Volume"]))
    with pytest.raises(BarsFormatError, match="AAA"):
        build_directory(world.inputs())
    assert not world.out.exists()


def test_raw_file_with_duplicate_dates_raises_naming_symbol(world):
    frame = make_bars(10)
    frame.index = pd.DatetimeIndex([DAYS[0]] * 2 + DAYS[2:])
    world.add_ok("AAA", frame)
    with pytest.raises(BarsFormatError, match="AAA"):
        build_directory(world.inputs())
    assert not world.out.exists()


def test_zero_symbols_with_bars_raises(world):
    world.add_failed("AAA")
    with pytest.raises(NoBarsError):
        build_directory(world.inputs())
    assert not world.out.exists()


def test_non_empty_output_dir_raises_and_is_untouched(world):
    world.add_ok("AAA", make_bars(10))
    world.out.mkdir()
    (world.out / "keep.txt").write_text("x")
    with pytest.raises(OutputExistsError):
        build_directory(world.inputs())
    assert files(world.out) == ["keep.txt"]


def test_empty_existing_output_dir_is_filled(world):
    world.add_ok("AAA", make_bars(10))
    world.out.mkdir()
    build_directory(world.inputs())
    assert "quality_report.json" in files(world.out)


def test_duplicate_symbols_are_rejected(world):
    world.add_ok("AAA", make_bars(10))
    with pytest.raises(DuplicateSymbolError):
        build_directory(world.inputs(symbols=["AAA", "AAA"]))
    assert not world.out.exists()


def test_two_runs_are_deterministic(world):
    world.add_ok("AAA", make_bars(10))
    world.split("AAA", date(2024, 1, 4), 2.0)
    build_directory(world.inputs())
    second = world.tmp / "build2"
    build_directory(world.inputs(output_dir=second))
    for name in ("quality_report.json", "build_metadata.json", "fetch_log.jsonl"):
        assert (world.out / name).read_bytes() == (second / name).read_bytes()
    for mode in (RAW, SPLIT):
        pd.testing.assert_frame_equal(
            ParquetBarSource().read(world.out, mode, "AAA"),
            ParquetBarSource().read(second, mode, "AAA"),
        )


@pytest.mark.parametrize("mode", [RAW, SPLIT])
def test_build_freeze_load_panel_end_to_end(world, mode):
    world.add_ok("AAA", make_bars(10))
    world.add_ok("BBB", make_bars(20))
    world.split("AAA", date(2024, 1, 4), 2.0)
    build_directory(world.inputs())
    meta = json.loads((world.out / "build_metadata.json").read_text())
    metadata = SnapshotMetadata(
        provider_name=meta["provider"]["name"],
        provider_version=meta["provider"]["version"],
        source_urls=[SourceUrl(**u) for u in meta["source_urls"]],
        universe_snapshot_id=meta["universe_snapshot_id"],
        adjustment_modes=[AdjustmentMode(m) for m in meta["adjustment_modes"]],
        calendar_source=CAL.source,
        normalization_version=meta["normalization_version"],
    )
    snapshot = freeze(world.out, world.tmp / "snapshots", metadata, lambda: NOW)
    panel = load_panel(snapshot, mode, CAL)
    assert panel.tickers == ("AAA", "BBB")
    expected_first_aaa = 11.0 if mode is RAW else 5.5
    assert panel.close[0][0] == expected_first_aaa
    assert panel.close[1][0] == 21.0


def read_status(root: Path, symbol: str) -> pd.DataFrame:
    return pd.read_parquet(root / "bar_quality" / f"{symbol}.parquet")


def stale_and_invalid_bars() -> pd.DataFrame:
    # 8 sessions 2024-01-02..2024-01-11. Bar 0 has volume 100; bars 1-3 repeat
    # its OHLC with volume 0 -> stale run of 3, which also marks bar 0 (4 stale).
    # Bar 5 (Jan 9): High 8 below Low 12 -> invalid. All other bars are valid.
    days = pd.bdate_range("2024-01-02", "2024-01-11")
    rows = [
        (10, 11, 9, 10, 100),
        (10, 11, 9, 10, 0),
        (10, 11, 9, 10, 0),
        (10, 11, 9, 10, 0),
        (12, 13, 11, 12, 100),
        (13, 8, 12, 13, 100),
        (14, 15, 13, 14, 100),
        (15, 16, 14, 15, 100),
    ]
    frame = pd.DataFrame(
        rows, index=days, columns=["Open", "High", "Low", "Close", "Volume"]
    )
    return frame.astype("float64")


def test_bar_quality_statuses_exact_per_date(world):
    world.add_ok("AAA", stale_and_invalid_bars())
    build_directory(world.inputs(end=date(2024, 1, 11)))
    status = read_status(world.out, "AAA")
    assert list(status.columns) == ["status"]
    assert status["status"].tolist() == [
        "stale",
        "stale",
        "stale",
        "stale",
        "valid",
        "invalid",
        "valid",
        "valid",
    ]
    assert status.index.tolist() == list(pd.bdate_range("2024-01-02", "2024-01-11"))


def test_bar_quality_rows_equal_raw_rows(world):
    world.add_ok("AAA", make_bars(10))
    build_directory(world.inputs())
    raw = ParquetBarSource().read(world.out, RAW, "AAA")
    status = read_status(world.out, "AAA")
    assert status.index.equals(raw.index)
    assert status.index.tz is None
    assert status["status"].tolist() == ["valid"] * 4


def test_symbol_without_bars_gets_no_bar_quality_file(world):
    world.add_ok("AAA", make_bars(10))
    world.add_failed("BBB")
    build_directory(world.inputs())
    assert "bar_quality/BBB.parquet" not in files(world.out)
    assert "bar_quality/AAA.parquet" in files(world.out)


def test_bar_quality_zero_row_raw_gives_zero_row_file(world):
    world.add_ok("AAA", make_bars(10))
    world.add_ok("EMP", make_bars(10).iloc[0:0])
    build_directory(world.inputs())
    status = read_status(world.out, "EMP")
    assert len(status) == 0
    assert list(status.columns) == ["status"]


def test_bar_quality_writer_keeps_duplicate_and_out_of_order_dates(tmp_path):
    # The producer's reader rejects such raw files upstream; the writer itself
    # must still keep order and duplicates as given (no sort, no drop).
    index = pd.DatetimeIndex(["2024-01-03", "2024-01-02", "2024-01-02"])
    statuses = pd.Series(["valid", "invalid", "stale"], index=index, dtype="object")
    BarQualityWriter().write(tmp_path, "AAA", statuses)
    status = read_status(tmp_path, "AAA")
    assert status.index.tolist() == index.tolist()
    assert status["status"].tolist() == ["valid", "invalid", "stale"]


def test_bar_quality_files_are_deterministic(world):
    world.add_ok("AAA", stale_and_invalid_bars())
    build_directory(world.inputs(end=date(2024, 1, 11)))
    second = world.tmp / "build2"
    build_directory(world.inputs(output_dir=second, end=date(2024, 1, 11)))
    assert (world.out / "bar_quality" / "AAA.parquet").read_bytes() == (
        second / "bar_quality" / "AAA.parquet"
    ).read_bytes()


def test_freeze_copies_bar_quality_and_verify_passes(world):
    world.add_ok("AAA", make_bars(10))
    build_directory(world.inputs())
    meta = json.loads((world.out / "build_metadata.json").read_text())
    metadata = SnapshotMetadata(
        provider_name=meta["provider"]["name"],
        provider_version=meta["provider"]["version"],
        source_urls=[SourceUrl(**u) for u in meta["source_urls"]],
        universe_snapshot_id=meta["universe_snapshot_id"],
        adjustment_modes=[AdjustmentMode(m) for m in meta["adjustment_modes"]],
        calendar_source=CAL.source,
        normalization_version=meta["normalization_version"],
    )
    snapshot = freeze(world.out, world.tmp / "snapshots", metadata, lambda: NOW)
    assert (snapshot / "bar_quality" / "AAA.parquet").is_file()
    assert verify(snapshot).ok

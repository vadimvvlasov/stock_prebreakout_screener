import json
import shutil
from datetime import UTC, date, datetime
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from screener.calendars.nyse import NyseCalendar
from screener.calendars.protocol import CalendarSource
from screener.data.panel_loader import (
    NO_BAR,
    QUALITY_CODES,
    AdjustmentModeUnavailableError,
    BarOffCalendarError,
    BarsFormatError,
    CalendarMismatchError,
    MissingBarsError,
    MissingQualityError,
    Panel,
    PanelLoadError,
    QualityFormatError,
    SnapshotNotVerifiedError,
    load_panel,
)
from screener.data.snapshot_freeze import (
    SnapshotError,
    SnapshotMetadata,
    SourceUrl,
    freeze,
)
from screener.data.snapshot_verify import SnapshotVerifyError
from screener.domain.enums import AdjustmentMode, BarQuality

# Synthetic data (synthetic=True): tiny hand-made bars, not from any provider.
# 2024 sessions used: Jan 2 (Tue), 3, 4, 5 (Fri); Jan 6-7 weekend; Jan 8 (Mon).
CAL = NyseCalendar()
D2, D3, D4, D5, D8 = (date(2024, 1, d) for d in (2, 3, 4, 5, 8))
RAW = AdjustmentMode.RAW
SPLIT = AdjustmentMode.SPLIT_ADJUSTED


def bars(rows: dict[str, tuple], **extra) -> pd.DataFrame:
    """rows: 'YYYY-MM-DD' -> (open, high, low, close, volume)."""
    frame = pd.DataFrame(
        list(rows.values()),
        index=pd.DatetimeIndex(list(rows)),
        columns=["Open", "High", "Low", "Close", "Volume"],
        dtype="float64",
    )
    for name, value in extra.items():
        frame[name] = value
    return frame


def coverage_of(frames: dict[str, pd.DataFrame]) -> list[dict]:
    return [
        {
            "symbol": s,
            "first_date": f.index.min().date().isoformat(),
            "last_date": f.index.max().date().isoformat(),
            "expected_sessions": len(f),
            "present_sessions": len(f),
        }
        for s, f in frames.items()
    ]


def status_frame(index, statuses) -> pd.DataFrame:
    return pd.DataFrame(
        {"status": pd.Series(list(statuses), index=index, dtype="string")}
    )


def all_valid(frames: dict[str, pd.DataFrame]) -> dict[str, pd.DataFrame]:
    return {s: status_frame(f.index, ["valid"] * len(f)) for s, f in frames.items()}


def make_snapshot(
    tmp_path: Path,
    per_mode: dict[AdjustmentMode, dict[str, pd.DataFrame]],
    coverage: list[dict] | None = None,
    calendar_source: CalendarSource | None = None,
    failed: list[dict] | None = None,
    quality: dict[str, pd.DataFrame] | None = None,
    write_quality: bool = True,
) -> Path:
    build = tmp_path / "build"
    for mode, frames in per_mode.items():
        (build / "bars" / mode.value).mkdir(parents=True)
        for symbol, frame in frames.items():
            frame.to_parquet(build / "bars" / mode.value / f"{symbol}.parquet")
    first = next(iter(per_mode.values()))
    if write_quality:
        (build / "bar_quality").mkdir(parents=True)
        for symbol, frame in {**all_valid(first), **(quality or {})}.items():
            frame.to_parquet(build / "bar_quality" / f"{symbol}.parquet")
    if coverage is None:
        coverage = coverage_of(first)
    report = {"tickers": coverage, "failed_tickers": failed or []}
    (build / "quality_report.json").write_text(json.dumps(report), encoding="utf-8")
    metadata = SnapshotMetadata(
        provider_name="synthetic",
        provider_version="1.0",
        source_urls=[SourceUrl("https://example.test/a", "2024-01-01T00:00:00+00:00")],
        universe_snapshot_id="u-1",
        adjustment_modes=list(per_mode),
        calendar_source=calendar_source or CAL.source,
        normalization_version="n-1",
    )
    return freeze(
        build,
        tmp_path / "snapshots",
        metadata,
        lambda: datetime(2024, 1, 2, tzinfo=UTC),
    )


def row(v: float) -> tuple:
    return (v, v + 1, v - 1, v + 0.5, v * 100)


def load(snap: Path, mode: AdjustmentMode = RAW, source=None) -> Panel:
    return load_panel(snap, mode, CAL, source)


def same(a: Panel, b: Panel) -> bool:
    return all(
        np.array_equal(getattr(a, f), getattr(b, f), equal_nan=True)
        for f in ("open", "high", "low", "close", "volume")
    )


# --- Verification ---------------------------------------------------------


def test_unmodified_snapshot_loads(tmp_path):
    snap = make_snapshot(tmp_path, {RAW: {"AAA": bars({"2024-01-02": row(10)})}})
    panel = load(snap)
    assert panel.tickers == ("AAA",)
    assert panel.close.tolist() == [[10.5]]


def test_corrupted_bars_file_is_refused(tmp_path):
    snap = make_snapshot(tmp_path, {RAW: {"AAA": bars({"2024-01-02": row(10)})}})
    copy = tmp_path / "copy"
    shutil.copytree(snap, copy)
    path = copy / "bars" / "raw" / "AAA.parquet"
    data = bytearray(path.read_bytes())
    data[len(data) // 2] ^= 0xFF
    path.write_bytes(bytes(data))
    with pytest.raises(SnapshotNotVerifiedError) as error:
        load(copy)
    assert "bars/raw/AAA.parquet" in str(error.value)
    assert isinstance(error.value, SnapshotError)
    assert load(snap).tickers == ("AAA",)


def test_extra_file_is_refused_and_listed(tmp_path):
    snap = make_snapshot(tmp_path, {RAW: {"AAA": bars({"2024-01-02": row(10)})}})
    (snap / "stray.txt").write_text("x")
    with pytest.raises(SnapshotNotVerifiedError, match="stray.txt"):
        load(snap)


def test_snapshot_hash_mismatch_is_refused(tmp_path):
    snap = make_snapshot(tmp_path, {RAW: {"AAA": bars({"2024-01-02": row(10)})}})
    path = snap / "manifest.json"
    data = json.loads(path.read_text())
    data["snapshot_hash"] = "0" * 64
    path.write_text(json.dumps(data))
    with pytest.raises(SnapshotNotVerifiedError, match="hash mismatch"):
        load(snap)


def test_bad_snapshot_dir_propagates_verify_error(tmp_path):
    with pytest.raises(SnapshotVerifyError):
        load(tmp_path / "nope")


def test_unverified_snapshot_does_not_read_bars(tmp_path):
    snap = make_snapshot(tmp_path, {RAW: {"AAA": bars({"2024-01-02": row(10)})}})
    (snap / "stray.txt").write_text("x")

    class Spy:
        calls = 0

        def read(self, *args):
            Spy.calls += 1

    with pytest.raises(SnapshotNotVerifiedError):
        load(snap, source=Spy())
    assert Spy.calls == 0


# --- Calendar and shape ---------------------------------------------------


def test_dates_are_sessions_between_min_first_and_max_last(tmp_path):
    frames = {
        "AAA": bars({"2024-01-02": row(10), "2024-01-03": row(11)}),
        "BBB": bars({"2024-01-04": row(20), "2024-01-08": row(21)}),
    }
    panel = load(make_snapshot(tmp_path, {RAW: frames}))
    # Jan 6-7 is a weekend: Jan 2,3,4,5,8
    assert panel.dates == (D2, D3, D4, D5, D8)
    assert panel.open.shape == (2, 5)


def test_session_with_no_bars_is_an_all_nan_column(tmp_path):
    frames = {
        "AAA": bars({"2024-01-02": row(10), "2024-01-08": row(11)}),
    }
    panel = load(make_snapshot(tmp_path, {RAW: frames}))
    assert panel.dates == (D2, D3, D4, D5, D8)
    for name in ("open", "high", "low", "close", "volume"):
        assert np.isnan(getattr(panel, name)[:, 1:4]).all()


def test_calendar_source_differs_from_manifest_raises(tmp_path):
    other = CalendarSource("exchange_calendars", "0.0.0", "XNYS")
    snap = make_snapshot(
        tmp_path,
        {RAW: {"AAA": bars({"2024-01-02": row(10)})}},
        calendar_source=other,
    )
    with pytest.raises(CalendarMismatchError):
        load(snap)


def test_bar_on_non_session_day_raises_naming_ticker_and_date(tmp_path):
    # 2024-01-06 is a Saturday.
    frames = {"AAA": bars({"2024-01-05": row(10), "2024-01-06": row(11)})}
    snap = make_snapshot(tmp_path, {RAW: frames})
    with pytest.raises(BarOffCalendarError, match=r"AAA.*2024-01-06"):
        load(snap)


def test_failed_symbols_are_not_rows(tmp_path):
    snap = make_snapshot(
        tmp_path,
        {RAW: {"AAA": bars({"2024-01-02": row(10)})}},
        failed=[
            {
                "symbol": "ZZZ",
                "reason": "x",
                "error": "x",
                "attempts": 1,
                "logged_at": "t",
            }
        ],
    )
    assert load(snap).tickers == ("AAA",)


def test_coverage_symbol_without_bars_file_raises(tmp_path):
    frames = {"AAA": bars({"2024-01-02": row(10)})}
    coverage = coverage_of(frames) + coverage_of({"BBB": bars({"2024-01-02": row(10)})})
    snap = make_snapshot(tmp_path, {RAW: frames}, coverage=coverage)
    with pytest.raises(MissingBarsError, match="BBB"):
        load(snap)


# --- Alignment and NaN ----------------------------------------------------


def test_late_starting_ticker_is_nan_before_first_bar(tmp_path):
    frames = {
        "AAA": bars({"2024-01-02": row(10), "2024-01-03": row(11)}),
        "BBB": bars({"2024-01-04": row(20)}),
    }
    panel = load(make_snapshot(tmp_path, {RAW: frames}))
    assert panel.dates == (D2, D3, D4)
    for name in ("open", "high", "low", "close", "volume"):
        arr = getattr(panel, name)
        assert np.isnan(arr[1, :2]).all()
        assert not np.isnan(arr[0, :2]).any()
    # BBB on Jan 4: open 20, high 21, low 19, close 20.5, volume 2000
    assert panel.open[1, 2] == 20
    assert panel.high[1, 2] == 21
    assert panel.low[1, 2] == 19
    assert panel.close[1, 2] == 20.5
    assert panel.volume[1, 2] == 2000
    # AAA on Jan 3 lands in column 1: open 11
    assert panel.open[0, 1] == 11


def test_delisted_ticker_is_nan_after_last_bar(tmp_path):
    frames = {
        "AAA": bars({"2024-01-02": row(10)}),
        "BBB": bars({"2024-01-02": row(20), "2024-01-04": row(21)}),
    }
    panel = load(make_snapshot(tmp_path, {RAW: frames}))
    assert panel.dates == (D2, D3, D4)
    for name in ("open", "high", "low", "close", "volume"):
        arr = getattr(panel, name)
        assert not np.isnan(arr[0, 0])
        assert np.isnan(arr[0, 1:]).all()


def test_missing_session_inside_history_is_nan_not_filled(tmp_path):
    frames = {"AAA": bars({"2024-01-02": row(10), "2024-01-04": row(12)})}
    panel = load(make_snapshot(tmp_path, {RAW: frames}))
    for name in ("open", "high", "low", "close", "volume"):
        arr = getattr(panel, name)
        assert np.isnan(arr[0, 1])
        assert not np.isnan(arr[0, [0, 2]]).any()


def test_nan_in_one_field_stays_nan_and_other_fields_are_kept(tmp_path):
    frame = bars({"2024-01-02": (10, 11, 9, np.nan, 500)})
    panel = load(make_snapshot(tmp_path, {RAW: {"AAA": frame}}))
    assert np.isnan(panel.close[0, 0])
    assert (panel.open[0, 0], panel.high[0, 0], panel.low[0, 0]) == (10, 11, 9)
    assert panel.volume[0, 0] == 500


def test_zero_volume_stays_zero(tmp_path):
    frame = bars({"2024-01-02": (10, 11, 9, 10, 0)})
    panel = load(make_snapshot(tmp_path, {RAW: {"AAA": frame}}))
    assert panel.volume[0, 0] == 0.0
    assert not np.isnan(panel.volume[0, 0])


def test_rows_are_sorted_by_symbol_regardless_of_manifest_order(tmp_path):
    frames = {
        "ZZZ": bars({"2024-01-02": row(30)}),
        "AAA": bars({"2024-01-02": row(10)}),
        "MMM": bars({"2024-01-02": row(20)}),
    }
    panel = load(make_snapshot(tmp_path, {RAW: frames}))
    assert panel.tickers == ("AAA", "MMM", "ZZZ")
    assert panel.open[:, 0].tolist() == [10, 20, 30]


# --- Adjustment modes -----------------------------------------------------


def test_mode_not_in_manifest_raises(tmp_path):
    snap = make_snapshot(tmp_path, {RAW: {"AAA": bars({"2024-01-02": row(10)})}})
    with pytest.raises(AdjustmentModeUnavailableError):
        load(snap, SPLIT)


def test_unknown_mode_string_raises_value_error(tmp_path):
    snap = make_snapshot(tmp_path, {RAW: {"AAA": bars({"2024-01-02": row(10)})}})
    with pytest.raises(ValueError):
        load_panel(snap, "adjusted", CAL)  # type: ignore[arg-type]


def test_mode_string_value_is_accepted(tmp_path):
    snap = make_snapshot(tmp_path, {RAW: {"AAA": bars({"2024-01-02": row(10)})}})
    assert load_panel(snap, "raw", CAL).mode is RAW  # type: ignore[arg-type]


def test_only_requested_mode_files_are_read(tmp_path):
    per_mode = {
        RAW: {"AAA": bars({"2024-01-02": row(10)})},
        SPLIT: {"AAA": bars({"2024-01-02": row(5)})},
    }
    snap = make_snapshot(tmp_path, per_mode)
    raw, split = load(snap, RAW), load(snap, SPLIT)
    assert (raw.mode, raw.open[0, 0]) == (RAW, 10)
    assert (split.mode, split.open[0, 0]) == (SPLIT, 5)


def test_requested_mode_not_merged_with_other_mode(tmp_path):
    # SPLIT has no bar on Jan 3; RAW does. The SPLIT panel must stay NaN there.
    per_mode = {
        RAW: {"AAA": bars({"2024-01-02": row(10), "2024-01-03": row(11)})},
        SPLIT: {"AAA": bars({"2024-01-02": row(5)})},
    }
    snap = make_snapshot(
        tmp_path,
        per_mode,
        coverage=coverage_of({"AAA": per_mode[RAW]["AAA"]}),
        # Quality dates must equal the bars of the loaded mode (SPLIT).
        quality=all_valid({"AAA": per_mode[SPLIT]["AAA"]}),
    )
    panel = load(snap, SPLIT)
    assert panel.open[0, 0] == 5
    assert np.isnan(panel.open[0, 1])


def test_missing_bars_for_requested_mode_raises(tmp_path):
    per_mode = {
        RAW: {"AAA": bars({"2024-01-02": row(10)})},
        SPLIT: {},
    }
    snap = make_snapshot(tmp_path, per_mode, coverage=coverage_of(per_mode[RAW]))
    with pytest.raises(MissingBarsError):
        load(snap, SPLIT)


# --- Bars file format -----------------------------------------------------


def test_missing_column_raises_naming_ticker(tmp_path):
    frame = bars({"2024-01-02": row(10)}).drop(columns=["Close"])
    snap = make_snapshot(
        tmp_path,
        {RAW: {"AAA": frame}},
        coverage=coverage_of({"AAA": bars({"2024-01-02": row(10)})}),
    )
    with pytest.raises(BarsFormatError, match=r"AAA.*Close"):
        load(snap)


def test_non_datetime_index_raises_naming_ticker(tmp_path):
    frame = bars({"2024-01-02": row(10)}).reset_index(drop=True)
    snap = make_snapshot(
        tmp_path,
        {RAW: {"AAA": frame}},
        coverage=coverage_of({"AAA": bars({"2024-01-02": row(10)})}),
    )
    with pytest.raises(BarsFormatError, match=r"AAA.*DatetimeIndex"):
        load(snap)


def test_duplicate_dates_raise_naming_ticker(tmp_path):
    frame = pd.concat([bars({"2024-01-02": row(10)}), bars({"2024-01-02": row(11)})])
    snap = make_snapshot(
        tmp_path,
        {RAW: {"AAA": frame}},
        coverage=coverage_of({"AAA": bars({"2024-01-02": row(10)})}),
    )
    with pytest.raises(BarsFormatError, match=r"AAA.*duplicate"):
        load(snap)


def test_unsorted_index_raises_naming_ticker(tmp_path):
    frame = bars({"2024-01-03": row(11), "2024-01-02": row(10)})
    snap = make_snapshot(
        tmp_path,
        {RAW: {"AAA": frame}},
        coverage=coverage_of({"AAA": frame}),
    )
    with pytest.raises(BarsFormatError, match=r"AAA.*sorted"):
        load(snap)


def test_format_errors_are_panel_load_errors():
    assert issubclass(BarsFormatError, PanelLoadError)


def test_extra_columns_are_ignored(tmp_path):
    frame = bars({"2024-01-02": row(10)}, raw_Close=999.0)
    panel = load(make_snapshot(tmp_path, {RAW: {"AAA": frame}}))
    assert panel.close[0, 0] == 10.5


def test_injected_bar_source_is_used(tmp_path):
    snap = make_snapshot(tmp_path, {RAW: {"AAA": bars({"2024-01-02": row(10)})}})

    class Fake:
        def read(self, snapshot_dir, mode, symbol):
            return bars({"2024-01-02": row(77)})

    assert load(snap, source=Fake()).open[0, 0] == 77


# --- Other ----------------------------------------------------------------


def test_empty_coverage_raises(tmp_path):
    snap = make_snapshot(
        tmp_path, {RAW: {"AAA": bars({"2024-01-02": row(10)})}}, coverage=[]
    )
    with pytest.raises(PanelLoadError, match="coverage is empty"):
        load(snap)


def test_two_loads_are_array_equal(tmp_path):
    frames = {
        "AAA": bars({"2024-01-02": row(10), "2024-01-04": (1, 2, 0.5, np.nan, 0)}),
        "BBB": bars({"2024-01-03": row(20)}),
    }
    snap = make_snapshot(tmp_path, {RAW: frames})
    first, second = load(snap), load(snap)
    assert same(first, second)
    assert (first.snapshot_id, first.snapshot_hash) == (
        second.snapshot_id,
        second.snapshot_hash,
    )


def test_panel_carries_snapshot_id_and_hash_from_manifest(tmp_path):
    snap = make_snapshot(tmp_path, {RAW: {"AAA": bars({"2024-01-02": row(10)})}})
    manifest = json.loads((snap / "manifest.json").read_text())
    panel = load(snap)
    assert panel.snapshot_id == manifest["snapshot_id"]
    assert panel.snapshot_hash == manifest["snapshot_hash"]


def test_arrays_are_float64_with_matching_shape(tmp_path):
    snap = make_snapshot(tmp_path, {RAW: {"AAA": bars({"2024-01-02": row(10)})}})
    panel = load(snap)
    for name in ("open", "high", "low", "close", "volume"):
        arr = getattr(panel, name)
        assert arr.dtype == np.float64
        assert arr.shape == (1, 1)


def test_no_look_ahead_earlier_columns_unchanged_when_bars_appended(tmp_path):
    short = {"AAA": bars({"2024-01-02": row(10), "2024-01-03": row(11)})}
    longer = {
        "AAA": bars(
            {"2024-01-02": row(10), "2024-01-03": row(11), "2024-01-04": row(12)}
        )
    }
    a = load(make_snapshot(tmp_path / "a", {RAW: short}))
    b = load(make_snapshot(tmp_path / "b", {RAW: longer}))
    assert a.dates == (D2, D3) and b.dates == (D2, D3, D4)
    for name in ("open", "high", "low", "close", "volume"):
        assert np.array_equal(getattr(a, name), getattr(b, name)[:, :2], equal_nan=True)


# --- Bar quality mask -----------------------------------------------------


def two_days() -> dict[str, pd.DataFrame]:
    return {"AAA": bars({"2024-01-02": row(10), "2024-01-04": row(11)})}


def test_quality_codes_are_distinct_one_per_status_plus_no_bar():
    codes = [QUALITY_CODES[s] for s in BarQuality] + [NO_BAR]
    assert len(set(codes)) == len(BarQuality) + 1


@pytest.mark.parametrize("status", list(BarQuality))
def test_quality_of_each_status_is_loaded(tmp_path, status):
    frames = two_days()
    quality = {"AAA": status_frame(frames["AAA"].index, [status.value, "valid"])}
    panel = load(make_snapshot(tmp_path, {RAW: frames}, quality=quality))
    assert panel.quality.shape == panel.close.shape
    assert panel.quality[0, 0] == QUALITY_CODES[status]
    assert panel.valid_mask()[0, 0] == (status is BarQuality.VALID)


def test_cell_without_bar_is_no_bar_not_valid(tmp_path):
    panel = load(make_snapshot(tmp_path, {RAW: two_days()}))
    # Sessions Jan 2, 3, 4: Jan 3 has no bar.
    assert panel.quality[0].tolist() == [
        QUALITY_CODES[BarQuality.VALID],
        NO_BAR,
        QUALITY_CODES[BarQuality.VALID],
    ]
    assert panel.valid_mask()[0].tolist() == [True, False, True]


def test_mask_is_same_for_raw_and_split_adjusted(tmp_path):
    frames = two_days()
    quality = {"AAA": status_frame(frames["AAA"].index, ["stale", "invalid"])}
    snap = make_snapshot(tmp_path, {RAW: frames, SPLIT: frames}, quality=quality)
    assert np.array_equal(load(snap, RAW).quality, load(snap, SPLIT).quality)


def test_missing_quality_file_names_symbol(tmp_path):
    snap = make_snapshot(tmp_path, {RAW: two_days()}, quality={})
    (snap / "bar_quality" / "AAA.parquet").unlink()
    with pytest.raises((MissingQualityError, SnapshotError), match="AAA"):
        load(snap)


def test_snapshot_without_quality_dir_fails_no_fallback(tmp_path):
    snap = make_snapshot(tmp_path, {RAW: two_days()}, write_quality=False)
    with pytest.raises(MissingQualityError, match="AAA"):
        load(snap)


def broken(tmp_path, frame) -> Path:
    return make_snapshot(tmp_path, {RAW: two_days()}, quality={"AAA": frame})


def bad_quality_cases():
    idx = pd.DatetimeIndex(["2024-01-02", "2024-01-04"])
    ok = ["valid", "valid"]
    return {
        "dates_differ": status_frame(
            pd.DatetimeIndex(["2024-01-02", "2024-01-05"]), ok
        ),
        "bad_status": status_frame(idx, ["valid", "good"]),
        "tz_aware": status_frame(idx.tz_localize("UTC"), ok),
        "duplicate": status_frame(pd.DatetimeIndex(["2024-01-02"] * 2), ok),
        "unsorted": status_frame(idx[::-1], ok),
        "no_status_column": status_frame(idx, ok).rename(columns={"status": "x"}),
    }


@pytest.mark.parametrize("case", list(bad_quality_cases()))
def test_malformed_quality_file_raises_naming_symbol(tmp_path, case):
    snap = broken(tmp_path, bad_quality_cases()[case])
    with pytest.raises(QualityFormatError, match="AAA"):
        load(snap)


def test_quality_dates_compared_with_bars_of_loaded_mode(tmp_path):
    raw = two_days()
    split = {"AAA": bars({"2024-01-02": row(10), "2024-01-05": row(11)})}
    quality = {"AAA": status_frame(raw["AAA"].index, ["valid", "valid"])}
    snap = make_snapshot(tmp_path, {RAW: raw, SPLIT: split}, quality=quality)
    assert load(snap, RAW).quality[0, 0] == QUALITY_CODES[BarQuality.VALID]
    with pytest.raises(QualityFormatError, match="AAA"):
        load(snap, SPLIT)


def test_injected_quality_source_is_used(tmp_path):
    class Fake:
        def read(self, snapshot_dir, symbol):
            return status_frame(
                pd.DatetimeIndex(["2024-01-02", "2024-01-04"]), ["revised", "stale"]
            )

    snap = make_snapshot(tmp_path, {RAW: two_days()})
    panel = load_panel(snap, RAW, CAL, quality_source=Fake())
    assert panel.quality[0, 0] == QUALITY_CODES[BarQuality.REVISED]

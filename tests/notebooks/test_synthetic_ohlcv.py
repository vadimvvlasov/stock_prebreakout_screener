from datetime import date

import pytest
from _support.synthetic_ohlcv import (
    CSV_MARKER,
    REPO_DATA_DIR,
    Flat,
    Gap,
    Missing,
    SeriesSpec,
    Trend,
    generate,
    spec_from_metadata,
    write_csv,
)

MONDAY = date(2024, 1, 1)


def make(segments, seed=1, start=MONDAY):
    return generate(SeriesSpec(start, seed, tuple(segments)))


MIXED = [
    Trend(10, 0.2, 0.02),
    Gap(0.05),
    Flat(5, 0.01),
    Missing(3),
    Trend(4, -0.1, 0.03),
]


def test_spec_without_seed_or_start_is_rejected():
    with pytest.raises(TypeError):
        SeriesSpec(MONDAY, segments=(Flat(1, 0.0),))  # type: ignore[call-arg]
    with pytest.raises(TypeError):
        SeriesSpec(seed=1, segments=(Flat(1, 0.0),))  # type: ignore[call-arg]


@pytest.mark.parametrize(
    ("start", "first"),
    [
        (date(2024, 1, 6), date(2024, 1, 8)),  # Saturday -> Monday
        (date(2024, 1, 7), date(2024, 1, 8)),  # Sunday -> Monday
        (date(2024, 1, 8), date(2024, 1, 8)),  # Monday stays
    ],
)
def test_start_on_weekend_first_bar_is_next_monday(start, first):
    assert make([Flat(1, 0.01)], start=start).bars[0].date == first


def test_same_description_and_seed_gives_identical_bars():
    assert make(MIXED, seed=7).bars == make(MIXED, seed=7).bars


def test_different_seed_gives_different_closes():
    a = [b.close for b in make(MIXED, seed=1).bars]
    b = [b.close for b in make(MIXED, seed=2).bars]
    assert a != b


def test_appending_segment_does_not_change_earlier_bars():
    short = make(MIXED, seed=3).bars
    longer = make([*MIXED, Gap(-0.02), Trend(6, 0.3, 0.05)], seed=3).bars
    assert longer[: len(short)] == short
    assert len(longer) == len(short) + 6


@pytest.mark.parametrize("seed", range(20))
def test_geometry_holds_for_every_bar(seed):
    bars = make([*MIXED, Gap(-0.5), Trend(30, 1.5, 0.4)], seed=seed).bars
    previous = None
    for bar in bars:
        assert bar.low <= min(bar.open, bar.close)
        assert bar.high >= max(bar.open, bar.close)
        assert bar.low > 0
        assert isinstance(bar.volume, int)
        assert bar.volume >= 0
        assert bar.date.weekday() < 5
        if previous is not None:
            assert bar.date > previous
        previous = bar.date


def test_trend_ends_at_previous_close_times_one_plus_return():
    # Base price is 100; first trend of +20% ends at 120, second of -10% at 108.
    bars = make([Trend(10, 0.2, 0.02), Trend(4, -0.1, 0.03)]).bars
    assert bars[9].close == pytest.approx(120.0, rel=1e-9)
    assert bars[13].close == pytest.approx(108.0, rel=1e-9)


def test_flat_closes_stay_within_volatility_band_of_start_close():
    # Start close is 100 (base price); band is 100 +- 2%.
    bars = make([Flat(50, 0.02)]).bars
    assert len(bars) == 50
    assert all(98.0 - 1e-9 <= b.close <= 102.0 + 1e-9 for b in bars)


@pytest.mark.parametrize("fraction", [0.1, -0.2])
def test_gap_sets_next_open_from_previous_close(fraction):
    bars = make([Trend(3, 0.1, 0.01), Gap(fraction), Flat(2, 0.01)]).bars
    # Previous close is 100 x 1.1 = 110.
    assert bars[3].open == pytest.approx(110.0 * (1 + fraction), rel=1e-9)
    assert bars[3].low <= min(bars[3].open, bars[3].close)
    assert bars[3].high >= max(bars[3].open, bars[3].close)
    assert bars[4].open == bars[3].close


def test_missing_segment_leaves_visible_date_jump_without_bars():
    bars = make([Flat(2, 0.01), Missing(3), Flat(1, 0.01)]).bars
    # Mon, Tue, then Wed/Thu/Fri skipped, next bar is Mon 2024-01-08.
    assert [b.date for b in bars] == [
        date(2024, 1, 1),
        date(2024, 1, 2),
        date(2024, 1, 8),
    ]
    assert bars[2].open == bars[1].close


def test_missing_skips_weekends_when_counting_sessions():
    bars = make([Flat(1, 0.0), Missing(5), Flat(1, 0.0)]).bars
    # Skipped Tue..Mon (5 sessions), next bar is Tue 2024-01-09.
    assert bars[1].date == date(2024, 1, 9)


def test_single_bar_series_is_valid():
    assert len(make([Flat(1, 0.01)]).bars) == 1


def test_only_missing_segment_returns_zero_bars():
    series = make([Missing(4)])
    assert series.bars == ()
    assert series.metadata["synthetic"] is True


def test_synthetic_marker_is_true_and_cannot_be_disabled():
    series = make(MIXED)
    assert series.metadata["synthetic"] is True
    with pytest.raises(TypeError):
        generate(SeriesSpec(MONDAY, 1, (Flat(1, 0.0),)), synthetic=False)  # type: ignore[call-arg]
    with pytest.raises(TypeError):
        series.metadata["synthetic"] = False  # type: ignore[index]


def test_metadata_allows_rebuilding_the_series():
    series = make(MIXED, seed=11, start=date(2024, 3, 2))
    assert series.metadata["seed"] == 11
    assert series.metadata["start"] == date(2024, 3, 2)
    rebuilt = generate(spec_from_metadata(series.metadata))
    assert rebuilt.bars == series.bars


@pytest.mark.parametrize(
    "build",
    [
        lambda: SeriesSpec(MONDAY, 1, ()),
        lambda: Trend(0, 0.1, 0.01),
        lambda: Trend(-1, 0.1, 0.01),
        lambda: Flat(0, 0.01),
        lambda: Flat(-3, 0.01),
        lambda: Missing(0),
        lambda: Missing(-1),
        lambda: Trend(5, 0.1, -0.01),
        lambda: Flat(5, -0.01),
        lambda: Trend(5, -1.0, 0.01),
        lambda: Trend(5, -1.5, 0.01),
        lambda: Gap(-1.0),
        lambda: Gap(-2.0),
        lambda: SeriesSpec(MONDAY, 1, ("trend",)),  # type: ignore[arg-type]
        lambda: SeriesSpec(MONDAY, 1.5, (Flat(1, 0.0),)),  # type: ignore[arg-type]
        lambda: SeriesSpec(MONDAY, "1", (Flat(1, 0.0),)),  # type: ignore[arg-type]
    ],
    ids=[
        "empty-segments",
        "trend-zero-length",
        "trend-negative-length",
        "flat-zero-length",
        "flat-negative-length",
        "missing-zero-length",
        "missing-negative-length",
        "trend-negative-volatility",
        "flat-negative-volatility",
        "trend-return-minus-100",
        "trend-return-below-minus-100",
        "gap-minus-100",
        "gap-below-minus-100",
        "unknown-kind",
        "float-seed",
        "str-seed",
    ],
)
def test_invalid_input_raises_value_error(build):
    with pytest.raises(ValueError):
        build()


def test_write_csv_to_tmp_path_writes_marker_and_bars(tmp_path):
    series = make([Flat(2, 0.01)])
    target = tmp_path / "out.csv"
    write_csv(series, target)
    lines = target.read_text().splitlines()
    assert lines[0] == CSV_MARKER == "# synthetic=True"
    assert lines[1] == "date,open,high,low,close,volume"
    assert len(lines) == 4
    assert lines[2].startswith("2024-01-01,")


def _data_dir_listing():
    """Everything under the repo data dir, or None when it does not exist."""
    if not REPO_DATA_DIR.exists():
        return None
    return sorted(str(p) for p in REPO_DATA_DIR.rglob("*"))


def test_write_csv_refuses_repo_data_dir_and_creates_nothing():
    before = _data_dir_listing()
    with pytest.raises(ValueError):
        write_csv(make([Flat(1, 0.0)]), REPO_DATA_DIR / "sub" / "x.csv")
    assert _data_dir_listing() == before


def test_write_csv_refuses_dotdot_path_into_data():
    before = _data_dir_listing()
    path = REPO_DATA_DIR.parent / "tests" / ".." / "data" / "x.csv"
    with pytest.raises(ValueError):
        write_csv(make([Flat(1, 0.0)]), path)
    assert _data_dir_listing() == before


def test_write_csv_refuses_symlink_into_data(tmp_path):
    before = _data_dir_listing()
    link = tmp_path / "link"
    link.symlink_to(REPO_DATA_DIR)
    with pytest.raises(ValueError):
        write_csv(make([Flat(1, 0.0)]), link / "x.csv")
    assert _data_dir_listing() == before

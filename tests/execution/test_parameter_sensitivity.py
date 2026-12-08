"""Tests for the parameter sensitivity runner (task 62, ADR-030).

Synthetic data (synthetic=True): the fake backtest returns hand-made trades
whose net R depends on the swept parameter ``threshold`` by a fixed table. One
closed trade per grid value (zero closed trades where the table says None), so
``net_r_mean`` at a value is that table entry.

    grid value        1      2      3 (baseline)   4      5
    net R             0.5    1.0    1.0            -0.5   2.0

Neighbour change of net_r_mean (largest absolute difference to the adjacent
points, one neighbour at the ends):

    value 1: |0.5 - 1.0|                      = 0.5
    value 2: max(|1.0-0.5|, |1.0-1.0|)        = 0.5
    value 3: max(|1.0-1.0|, |1.0-(-0.5)|)     = 1.5
    value 4: max(|-0.5-1.0|, |-0.5-2.0|)      = 2.5
    value 5: |2.0 - (-0.5)|                   = 2.5

Summary: metric at baseline 1.0, change at baseline 1.5, largest change 2.5 at
value 4 (first of the tie), range 2.0 - (-0.5) = 2.5, no null points.

With value 2 having no closed trade (null metric):

    series  0.5, None, 1.0, -0.5, 2.0
    value 1: only neighbour is null            -> null
    value 2: own metric null                   -> null
    value 3: neighbours None (skipped), -0.5   -> 1.5
    value 4: 2.5   value 5: 2.5
    range 2.5, one null point
"""

import json
from datetime import UTC, date, datetime

import pandas as pd
import pytest

from screener.domain.enums import PitLabel
from screener.domain.oos_guard import OosHoldoutViolation
from screener.domain.pit import PitLabelSet
from screener.domain.walk_forward import DateRange, Fold, WalkForwardSplit
from screener.execution.parameter_sensitivity import (
    SENSITIVITY_FILE,
    SensitivityInputError,
    SensitivityRunError,
    neighbour_changes,
    render_sensitivity,
    run_sensitivity,
    write_sensitivity,
)
from tests.state_panels import CAL

SYNTHETIC = True
LABELS = PitLabelSet([PitLabel.SURVIVORSHIP_BIASED])
BASELINE = {"threshold": 3, "other": 7.5}
GRID = [1, 2, 3, 4, 5]
NET_R = {1: 0.5, 2: 1.0, 3: 1.0, 4: -0.5, 5: 2.0}
D = date


def make_trades(net_r):
    """One closed trade with the given net R, or one open trade for None."""
    closed = net_r is not None
    return pd.DataFrame(
        {
            "ticker": ["AAA"],
            "signal_date": [D(2024, 4, 1)],
            "entry_status": ["entered"],
            "simulation_status": ["closed" if closed else "open"],
            "entry_date": [D(2024, 4, 2)],
            "exit_date": [D(2024, 4, 4) if closed else None],
            "outcome": ["target" if closed and net_r > 0 else "stop"],
            "net_r": [net_r if closed else None],
            "gross_r": [net_r if closed else None],
            "net_pnl": [net_r if closed else None],
            "net_return": [net_r if closed else None],
        }
    )


class FakeBacktest:
    def __init__(self, table=NET_R, fail_at=None):
        self.table = table
        self.fail_at = fail_at
        self.calls = []

    def __call__(self, data, params):
        self.calls.append((data, dict(params)))
        if params["threshold"] == self.fail_at:
            raise RuntimeError("boom")
        return make_trades(self.table[params["threshold"]])


def sweep(backtest=None, **kw):
    backtest = backtest or FakeBacktest()
    args = {
        "baseline": BASELINE,
        "swept": "threshold",
        "grid": GRID,
        "stability_metric": "net_r_mean",
        "snapshot_id": "snap-1",
        "parameter_set_id": "params-1",
        "pit_labels": LABELS,
    }
    args.update(kw)
    return backtest, run_sensitivity(backtest, CAL, **args)


def changes(result):
    return [p.neighbour_change for p in result.summary.points]


# --- backtest calls ---------------------------------------------------------------


def test_backtest_called_once_per_value_in_grid_order_with_only_swept_changed():
    backtest, _ = sweep()
    assert [p for _, p in backtest.calls] == [
        {"threshold": v, "other": 7.5} for v in GRID
    ]


def test_baseline_mapping_is_not_mutated():
    base = dict(BASELINE)
    sweep(baseline=base)
    assert base == BASELINE


def test_backtest_failure_names_parameter_and_value_and_writes_nothing(tmp_path):
    with pytest.raises(SensitivityRunError, match=r"threshold=4.*boom"):
        sweep(FakeBacktest(fail_at=4))
    assert list(tmp_path.iterdir()) == []


# --- table ------------------------------------------------------------------------


def test_rows_follow_grid_order_and_mark_the_baseline_row():
    _, result = sweep()
    assert [r.value for r in result.rows] == GRID
    assert [r.is_baseline for r in result.rows] == [False, False, True, False, False]


def test_row_values_and_deltas_match_hand_computation():
    _, result = sweep()
    rows = {r.value: r for r in result.rows}
    assert rows[4].values["net_r_mean"] == -0.5
    assert rows[4].values["net_r_median"] == -0.5
    assert rows[4].values["executed"] == 1
    assert rows[4].values["signals"] == 1
    assert rows[4].values["stop_rate"] == 1.0
    assert rows[4].values["reach_2r_share"] == 0.0
    assert rows[4].deltas["net_r_mean"] == -1.5  # -0.5 - 1.0
    assert rows[1].deltas["net_r_mean"] == -0.5  # 0.5 - 1.0
    assert rows[3].deltas["net_r_mean"] == 0.0


def test_null_metric_is_null_with_null_delta_and_row_stays():
    table = {**NET_R, 2: None}
    _, result = sweep(FakeBacktest(table))
    row = result.rows[1]
    assert row.values["net_r_mean"] is None
    assert row.deltas["net_r_mean"] is None
    assert row.values["executed"] == 0
    assert row.values["signals"] == 1
    assert row.deltas["executed"] == -1


# --- stability summary ------------------------------------------------------------


def test_neighbour_changes_match_hand_computation():
    _, result = sweep()
    assert changes(result) == [0.5, 0.5, 1.5, 2.5, 2.5]


def test_summary_numbers_match_hand_computation():
    _, result = sweep()
    s = result.summary
    assert s.metric_at_baseline == 1.0
    assert s.neighbour_change_at_baseline == 1.5
    assert s.max_neighbour_change == 2.5
    assert s.max_neighbour_change_at == 4
    assert s.metric_range == 2.5
    assert s.null_points == 0
    assert [p.executed for p in s.points] == [1] * 5


def test_null_point_is_skipped_as_neighbour_and_counted():
    _, result = sweep(FakeBacktest({**NET_R, 2: None}))
    assert changes(result) == [None, None, 1.5, 2.5, 2.5]
    assert result.summary.metric_range == 2.5
    assert result.summary.null_points == 1
    assert [p.executed for p in result.summary.points] == [1, 0, 1, 1, 1]


def test_flat_metric_gives_all_changes_zero_and_range_zero():
    _, result = sweep(FakeBacktest({v: 1.0 for v in GRID}))
    assert changes(result) == [0.0] * 5
    assert result.summary.max_neighbour_change == 0.0
    assert result.summary.max_neighbour_change_at == 1
    assert result.summary.metric_range == 0.0


def test_metric_null_everywhere_gives_null_summary():
    _, result = sweep(FakeBacktest({v: None for v in GRID}))
    s = result.summary
    assert changes(result) == [None] * 5
    assert s.metric_at_baseline is None
    assert s.neighbour_change_at_baseline is None
    assert s.max_neighbour_change is None
    assert s.max_neighbour_change_at is None
    assert s.metric_range is None
    assert s.null_points == 5


def test_baseline_with_only_null_neighbours_has_null_change():
    # series None, 1.0, None: the middle point has no known neighbour
    assert neighbour_changes([None, 1.0, None]) == [None, None, None]


def test_chosen_metric_decides_the_summary():
    _, result = sweep(stability_metric="signals")
    assert changes(result) == [0.0] * 5  # one signal per run


# --- grid rules -------------------------------------------------------------------


def test_grid_of_exactly_three_values_passes():
    _, result = sweep(grid=[2, 3, 4])
    assert [r.value for r in result.rows] == [2, 3, 4]


@pytest.mark.parametrize(
    ("grid", "match"),
    [
        ([2, 3], "too short"),
        ([], "too short"),
        ([2, 4, 3], "unsorted"),
        ([2, 3, 3, 4], "duplicate"),
        ([2, float("nan"), 3, 4], "NaN"),
        ([2, 3, float("inf")], "infinite"),
        ([2, 3, True], "bool"),
        ([2, 3, "4"], "non-numeric"),
        ([1, 2, 4], "missing from the grid"),
    ],
)
def test_invalid_grid_raises_naming_the_cause_and_runs_no_backtest(grid, match):
    backtest = FakeBacktest()
    with pytest.raises(SensitivityInputError, match=match):
        sweep(backtest, grid=grid)
    assert backtest.calls == []


# --- other input rules ------------------------------------------------------------


@pytest.mark.parametrize(
    ("kw", "match"),
    [
        ({"swept": "nope"}, "unknown swept"),
        ({"baseline": {}}, "empty"),
        ({"baseline": {"threshold": float("nan")}}, "not finite"),
        ({"baseline": {"threshold": float("inf")}}, "not finite"),
        ({"baseline": {"threshold": "3"}}, "not a number"),
        ({"baseline": {"threshold": True}}, "not a number"),
        ({"baseline": {"threshold": 3, "other": None}}, "not a number"),
        ({"stability_metric": "sharpe"}, "unknown stability metric"),
        ({"snapshot_id": ""}, "snapshot_id"),
        ({"snapshot_id": "  "}, "snapshot_id"),
        ({"parameter_set_id": ""}, "parameter_set_id"),
    ],
)
def test_invalid_input_raises_naming_the_cause_and_runs_no_backtest(kw, match):
    backtest = FakeBacktest()
    with pytest.raises(SensitivityInputError, match=match):
        sweep(backtest, **kw)
    assert backtest.calls == []


# --- output file ------------------------------------------------------------------


def test_same_inputs_give_byte_identical_file(tmp_path):
    _, a = sweep()
    _, b = sweep()
    pa = write_sensitivity(a, tmp_path / "a")
    pb = write_sensitivity(b, tmp_path / "b")
    assert pa.name == SENSITIVITY_FILE
    assert pa.read_bytes() == pb.read_bytes()
    assert [p.name for p in (tmp_path / "a").iterdir()] == [SENSITIVITY_FILE]


def test_file_holds_ids_labels_inputs_rows_summary_and_note(tmp_path):
    _, result = sweep()
    text = write_sensitivity(result, tmp_path).read_text(encoding="utf-8")
    assert text.endswith("}\n")
    assert text.startswith('{\n  "baseline"')  # sorted keys, indent 2
    doc = json.loads(text)
    assert doc["snapshot_id"] == "snap-1"
    assert doc["parameter_set_id"] == "params-1"
    assert doc["pit_labels"] == ["SURVIVORSHIP_BIASED"]
    assert doc["swept"] == "threshold"
    assert doc["baseline"] == BASELINE
    assert doc["grid"] == GRID
    assert doc["stability_metric"] == "net_r_mean"
    assert len(doc["rows"]) == 5
    assert doc["rows"][2]["is_baseline"] is True
    assert doc["summary"]["max_neighbour_change_at"] == 4
    assert "noise" in doc["note"]
    assert "executed" in doc["summary"]["points"][0]


def test_file_has_null_not_nan_and_no_verdict_words():
    _, result = sweep(FakeBacktest({v: None for v in GRID}))
    text = render_sensitivity(result)
    assert "NaN" not in text
    assert json.loads(text)["rows"][0]["values"]["net_r_mean"] is None
    for word in ("stable", "robust", "pass", "fail"):
        assert word not in text.lower()


# --- OOS guard --------------------------------------------------------------------

SPLIT = WalkForwardSplit(
    folds=(
        Fold(DateRange(D(2020, 1, 1), D(2020, 12, 31)), DateRange(D(2021, 1, 1), D(2021, 3, 31))),
        Fold(DateRange(D(2020, 1, 1), D(2021, 3, 31)), DateRange(D(2021, 4, 1), D(2021, 6, 30))),
    ),
    oos=DateRange(D(2021, 7, 1), D(2021, 12, 31)),
)  # fmt: skip


def clock():
    return datetime(2026, 1, 1, tzinfo=UTC)


def test_without_split_backtest_gets_none():
    backtest, result = sweep()
    assert [d for d, _ in backtest.calls] == [None] * 5
    assert result.data_range is None


def test_split_reads_in_sample_once_and_no_final_evaluation_is_logged():
    reads, audit = [], []
    backtest, result = sweep(
        split=SPLIT,
        reader=lambda rng: reads.append(rng) or "data",
        audit_sink=audit.append,
        clock=clock,
    )
    assert reads == [DateRange(D(2020, 1, 1), D(2021, 6, 30))]
    assert not reads[0].overlaps(SPLIT.oos)
    assert [d for d, _ in backtest.calls] == ["data"] * 5
    assert audit == []
    assert not any(a.final_evaluation for a in audit)
    assert result.data_range == reads[0]


def test_split_reaching_into_oos_is_refused_and_logged():
    bad = WalkForwardSplit(
        folds=(Fold(DateRange(D(2020, 1, 1), D(2020, 12, 31)), DateRange(D(2021, 1, 1), D(2021, 7, 1))),),
        oos=DateRange(D(2021, 7, 1), D(2021, 12, 31)),
    )  # fmt: skip
    reads, audit = [], []
    backtest = FakeBacktest()
    with pytest.raises(OosHoldoutViolation):
        sweep(
            backtest,
            split=bad,
            reader=reads.append,
            audit_sink=audit.append,
            clock=clock,
        )
    assert reads == []
    assert backtest.calls == []
    assert [a.final_evaluation for a in audit] == [False]


def test_split_without_reader_raises():
    with pytest.raises(SensitivityInputError, match="reader"):
        sweep(split=SPLIT)

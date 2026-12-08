"""Tests for the feature group ablation runner (task 61, ADR-029).

Synthetic data (synthetic=True): panels from ``tests/state_panels.py`` (see
``test_backtest_runner.py``): AAA breaks out and is confirmed on Fri 07-19 with
resistance 104 and trades to a stop. Entry 106, stop 101.5, risk 4.5, exit at
the open 101; net R = -5.207 / 4.5 (slippage 10 bps).

The window-selection fake below offers AAA two windows:

    window A: resistance 104 (AAA breaks it, one signal, one stop trade)
    window B: resistance 110 (closes never exceed 108, no signal)

Group fractions (share of the group maximum) of each window, chosen by hand:

    group                 A     B
    relative_strength     0     1
    base_structure        1     0.2
    volume_behaviour      1     0
    (other groups)        0     0

With ``DEFAULT_WEIGHTS`` (30, 25, 15, 15, 10, 5) the totals are
A = 25 + 15 = 40 and B = 30 + 0.2 * 25 = 35, so the baseline chooses A.

    ablated group         A             B              chosen
    relative_strength     40            5              A (same as baseline)
    base_structure        15            30             B (no signal)
    volume_behaviour      25            35             B (no signal)
    price_position        40            35             A
    volatility_pullback   40            35             A
    resilience            40            35             A
"""

import json
from datetime import UTC, date, datetime

import pytest

from screener.domain.enums import PitLabel
from screener.domain.oos_guard import OosHoldoutViolation
from screener.domain.pit import PitLabelSet
from screener.domain.walk_forward import DateRange, Fold, WalkForwardSplit
from screener.execution.backtest_metrics import compute_backtest_metrics, read_trades
from screener.execution.backtest_runner import run_backtest
from screener.execution.feature_ablation import (
    ABLATION_FILE,
    METRICS,
    AblationInputError,
    ablated_weights,
    render_ablation,
    run_ablation,
    write_ablation,
)
from screener.features.score import (
    BASE_STRUCTURE,
    DEFAULT_WEIGHTS,
    GROUPS,
    PRICE_POSITION,
    RELATIVE_STRENGTH,
    RESILIENCE,
    VOLATILITY,
    VOLUME,
)
from screener.filters.mandatory_panel import ScoredWeekSource
from tests.execution.test_backtest_runner import IDS, VOLUMES, closes_entered
from tests.features.test_base_freeze_panel import SCORED_WINDOW, daily_2023, resolver
from tests.features.test_base_freeze_panel import cut as cut_2023
from tests.state_panels import (
    CAL,
    FakeWeekSource,
    RecordingCorrections,
    RecordingOutperformance,
    flat_closes,
    panels,
    passing_checks,
)

SYNTHETIC = True
LABELS = PitLabelSet([PitLabel.SURVIVORSHIP_BIASED])
FRACTIONS = {
    "A": {BASE_STRUCTURE: 1.0, VOLUME: 1.0},
    "B": {RELATIVE_STRENGTH: 1.0, BASE_STRUCTURE: 0.2},
}
SNAPSHOTS = {"A": (104.0, 105.0, 80.0, 10), "B": (110.0, 111.0, 80.0, 10)}
HAND_R = -5.207 / 4.5


def chosen_window(weights):
    totals = {
        w: sum(weights[g] * f for g, f in fr.items()) for w, fr in FRACTIONS.items()
    }
    return max(totals, key=totals.get)  # ties: first, A


class SelectionBacktest:
    """Backtest closure: weight-dependent window, real ``run_backtest``."""

    def __init__(self, tmp_path):
        self.tmp_path = tmp_path
        self.calls = []

    def __call__(self, data, weights, cache):
        window = chosen_window(weights)
        weekly, daily = panels(
            {"AAA": closes_entered(), "BBB": flat_closes()}, volumes=VOLUMES
        )
        source = FakeWeekSource(
            weekly.tickers,
            snap=lambda t, on: SNAPSHOTS[window],
            checks=lambda t, on: passing_checks(SNAPSHOTS[window][0]),
        )
        out = self.tmp_path / f"run{len(self.calls)}"
        self.calls.append((dict(weights), window))
        path = run_backtest(
            weekly,
            daily,
            source,
            out,
            outperformance=cache.outperformance(RecordingOutperformance()),
            corrections=cache.corrections(RecordingCorrections()),
            weights=weights,
            **IDS,
        )
        return read_trades(path)


def ablation(tmp_path, **kw):
    backtest = SelectionBacktest(tmp_path)
    result = run_ablation(
        backtest,
        CAL,
        snapshot_id="snap-1",
        parameter_set_id="params-1",
        pit_labels=LABELS,
        **kw,
    )
    return backtest, result


def rows_by_name(result):
    return {r.name: r for r in result.rows}


# --- table shape and weights ----------------------------------------------------


def test_table_has_baseline_then_six_groups_in_fixed_order(tmp_path):
    _, result = ablation(tmp_path)
    assert [r.name for r in result.rows] == [
        "baseline",
        "relative_strength",
        "base_structure",
        "price_position",
        "volume_behaviour",
        "volatility_pullback",
        "resilience",
    ]


def test_each_ablated_row_zeroes_only_its_group_without_renormalizing(tmp_path):
    backtest, result = ablation(tmp_path)
    for row in result.rows[1:]:
        expected = dict(DEFAULT_WEIGHTS) | {row.name: 0.0}
        assert dict(row.weights) == expected
    assert backtest.calls[0][0] == dict(DEFAULT_WEIGHTS)


def test_backtest_gets_the_same_weights_the_row_reports(tmp_path):
    backtest, result = ablation(tmp_path)
    assert [c[0] for c in backtest.calls] == [dict(r.weights) for r in result.rows]


def test_ablated_weights_leaves_baseline_mapping_untouched():
    before = dict(DEFAULT_WEIGHTS)
    ablated_weights(DEFAULT_WEIGHTS, VOLUME)
    assert dict(DEFAULT_WEIGHTS) == before


# --- synthetic hand-computed deltas ---------------------------------------------


def test_baseline_values_match_hand_computation(tmp_path):
    _, result = ablation(tmp_path)
    v = rows_by_name(result)["baseline"].values
    assert v["signals"] == 1 and v["executed"] == 1
    assert v["stop_rate"] == 1.0
    assert v["reach_2r_share"] == 0.0 and v["time_exit_rate"] == 0.0
    assert v["net_r_mean"] == pytest.approx(HAND_R)
    assert v["net_r_median"] == pytest.approx(HAND_R)
    assert v["max_drawdown_r"] == pytest.approx(-HAND_R)  # one loss from peak 0


@pytest.mark.parametrize("group", [BASE_STRUCTURE, VOLUME])
def test_group_that_changes_the_window_removes_the_trade_and_nulls_stats(
    tmp_path, group
):
    # Zeroing the group flips the choice to window B: no signal at all.
    _, result = ablation(tmp_path)
    row = rows_by_name(result)[group]
    assert row.values["signals"] == 0 and row.values["executed"] == 0
    assert row.deltas["signals"] == -1 and row.deltas["executed"] == -1
    for metric in METRICS[2:]:
        assert row.values[metric] is None  # never 0 or NaN
        assert row.deltas[metric] is None


@pytest.mark.parametrize(
    "group", [RELATIVE_STRENGTH, PRICE_POSITION, VOLATILITY, RESILIENCE]
)
def test_group_that_does_not_change_the_window_has_delta_zero_and_stays_listed(
    tmp_path, group
):
    _, result = ablation(tmp_path)
    row = rows_by_name(result)[group]
    assert row.deltas == {m: 0 for m in METRICS}
    assert row.values["executed"] == 1


def test_changed_window_is_the_one_the_hand_table_predicts(tmp_path):
    backtest, _ = ablation(tmp_path)
    assert [c[1] for c in backtest.calls] == ["A", "A", "B", "A", "B", "A", "A"]


# --- baseline equals a normal backtest ------------------------------------------


def test_baseline_row_equals_metrics_of_default_run_backtest(tmp_path):
    weekly, daily = panels(
        {"AAA": closes_entered(), "BBB": flat_closes()}, volumes=VOLUMES
    )
    path = run_backtest(
        weekly,
        daily,
        FakeWeekSource(weekly.tickers),
        tmp_path / "plain",
        outperformance=RecordingOutperformance(),
        corrections=RecordingCorrections(),
        **IDS,
    )
    plain = compute_backtest_metrics(read_trades(path), CAL)
    _, result = ablation(tmp_path / "abl")
    v = rows_by_name(result)["baseline"].values
    assert v["signals"] == plain.counts["signals"]
    assert v["executed"] == plain.counts["executed"]
    assert v["net_r_mean"] == plain.r_stats["net_r_mean"]
    assert v["net_r_median"] == plain.r_stats["net_r_median"]
    assert v["max_drawdown_r"] == plain.drawdown_exposure["max_drawdown_r"]
    assert v["stop_rate"] == plain.rates["stop_rate"]


# --- feature reuse --------------------------------------------------------------


class Counting:
    def __init__(self, inner=None):
        self.inner = inner
        self.calls = 0

    def get(self, ticker, on):
        self.calls += 1

    def resolve(self, ticker, on):
        self.calls += 1
        return self.inner.resolve(ticker, on)


def real_stack_calls(tmp_path, groups):
    weekly, daily = cut_2023(daily_2023(), date(2023, 7, 14))
    out, corr, res = Counting(), Counting(), Counting(resolver())
    runs = []

    def backtest(data, weights, cache):
        o, c = cache.outperformance(out), cache.corrections(corr)
        source = ScoredWeekSource(
            weekly,
            daily,
            res,
            outperformance=o,
            corrections=c,
            weights=weights,
            inputs_cache=cache.inputs,
            **SCORED_WINDOW,
        )
        runs.append(weights)
        path = run_backtest(
            weekly,
            daily,
            source,
            tmp_path / f"r{len(runs)}",
            outperformance=o,
            corrections=c,
            weights=weights,
            **IDS,
        )
        return read_trades(path)

    run_ablation(
        backtest,
        CAL,
        snapshot_id="s",
        parameter_set_id="p",
        pit_labels=LABELS,
        groups=groups,
    )
    return out.calls, corr.calls, res.calls


def test_feature_sources_are_called_as_often_for_seven_runs_as_for_one(tmp_path):
    one = real_stack_calls(tmp_path / "one", groups=())
    seven = real_stack_calls(tmp_path / "seven", groups=GROUPS)
    assert one[0] > 0 and one[1] > 0 and one[2] > 0  # the sources are really used
    assert seven == one


# --- invalid input --------------------------------------------------------------


@pytest.mark.parametrize(
    ("weights", "match"),
    [
        (DEFAULT_WEIGHTS | {"bogus": 1.0}, "unknown group"),
        ({k: v for k, v in DEFAULT_WEIGHTS.items() if k != VOLUME}, "missing group"),
        (DEFAULT_WEIGHTS | {VOLUME: -1.0}, "volume_behaviour.*>= 0"),
        (DEFAULT_WEIGHTS | {VOLUME: float("nan")}, "volume_behaviour.*finite"),
        (DEFAULT_WEIGHTS | {VOLUME: float("inf")}, "volume_behaviour.*finite"),
        (DEFAULT_WEIGHTS | {VOLUME: "15"}, "not a number"),
        ({g: 0.0 for g in GROUPS}, "all weights are zero"),
    ],
)
def test_invalid_baseline_weights_raise_naming_the_cause(tmp_path, weights, match):
    with pytest.raises(AblationInputError, match=match):
        ablation(tmp_path, baseline_weights=weights)


def test_unknown_group_name_raises(tmp_path):
    with pytest.raises(AblationInputError, match="unknown group.*bogus"):
        ablation(tmp_path, groups=("bogus",))


def test_ablating_the_only_weighted_group_raises_all_zero(tmp_path):
    only = {g: 0.0 for g in GROUPS} | {VOLUME: 10.0}
    with pytest.raises(AblationInputError, match="all weights are zero"):
        ablation(tmp_path, baseline_weights=only, groups=(VOLUME,))


def test_invalid_input_runs_no_backtest(tmp_path):
    with pytest.raises(AblationInputError):
        ablation(tmp_path, groups=("bogus",))
    assert not list(tmp_path.iterdir())


# --- output ---------------------------------------------------------------------


def test_same_inputs_give_byte_identical_table_file(tmp_path):
    _, a = ablation(tmp_path / "a")
    _, b = ablation(tmp_path / "b")
    pa_, pb = write_ablation(a, tmp_path / "oa"), write_ablation(b, tmp_path / "ob")
    assert pa_.name == ABLATION_FILE
    assert pa_.read_bytes() == pb.read_bytes()


def test_table_records_ids_groups_pit_labels_and_the_score_note(tmp_path):
    _, result = ablation(tmp_path)
    doc = json.loads(render_ablation(result))
    assert doc["snapshot_id"] == "snap-1"
    assert doc["parameter_set_id"] == "params-1"
    assert doc["ablated_groups"] == list(GROUPS)
    assert doc["pit_labels"] == ["SURVIVORSHIP_BIASED"]
    assert "does not gate trades" in doc["note"]
    assert "does not mean the group is useless" in doc["note"]
    base = doc["rows"][0]
    assert base["name"] == "baseline"
    assert base["deltas"]["signals"] == 0


def test_null_metrics_are_json_null_not_nan(tmp_path):
    _, result = ablation(tmp_path)
    text = render_ablation(result)
    assert "NaN" not in text
    row = next(r for r in json.loads(text)["rows"] if r["name"] == VOLUME)
    assert row["values"]["net_r_mean"] is None


def test_subset_of_groups_keeps_fixed_order(tmp_path):
    _, result = ablation(tmp_path, groups=(VOLUME, RELATIVE_STRENGTH))
    assert [r.name for r in result.rows] == [
        "baseline",
        RELATIVE_STRENGTH,
        VOLUME,
    ]
    assert result.ablated_groups == (RELATIVE_STRENGTH, VOLUME)


# --- OOS guard ------------------------------------------------------------------

D = date
SPLIT = WalkForwardSplit(
    folds=(
        Fold(DateRange(D(2020, 1, 1), D(2020, 12, 31)), DateRange(D(2021, 1, 1), D(2021, 3, 31))),
        Fold(DateRange(D(2020, 1, 1), D(2021, 3, 31)), DateRange(D(2021, 4, 1), D(2021, 6, 30))),
    ),
    oos=DateRange(D(2021, 7, 1), D(2021, 12, 31)),
)  # fmt: skip


def clock():
    return datetime(2026, 1, 1, tzinfo=UTC)


def test_split_reads_only_the_in_sample_range_once_and_hands_data_to_backtest(
    tmp_path,
):
    reads, audit = [], []
    seen = []
    inner = SelectionBacktest(tmp_path)

    def backtest(data, weights, cache):
        seen.append(data)
        return inner(data, weights, cache)

    result = run_ablation(
        backtest,
        CAL,
        snapshot_id="s",
        parameter_set_id="p",
        pit_labels=LABELS,
        split=SPLIT,
        reader=lambda rng: reads.append(rng) or "data",
        audit_sink=audit.append,
        clock=clock,
    )
    assert reads == [DateRange(D(2020, 1, 1), D(2021, 6, 30))]
    assert not reads[0].overlaps(SPLIT.oos)
    assert seen == ["data"] * 7
    assert audit == []  # no OOS access, so nothing to log
    assert result.data_range == reads[0]


def test_split_whose_folds_reach_into_oos_is_refused_and_logged(tmp_path):
    bad = WalkForwardSplit(
        folds=(Fold(DateRange(D(2020, 1, 1), D(2020, 12, 31)), DateRange(D(2021, 1, 1), D(2021, 7, 1))),),
        oos=DateRange(D(2021, 7, 1), D(2021, 12, 31)),
    )  # fmt: skip
    audit, reads = [], []
    with pytest.raises(OosHoldoutViolation):
        run_ablation(
            SelectionBacktest(tmp_path),
            CAL,
            snapshot_id="s",
            parameter_set_id="p",
            pit_labels=LABELS,
            split=bad,
            reader=reads.append,
            audit_sink=audit.append,
            clock=clock,
        )
    assert reads == []
    assert [a.final_evaluation for a in audit] == [False]


def test_split_without_reader_raises(tmp_path):
    with pytest.raises(AblationInputError, match="reader"):
        ablation(tmp_path, split=SPLIT)

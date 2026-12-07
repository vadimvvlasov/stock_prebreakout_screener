# ADR-016: Screener candidate API schema

## Context

The frontend is built in a separate repository
(`vadimvvlasov/breakout-stock-screener`, Lovable) against a mock services
layer. A review on 2026-12-07 found that it invented its own types: states
`pre-breakout` / `rejected`, a mandatory check list that is not the nine of
spec section 12, a score that ignores ADR-015, distance to resistance clipped
at 0 (ADR-009 keeps it negative), page-number pagination, overlays as array
indexes, and a hard-coded "Not PIT" label. Its mock computes the screen in the
browser (`src/lib/screener/analyze.ts`).

The draft API (`api.md` v1.0-draft, to replace `docs/api.md` in #155) fixes
the endpoints (`/api/v1`, `screener-runs`, cursor pagination, provenance,
RFC 9457 errors) but not the fields of a run summary, a candidate, or an
overlay. The frontend needs those fields now, before tasks #45-#47 and #68
exist. Without a schema each side keeps guessing.

## Decision

The frontend's mock and the backend's Pydantic models both follow the shapes
below. The OpenAPI export of #65/#68 must reproduce them; any change is made
here first. Additive optional fields are non-breaking (draft api.md 4.2).

### General rules

- JSON fields are `snake_case`, enum values lower `snake_case` (draft 4.4).
- Every unitless number has one of three kinds, fixed per field below. The
  UI formats by kind; it never guesses from the name. The OpenAPI export
  (#65/#68) repeats the kind and unit in each field's `description`.
  (Draft api.md proposes a `_pct` suffix and percent numbers; #155 must use
  this table instead.)

  | Kind | Meaning | Fields | UI shows |
  |---|---|---|---|
  | fraction | decimal share, `0.25` = 25% | `base_depth`, `depth`, `position`, `distance_to_resistance`, `positive_share`, `decreasing_share`, `declining_share`, `depths[]`, `return_6m`, `return_12m`, `margin_6m`, `margin_12m`, `rs_distance_from_high`, `atr_pct_first_third`, `atr_pct_last_third`, `benchmark_drawdown`, `stock_drawdown` | percent, `25.0%` |
  | multiple | ratio of two like quantities, `1.4` = 1.4 times | `up_down_ratio`, `volatility.ratio`, `mean_pullback_rel` | `×1.40` |
  | slope | rate with a unit | `rs_slope` (log of the RS ratio per week), `slope_atr` (weekly ATR per week) | number with its unit |

  Score points and weights are plain points out of 100. A new unitless field
  is added to this table in the same change that adds it.
- Prices are in the instrument's currency, unformatted numbers.
- Unknown values are `null`, never `0`. A field in the schema is never omitted.
- Session dates are `YYYY-MM-DD` (exchange-local), instants are UTC `...Z`.
- An overlay or a point in time is a date, never an array index.
- `instrument_id` is the identity, `ticker` is display only. Until the
  instrument ID ADR (#156) lands, `instrument_id` equals the ticker string.
  It is an opaque string: clients use it only in URLs and requests, never
  parse it and never display it; they display `ticker`. #156 can then change
  its format without a client change.

### Enums

| Enum | Values |
|---|---|
| `candidate_state` | `pre_breakout`, `breakout_watch`, `confirmed_breakout`, `not_candidate` |
| `check_status` | `passed`, `failed`, `unknown`, `not_applicable` |
| `group_status` | `scored`, `no_input`, `redistributed` |
| `benchmark_role` | `spy`, `sector`, `industry` |
| `benchmark_status` | `ok`, `unavailable`, `invalid`, `insufficient` |
| `adjustment_mode` | `provider_native`, `split_adjusted`, `split_and_dividend_adjusted` |
| `data_kind` | `market`, `synthetic` |

- `not_candidate` is an explicit value, not `null`: it is a known outcome. The
  domain `CandidateState` has no such member; the API maps "mandatory checks
  not passed" to it. UI labels: "Pre-breakout", "Breakout watch",
  "Confirmed breakout", "Not a candidate". There is no "rejected".
- `check_status`: `unknown` means the input was missing or invalid and counts
  as a failure (#45: any unknown input fails). `not_applicable` is used only
  for check 9 when no correction was testable (ADR-012).
- `adjustment_mode` uses the API values from the backend plan; the domain
  `raw` maps to `provider_native`.

### Mandatory checks

Always exactly nine items, in this order, with these ids:

| # | `id` | Rule (source) |
|---|---|---|
| 1 | `price_liquidity` | close > $5, 20-day average dollar volume >= $10M (spec 3) |
| 2 | `prior_impulse` | rising swing highs and lows, close above a rising 30-week MA; no minimum gain (spec 6, ADR-004) |
| 3 | `base_window` | 13-52 weeks, depth <= 25% (spec 7.2) |
| 4 | `resistance` | >= 2 touches within 1 ATR (spec 7.3, ADR-005) |
| 5 | `rising_lows` | >= 3 swing lows, >= 60% rising, slope >= 0 (spec 7.4, ADR-006) |
| 6 | `price_position` | position >= 0.75 of the base range (spec 9) |
| 7 | `outperformance` | stock beats SPY and sector over 6M and 12M (spec 8.2, ADR-007) |
| 8 | `rs_line` | RS line distance <= 10%, slope >= 0, SPY and sector (spec 8.3, ADR-008) |
| 9 | `correction_resilience` | conditional, ADR-012 |

```json
{ "id": "rising_lows", "name": "Rising lows", "status": "failed",
  "reason": "4 swing lows, 50% rising (needs >= 60%)" }
```

`reason` is display text produced by the backend; the UI shows it as is and
never derives a status from it. `mandatory_passed` is true only when every
check is `passed` or `not_applicable`.

### Run summary: `GET /screener-runs/{run_id}`

```json
{
  "run_id": "…", "job_id": "…", "status": "succeeded",
  "as_of_date": "2026-12-04", "data_through": "2026-12-04",
  "created_at": "2026-12-05T02:00:00Z",
  "provenance": { "…": "see Provenance" },
  "counts_by_state": { "pre_breakout": 12, "breakout_watch": 3,
                       "confirmed_breakout": 0, "not_candidate": 2841 },
  "evaluated": 2856,
  "facets": { "sectors": [ { "key": "information_technology",
                             "label": "Information Technology", "count": 4 } ] }
}
```

Counts and facets come from the stored run, so the UI never needs a total from
the paginated list. The latest finished run is
`GET /screener-runs?status=succeeded&limit=1`.

### Candidate list: `GET /screener-runs/{run_id}/candidates`

- Envelope (draft 8.4): `{ "items": [...], "page": { "limit", "next_cursor",
  "has_more" } }`. Cursor pagination, no page numbers and no exact total. The
  UI keeps its own stack of cursors for "previous".
- Filters: `state` (repeatable, default `pre_breakout` + `breakout_watch`),
  `q` (ticker or name prefix), `sector`, `min_score`. More filters only after
  their metric has a decision record (draft 8.3).
- `sort_by` allowlist: `score`, `ticker`, `distance_to_resistance`,
  `base_weeks`, `base_depth`, `position`, `dollar_volume_20d`. `sort_order`
  `asc` / `desc`. Tie-break `instrument_id` ascending.
- Every evaluated instrument is stored; `not_candidate` rows are shown only
  when the filter asks for them.

Item:

```json
{
  "candidate_id": "…", "instrument_id": "NVDA", "ticker": "NVDA",
  "name": "NVIDIA Corp", "exchange": "NASDAQ",
  "sector": "Information Technology", "industry": "Semiconductors",
  "state": "pre_breakout", "mandatory_passed": true,
  "failed_check_ids": [],
  "score_total": 78.4,
  "close": 150.57, "close_date": "2026-12-04", "dollar_volume_20d": 3.1e10,
  "base_weeks": 21, "base_depth": 0.18, "resistance": 158.2,
  "distance_to_resistance": 0.048, "position": 0.86
}
```

### Candidate detail: `GET /screener-runs/{run_id}/candidates/{candidate_id}`

All list fields, plus:

```json
{
  "checks": [ "nine items, see Mandatory checks" ],
  "score": {
    "total": 78.4,
    "industry_absent": true,
    "groups": [
      { "key": "relative_strength", "label": "Relative strength",
        "nominal_weight": 30, "effective_weight": 31.58,
        "points": 24.1, "status": "scored" },
      { "key": "resilience", "label": "Resilience in corrections",
        "nominal_weight": 5, "effective_weight": 0,
        "points": 0, "status": "redistributed" }
    ]
  },
  "base": { "start_date": "2026-07-10", "end_date": "2026-12-04",
            "weeks": 21, "depth": 0.18, "resistance": 158.2,
            "resistance_touches": 3, "lowest_low": 129.7,
            "frozen": false },
  "rising_lows": { "n_lows": 4, "positive_share": 0.75, "slope_atr": 0.12 },
  "price_position": { "position": 0.86, "distance_to_resistance": 0.048,
                      "near_resistance": true, "above_resistance": false },
  "volatility": { "atr_pct_first_third": 0.061, "atr_pct_last_third": 0.044,
                  "ratio": 0.72, "contracted": true },
  "pullbacks": { "n_pullbacks": 3, "decreasing_share": 1.0,
                 "depths": [0.14, 0.09, 0.05] },
  "volume": { "up_down_ratio": 1.4, "declining_share": 0.67,
              "mean_pullback_rel": 0.85, "both_confirmed": true },
  "relative_strength": [
    { "role": "spy", "ticker": "SPY", "status": "ok", "mandatory": true,
      "return_6m": 0.31, "return_12m": 0.55,
      "margin_6m": 0.22, "margin_12m": 0.41,
      "rs_distance_from_high": 0.03, "rs_slope": 0.004, "passed": true },
    { "role": "industry", "ticker": null, "status": "unavailable",
      "mandatory": false, "return_6m": null, "return_12m": null,
      "margin_6m": null, "margin_12m": null,
      "rs_distance_from_high": null, "rs_slope": null, "passed": null }
  ],
  "corrections": {
    "testable": true, "passed": true,
    "benchmarks": [
      { "role": "spy", "ticker": "SPY", "status": "tested",
        "corrections": [ { "peak_date": "2026-03-06", "trough_date": "2026-04-10",
                           "status": "tested", "benchmark_drawdown": 0.11,
                           "stock_drawdown": 0.07, "passed": true } ] }
    ]
  },
  "provenance": { "…": "see Provenance" }
}
```

- `score.groups` always has the six ADR-015 keys in this order:
  `relative_strength`, `base_structure`, `price_position`,
  `volume_behaviour`, `volatility_pullback`, `resilience`. Points sum to
  `total`. The UI must not present the score as a probability.
- `relative_strength` always has the three roles. An industry ETF that is not
  mapped is `status: unavailable`, `ticker: null`; the UI shows
  "Industry ETF: none mapped".
- `base.frozen` follows ADR-014.

### Overlays: `GET /screener-runs/{run_id}/candidates/{candidate_id}/overlays`

```json
{
  "snapshot_id": "…", "timeframe": "1w",
  "base": { "start_date": "2026-07-10", "end_date": "2026-12-04",
            "resistance": 158.2, "lowest_low": 129.7 },
  "resistance_touches": [ { "date": "2026-08-14", "price": 157.9 } ],
  "swing_points": [ { "kind": "high", "price": 157.9,
                      "extreme_date": "2026-08-14",
                      "confirmed_date": "2026-08-28" } ]
}
```

A swing point is drawn only from its `confirmed_date` in any replay view.
Bars come from `GET /instruments/{instrument_id}/bars` with the same
`snapshot_id` (#158); daily bars are real daily bars, never split out of
weekly ones.

### Provenance and data status

Embedded in the run summary and in each detail:

```json
{
  "snapshot_id": "…", "provider_id": "yfinance",
  "rule_version": "…", "algorithm_commit": "…",
  "as_of_date": "2026-12-04", "data_through": "2026-12-04",
  "adjustment_mode": "split_adjusted",
  "data_kind": "market", "synthetic": false,
  "pit": { "labels": ["SURVIVORSHIP_BIASED", "GICS_HISTORICAL_UNAVAILABLE"],
           "limitations": ["Current universe only"] }
}
```

`pit.labels` are the domain `PitLabel` values. The UI renders them from data;
nothing about PIT is hard-coded. `GET /data/status` (#158) returns the same
provenance block for the latest snapshot plus `latest_ingestion_at`,
`universe_size`, `bar_quality_counts` (keys of `BarQuality`), `benchmarks`
(`ticker`, `available`, `weeks`) and `warnings`.

## Alternatives

- Let the frontend keep its own types and adapt later: every rename is a
  breaking change on both sides, and the mock keeps teaching wrong rules.
- Generate the schema only from the backend's Pydantic models (#65/#68): those
  tasks are far down the backlog, and the frontend is being built now.
- `state: null` for "not a candidate": `null` means unknown in this API, and
  "did not pass" is known.
- Page-number pagination with a total: contradicts draft api.md 8.1/8.4 and
  forces a count over a large result set.
- Percent numbers (`25.0`): two conventions in one payload; fractions match
  every feature in `src/screener/features`.
- One rule "every ratio is a fraction shown as percent": shows an
  up/down volume ratio of 1.4 as 140% and a volatility ratio of 0.72 as a
  72% value, which reads as a share. Hence the three kinds.
- A provisional `exchange:ticker` instrument id: guesses #156.

## Consequences

The frontend can replace its computed mock with static fixtures in these
shapes and drop its screening code. #45, #46, #65, #68 and #158 get a fixed
target and a contract test. Check reasons, labels and facet keys are produced
by the backend, so the UI has no strategy text to keep in sync. Fields that
depend on open questions (Q13-Q15, backtests) are not here; the backtest and
trade schemas need their own record. Notebook code in `notebooks/_support/`
is not a source for this schema.

## Status

accepted (2026-12-07)

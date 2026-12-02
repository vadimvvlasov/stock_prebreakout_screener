"""Analyse the saved yfinance fetches and print/save the findings table.

Usage: uv run python spikes/analyze_sample.py
Reads data/spikes/<T>.first.csv (+ .refetch.csv if present), computes per ticker:
first/last date, missing sessions vs the hand-built NYSE calendar, NaN and
zero-volume bars, split events vs known ratios, Close vs Adj Close, dividends,
split-adjustment of Close, and number of bars changed between first fetch and
re-fetch (with the delay). Writes data/spikes/findings.json and findings.md.
"""

from __future__ import annotations

import json

import numpy as np
import pandas as pd
from _common import (
    KNOWN_RAW_PRE_SPLIT_CLOSE,
    OUT,
    SAMPLE,
    csv_path,
    meta_path,
    nyse_sessions,
)

COLS = ["Open", "High", "Low", "Close", "Adj Close", "Volume"]


def load(ticker: str, tag: str) -> pd.DataFrame | None:
    p = csv_path(ticker, tag)
    if not p.exists():
        return None
    df = pd.read_csv(p, index_col=0)
    df.index = (
        pd.to_datetime(df.index, utc=True)
        .tz_convert("America/New_York")
        .tz_localize(None)
        .normalize()
    )
    return df


def changed_bars(a: pd.DataFrame, b: pd.DataFrame) -> dict:
    common = a.index.intersection(b.index)
    x, y = a.loc[common, COLS], b.loc[common, COLS]
    diff = ~np.isclose(
        x.to_numpy(float), y.to_numpy(float), rtol=1e-9, atol=1e-9, equal_nan=True
    )
    n_changed = int(diff.any(axis=1).sum())
    n_changed_close = int(diff[:, 3].sum())
    rel = (x.to_numpy(float) - y.to_numpy(float)) / np.where(
        x.to_numpy(float) == 0, 1, x.to_numpy(float)
    )
    material = (np.abs(np.nan_to_num(rel)) > 1e-6).any(axis=1)
    return {
        "bars_compared": len(common),
        "bars_changed": n_changed,
        "bars_changed_rel_gt_1e-6": int(material.sum()),
        "max_rel_change": float(np.nanmax(np.abs(rel))) if rel.size else 0.0,
        "changed_by_column": {
            c: int(diff[:, i].sum()) for i, c in enumerate(COLS) if diff[:, i].sum()
        },
        "close_changed": n_changed_close,
        "bars_only_in_first": len(a.index.difference(b.index)),
        "bars_only_in_refetch": len(b.index.difference(a.index)),
    }


def analyse(item: dict) -> dict:
    tk = item["ticker"]
    row: dict = {"ticker": tk, "category": item["category"]}
    meta = json.loads(meta_path(tk, "first").read_text())
    row["fetched_at_utc"] = meta["fetched_at_utc"]
    row["error"] = meta["error"]
    hm = meta.get("history_metadata") or {}
    row["long_name"] = hm.get("longName")
    df = load(tk, "first")
    if df is None:
        row["rows"] = 0
        return row
    row["rows"] = len(df)
    row["first_date"], row["last_date"] = (
        str(df.index[0].date()),
        str(df.index[-1].date()),
    )
    exp = nyse_sessions(df.index[0].date(), df.index[-1].date())
    row["expected_sessions"] = len(exp)
    missing = exp.difference(df.index)
    row["missing_sessions"] = len(missing)
    row["missing_sample"] = [str(d.date()) for d in missing[:5]]
    row["extra_bars_not_in_calendar"] = [
        str(d.date()) for d in df.index.difference(exp)
    ][:5]
    row["duplicate_dates"] = int(df.index.duplicated().sum())
    ohlcv = df[COLS]
    row["nan_bars"] = int(ohlcv.isna().any(axis=1).sum())
    row["zero_volume_bars"] = int((df["Volume"] == 0).sum())
    row["zero_price_bars"] = int(
        (ohlcv[["Open", "High", "Low", "Close"]] <= 0).any(axis=1).sum()
    )
    bad_geom = (df["High"] < df[["Open", "Close", "Low"]].max(axis=1) - 1e-9) | (
        df["Low"] > df[["Open", "Close", "High"]].min(axis=1) + 1e-9
    )
    row["bad_ohlc_geometry_bars"] = int(bad_geom.sum())
    row["last_vs_today_stale_days"] = int(
        len(nyse_sessions(df.index[-1].date(), pd.Timestamp.now().date())) - 1
    )
    # splits
    sp = df["Stock Splits"] if "Stock Splits" in df else pd.Series(dtype=float)
    ev = sp[sp > 0]
    row["split_events"] = {str(i.date()): float(v) for i, v in ev.items()}
    known = item.get("known_splits")
    if known:
        row["known_splits"] = known
        row["split_ratio_matches"] = {
            d: bool(np.isclose(ev.get(pd.Timestamp(d), np.nan), r))
            for d, r in known.items()
        }
        # is Close already split-adjusted? ratio of close day before / on split day
        for d, r in known.items():
            ts = pd.Timestamp(d)
            if ts in df.index:
                i = df.index.get_loc(ts)
                jump = float(df["Close"].iloc[i - 1] / df["Close"].iloc[i])
                row["close_jump_across_split"] = round(jump, 3)
                row["close_split_adjusted"] = bool(abs(jump - 1) < abs(jump - 1 / r))
    if tk in KNOWN_RAW_PRE_SPLIT_CLOSE:
        d, raw = KNOWN_RAW_PRE_SPLIT_CLOSE[tk]
        row["close_on_known_raw_date"] = {
            "date": d,
            "yfinance_close": round(float(df.loc[pd.Timestamp(d), "Close"]), 2),
            "actual_raw_close": raw,
        }
    # dividends
    dv = df["Dividends"] if "Dividends" in df else pd.Series(dtype=float)
    row["dividend_events"] = int((dv > 0).sum())
    ratio = df["Adj Close"] / df["Close"]
    row["adj_close_differs_from_close_bars"] = int(
        (~np.isclose(ratio, 1.0, rtol=1e-9)).sum()
    )
    row["adj_close_first_over_close"] = round(float(ratio.iloc[0]), 4)
    # refetch
    for tag in ("refetch", "refetch24h"):
        rf = load(tk, tag)
        if rf is not None:
            rmeta = json.loads(meta_path(tk, tag).read_text())
            delay = pd.Timestamp(rmeta["fetched_at_utc"]) - pd.Timestamp(
                meta["fetched_at_utc"]
            )
            row[f"{tag}_delay_hours"] = round(delay.total_seconds() / 3600, 3)
            row[tag] = changed_bars(df, rf)
        elif meta_path(tk, tag).exists():
            row[f"{tag}_error"] = json.loads(meta_path(tk, tag).read_text())["error"]
    return row


def main() -> None:
    rows = [analyse(i) for i in SAMPLE]
    (OUT / "findings.json").write_text(json.dumps(rows, indent=2, default=str))
    cols = ["ticker", "category", "long_name", "rows", "first_date", "last_date", "expected_sessions", "missing_sessions",
            "nan_bars", "zero_volume_bars", "last_vs_today_stale_days", "split_events", "adj_close_differs_from_close_bars",
            "dividend_events", "refetch_delay_hours", "refetch", "refetch24h_delay_hours", "refetch24h", "error"]  # fmt: skip
    md = pd.DataFrame(rows).reindex(columns=cols)
    (OUT / "findings.md").write_text(
        md.to_markdown(index=False) if _has_tabulate() else md.to_string(index=False)
    )
    print(md.to_string(index=False))
    for r in rows:
        extra = {
            k: r[k]
            for k in (
                "ticker",
                "missing_sample",
                "extra_bars_not_in_calendar",
                "duplicate_dates",
                "zero_price_bars",
                "bad_ohlc_geometry_bars",
                "known_splits",
                "split_ratio_matches",
                "close_jump_across_split",
                "close_split_adjusted",
                "close_on_known_raw_date",
                "adj_close_first_over_close",
            )
            if k in r
        }
        print(extra)


def _has_tabulate() -> bool:
    try:
        import tabulate  # noqa: F401
    except ImportError:
        return False
    return True


if __name__ == "__main__":
    main()

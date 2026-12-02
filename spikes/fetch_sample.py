"""Fetch daily history for the feasibility sample from yfinance and save it.

Usage:
  uv run python spikes/fetch_sample.py            # first fetch  -> data/spikes/<T>.first.csv
  uv run python spikes/fetch_sample.py --refetch  # re-run later -> <T>.refetch.csv
  uv run python spikes/fetch_sample.py --refetch --tag refetch24h
      # the 24h+ re-fetch required by the report: run it >= 24 h after the first
      # fetch, then re-run spikes/analyze_sample.py (it reports every tag found).

Each fetch writes the raw bars (auto_adjust=False, actions=True), a meta json
(UTC fetch time, row count, exception or empty-result note, Ticker.history_metadata)
and sleeps between requests. The re-fetch mode refuses to overwrite an existing
re-fetch unless --force is passed, and records the delay since the first fetch.
Outputs go to data/spikes/ (gitignored); nothing is mocked or gap-filled.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import time

import yfinance as yf
from _common import HISTORY_START, SAMPLE, csv_path, meta_path

SLEEP_SECONDS = 2.0
yf.config.debug.hide_exceptions = False  # surface errors instead of swallowing them


def fetch(ticker: str) -> tuple[object, dict]:
    meta: dict = {
        "ticker": ticker,
        "fetched_at_utc": dt.datetime.now(dt.UTC).isoformat(),
        "request": f"Ticker('{ticker}').history(start='{HISTORY_START}', auto_adjust=False, actions=True)",
        "yfinance_version": yf.__version__,
        "error": None,
        "empty": False,
    }
    df = None
    try:
        t = yf.Ticker(ticker)
        df = t.history(start=HISTORY_START, auto_adjust=False, actions=True)
        if df is None or df.empty:
            meta["empty"] = True
            meta["error"] = "empty result"
        try:
            hm = t.history_metadata
            meta["history_metadata"] = {
                k: hm.get(k)
                for k in (
                    "symbol",
                    "exchangeName",
                    "instrumentType",
                    "firstTradeDate",
                    "longName",
                    "currency",
                )
            }
        except Exception as e:  # noqa: BLE001 - spike records everything
            meta["history_metadata_error"] = f"{type(e).__name__}: {e}"
    except Exception as e:  # noqa: BLE001
        meta["empty"] = True
        meta["error"] = f"{type(e).__name__}: {e}"
    meta["rows"] = 0 if df is None else len(df)
    return df, meta


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--refetch", action="store_true")
    ap.add_argument("--force", action="store_true")
    ap.add_argument(
        "--tag", default="refetch", help="output tag for --refetch (default: refetch)"
    )
    args = ap.parse_args()
    tag = args.tag if args.refetch else "first"
    for item in SAMPLE:
        tk = item["ticker"]
        exists = csv_path(tk, tag).exists() or meta_path(tk, tag).exists()
        if exists and not args.force:
            print(f"{tk}: {tag} already exists, skip (use --force)")
            continue
        if args.refetch and not meta_path(tk, "first").exists():
            print(f"{tk}: no first fetch, skip")
            continue
        df, meta = fetch(tk)
        if df is not None and not df.empty:
            df.to_csv(csv_path(tk, tag))
        meta_path(tk, tag).write_text(json.dumps(meta, indent=2, default=str))
        print(f"{tk}: rows={meta['rows']} error={meta['error']}")
        time.sleep(SLEEP_SECONDS)


if __name__ == "__main__":
    main()

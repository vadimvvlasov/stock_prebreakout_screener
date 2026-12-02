"""Burst rate-limit test for yfinance (cap 200 requests, stop on first throttle).

Usage: uv run python spikes/burst_test.py
Sends back-to-back single-ticker history requests (no sleep, rotating over a
small ticker list with distinct date windows so no response is a cache hit).
Stops at the first failure (exception or empty result) or at 200 requests.
After a failure it probes every 30 s (max 10 min) to measure recovery time.
Writes data/spikes/burst_result.json.
"""

from __future__ import annotations

import datetime as dt
import json
import time

import yfinance as yf
from _common import OUT

yf.config.debug.hide_exceptions = False
MAX_REQUESTS = 200
TICKERS = ["AAPL", "MSFT", "JPM", "KO", "XOM", "SPY", "QQQ", "IWM"]
PROBE_EVERY = 30
PROBE_MAX = 600


def one_request(i: int) -> int:
    tk = TICKERS[i % len(TICKERS)]
    start = dt.date(2024, 1, 1) + dt.timedelta(days=i)
    df = yf.Ticker(tk).history(
        start=start, end=start + dt.timedelta(days=30), auto_adjust=False
    )
    if df is None or df.empty:
        raise RuntimeError(f"empty result for {tk} {start}")
    return len(df)


def main() -> None:
    res: dict = {
        "max_requests": MAX_REQUESTS,
        "started_utc": dt.datetime.now(dt.UTC).isoformat(),
        "yfinance_version": yf.__version__,
    }
    t0 = time.monotonic()
    done = 0
    failure = None
    for i in range(MAX_REQUESTS):
        try:
            one_request(i)
            done += 1
        except Exception as e:  # noqa: BLE001
            failure = {
                "request_number": i + 1,
                "error_type": type(e).__name__,
                "message": str(e)[:300],
            }
            break
    res["successful_requests"] = done
    res["elapsed_seconds"] = round(time.monotonic() - t0, 2)
    res["first_failure"] = failure
    if failure:
        t_fail = time.monotonic()
        recovered = None
        while time.monotonic() - t_fail < PROBE_MAX:
            time.sleep(PROBE_EVERY)
            try:
                one_request(done + 1000)
                recovered = round(time.monotonic() - t_fail, 1)
                break
            except Exception as e:  # noqa: BLE001
                print(f"probe still failing: {type(e).__name__}")
        res["recovery_seconds"] = recovered
        res["recovery_note"] = (
            "recovered" if recovered else f"not recovered within {PROBE_MAX}s"
        )
    else:
        res["recovery_note"] = "no throttle observed within cap"
    (OUT / "burst_result.json").write_text(json.dumps(res, indent=2))
    print(json.dumps(res, indent=2))


if __name__ == "__main__":
    main()

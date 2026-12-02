# Data provider feasibility report: yfinance

Task: issue #7. Provider: `yfinance` 1.8.0 (dev dependency only), Yahoo Finance daily bars.
All fetches ran on 2026-12-02 (UTC) from the author's machine.

Citation convention: `[script -> output]`. Scripts are in `spikes/`. Outputs are in `data/spikes/`
(gitignored, regenerate with the commands in Method; no market data is committed).

## Method

1. `uv run python spikes/fetch_sample.py` fetches `Ticker(t).history(start="2000-01-01", auto_adjust=False, actions=True)`
   for every sample ticker with a 2 s pause between tickers. It saves the bars to `data/spikes/<T>.first.csv`
   and fetch time, row count and any exception to `<T>.first.meta.json`. Failures stay in the table.
2. `uv run python spikes/analyze_sample.py` computes every per-ticker metric and writes
   `data/spikes/findings.json` and `findings.md` (the table below is copied from `findings.json`).
   - Missing sessions: expected NYSE sessions between the first and last returned date minus returned bars.
     The calendar is hand-built in `spikes/_common.py` (weekday minus NYSE holidays and special closures;
     no calendar dependency was allowed). It matched the returned bar count exactly for all 15 symbols that returned data
     (zero missing and zero extra bars), so it is at least consistent with Yahoo for 2000-2026.
   - Split check: Yahoo "Stock Splits" events vs known ratios (NVDA 10:1 on 2024-06-10, GE 1:8 on 2021-08-02),
     plus the Close ratio across the split date and a known unadjusted close (NVDA 2024-06-07 = 1208.88).
   - Dividend check: "Dividends" events and the count of bars where `Adj Close != Close`.
3. Re-fetch: `uv run python spikes/fetch_sample.py --refetch` and compare with the first fetch.
4. Burst test: `uv run python spikes/burst_test.py`.

## Sample

| Category | Ticker(s) | Fetch date | Note |
|---|---|---|---|
| Large NYSE name | JPM | 2026-12-02 | |
| Large NASDAQ name | MSFT | 2026-12-02 | |
| Small cap | GPRO | 2026-12-02 | market cap about 112 M USD per `Ticker.info` at fetch time |
| SPY | SPY | 2026-12-02 | |
| Sector ETF | XLK | 2026-12-02 | |
| Delisted or bankrupt | SIVB, SIVBQ, BBBY, BBBYQ, FRC, SBNY, LEHMQ, TWTR | 2026-12-02 | no genuine delisted history retrievable, see Findings and Gaps; category is partly "not testable" |
| Renamed ticker | FB -> META, SQ -> XYZ | 2026-12-02 | |
| Forward split | NVDA (10:1, 2024-06-10) | 2026-12-02 | |
| Reverse split | GE (1:8, 2021-08-02) | 2026-12-02 | |
| Dividend payer | KO | 2026-12-02 | |
| Short history (IPO < 2 years) | CRWV (2025-03-28), CRCL (2025-06-05) | 2026-12-02 | |

Delisted category: the bankrupt or acquired companies tried (SIVB, SIVBQ, BBBYQ, FRC, LEHMQ, TWTR) return no data at all.
BBBY and SBNY return data, but it belongs to a different, newer security that reuses the symbol (BBBY starts 2026-07-17;
SBNY starts 2024-08-15). Result: **a delisted company's price history was not testable because Yahoo does not serve it**
[fetch_sample.py -> `*.first.meta.json`].

## Findings table

One row per ticker. "Missing" is missing sessions / expected sessions. "NaN / 0-vol" counts bars.
"Splits" and "Div" count events returned. "Adj != Close" counts bars where `Adj Close` differs from `Close`.
"Changed" is bars with any changed value between first fetch and re-fetch (about 2.5 minutes later, see Re-fetch).
Source for all columns: `analyze_sample.py -> data/spikes/findings.json`.

| Ticker | Category | Yahoo name | Fetched | First / last date | Missing | NaN / 0-vol | Splits | Div | Adj != Close | Changed | Failure |
|---|---|---|---|---|---|---|---|---|---|---|---|
| JPM | large NYSE | JPMorgan Chase & Co. | 2026-12-02 | 2000-01-03 / 2026-12-01 | 0/6769 | 0 / 0 | 1 | 108 | 6729 | 5512 | |
| MSFT | large NASDAQ | Microsoft Corporation | 2026-12-02 | 2000-01-03 / 2026-12-01 | 0/6769 | 0 / 0 | 1 | 92 | 6761 | 5526 | |
| GPRO | small cap | GoPro, Inc. | 2026-12-02 | 2014-06-26 / 2026-12-01 | 0/3127 | 0 / 0 | 0 | 0 | 0 | 0 | |
| SPY | SPY | State Street SPDR S&P 500 ETF Trust | 2026-12-02 | 2000-01-03 / 2026-12-01 | 0/6769 | 0 / 0 | 0 | 108 | 6717 | 5480 | |
| XLK | sector ETF | Technology Select Sector SPDR ETF | 2026-12-02 | 2000-01-03 / 2026-12-01 | 0/6769 | 0 / 0 | 1 | 84 | 6718 | 5482 | |
| SIVB | delisted | n/a | 2026-12-02 | none | n/a | n/a | n/a | n/a | n/a | n/a | `YFTzMissingError: $SIVB: possibly delisted; no timezone found` |
| SIVBQ | delisted | n/a | 2026-12-02 | none | n/a | n/a | n/a | n/a | n/a | n/a | `YFTzMissingError: $SIVBQ: possibly delisted; no timezone found` |
| BBBY | delisted (symbol reused) | Bed Bath & Beyond, Inc. (new company) | 2026-12-02 | 2026-07-17 / 2026-12-01 | 0/96 | 0 / 0 | 0 | 0 | 0 | 0 | none, but wrong security for pre-2026 dates |
| BBBYQ | delisted | n/a | 2026-12-02 | none | n/a | n/a | n/a | n/a | n/a | n/a | `YFTzMissingError: $BBBYQ: possibly delisted; no timezone found` |
| FRC | delisted | n/a | 2026-12-02 | none | n/a | n/a | n/a | n/a | n/a | n/a | `HTTPError: HTTP Error 404` on first run; `YFTzMissingError` on re-fetch |
| SBNY | delisted (symbol reused) | Signature Bank (different security, starts 2024-08) | 2026-12-02 | 2024-08-15 / 2026-12-01 | 0/576 | 0 / 46 | 0 | 0 | 0 | 0 | none, but wrong security for earlier dates; 46 zero-volume bars |
| LEHMQ | delisted | n/a | 2026-12-02 | none | n/a | n/a | n/a | n/a | n/a | n/a | `HTTPError: HTTP Error 404` on first run; `YFTzMissingError` on re-fetch |
| TWTR | delisted | n/a | 2026-12-02 | none | n/a | n/a | n/a | n/a | n/a | n/a | `YFTzMissingError: $TWTR: possibly delisted; no timezone found` |
| FB | rename, old symbol | ProShares S&P 500 Dynamic Daily Buffer ETF (not Facebook) | 2026-12-02 | 2025-06-26 / 2026-12-01 | 0/361 | 0 / 0 | 0 | 5 | 312 | 41 | none, but wrong security |
| META | rename, new symbol | Meta Platforms, Inc. | 2026-12-02 | 2012-05-18 / 2026-12-01 | 0/3655 | 0 / 0 | 0 | 11 | 3604 | 2393 | |
| SQ | rename, old symbol | n/a | 2026-12-02 | none | n/a | n/a | n/a | n/a | n/a | n/a | `YFTzMissingError: $SQ: possibly delisted; no timezone found` |
| XYZ | rename, new symbol | Block, Inc. | 2026-12-02 | 2015-11-19 / 2026-12-01 | 0/2773 | 0 / 0 | 0 | 0 | 0 | 0 | |
| NVDA | forward split | NVIDIA Corporation | 2026-12-02 | 2000-01-03 / 2026-12-01 | 0/6769 | 0 / 0 | 6 | 56 | 6711 | 5414 | |
| GE | reverse split | GE Aerospace | 2026-12-02 | 2000-01-03 / 2026-12-01 | 0/6769 | 0 / 0 | 5 | 108 | 6728 | 5489 | |
| KO | dividend payer | The Coca-Cola Company | 2026-12-02 | 2000-01-03 / 2026-12-01 | 0/6769 | 0 / 0 | 1 | 109 | 6768 | 5571 | |
| CRWV | short history | CoreWeave, Inc. | 2026-12-02 | 2025-03-28 / 2026-12-01 | 0/422 | 0 / 0 | 0 | 0 | 0 | 0 | |
| CRCL | short history | Circle Internet Group | 2026-12-02 | 2025-06-05 / 2026-12-01 | 0/375 | 0 / 0 | 0 | 0 | 0 | 0 | |

Notes per criterion (sources: `analyze_sample.py -> findings.json`).

**OHLCV completeness.** Zero missing sessions, zero NaN bars, zero duplicate dates, zero non-positive prices and zero
OHLC-geometry violations for every ticker that returned data. The only zero-volume bars are the 46 for SBNY (a thin
replacement security). Last date is 2026-12-01 for all, the last completed session before the fetch.

**Split handling.**
- Split events are returned in the `Stock Splits` column. NVDA 10:1 on 2024-06-10 and GE 1:8 on 2021-08-02 match the known ratios exactly.
- `Close` is already split-adjusted. NVDA `Close` on 2024-06-07 is 120.89 (actual unadjusted close 1208.88), and the
  `Close` ratio across the split date is 0.993 (about 1, no jump). GE `Close` ratio across its reverse split is 1.03.
  Raw vs adjusted `Close` differs only by dividends, never by splits: unadjusted historical prices cannot be obtained with `auto_adjust=False`.
- The `Stock Splits` column also contains non-split events. GE shows 1.04 (2019-02-26), 1.281 (2023-01-04) and 1.253 (2024-04-02)
  which are spin-off adjustments, not splits. A consumer must not treat every row as a split.

**Dividend handling.** Dividends are returned (KO 109, JPM 108, SPY 108, MSFT 92, XLK 84, NVDA 56 events). `Adj Close` differs from
`Close` on essentially every bar before the last dividend (KO 6768 of 6769 bars), and equals `Close` for non-payers (GPRO, XYZ, CRWV, CRCL, BBBY, SBNY).
`Adj Close` is therefore a dividend-adjusted total-return style series, backward adjusted from the latest date.

**Re-fetch behaviour.** See next section.

**Delisted and renamed tickers.**
- Delisted: SIVB, SIVBQ, BBBYQ, FRC, LEHMQ, TWTR give no history under any symbol tried. BBBY and SBNY return a different company's data.
- FB -> META: the old symbol `FB` now returns an unrelated ETF (2025-06-26 onward). The new symbol `META` returns full history back to
  2012-05-18 (the Facebook IPO), so history of a renamed company lives under the new symbol only.
- SQ -> XYZ: the old symbol `SQ` returns nothing (`YFTzMissingError`). `XYZ` returns history from 2015-11-19 (the Square IPO).
- Net: lookups must go by current symbol; any old-symbol lookup either fails or returns the wrong security.

## Re-fetch behaviour

The required 24 h gap was **not met**. The first fetch ran 2026-12-02 about 14:22 UTC; the re-fetch ran about 2.5 minutes later
(`refetch_delay_hours` is 0.03 to 0.04 for every ticker in `findings.json`). A full 24 h re-fetch is left as a one-command step:
`uv run python spikes/fetch_sample.py --refetch --tag refetch24h` followed by `uv run python spikes/analyze_sample.py`
(the analysis reports every re-fetch tag found; the 24 h result must be added to this report when run).

Result of the 2.5 minute re-fetch [fetch_sample.py --refetch -> `*.refetch.csv`; analyze_sample.py -> findings.json `refetch`]:
- Open, High, Low, Close, Volume: 0 bars changed for every ticker. No bars appeared or disappeared.
- `Adj Close`: changed on thousands of bars for every ticker that has dividends (JPM 5512, MSFT 5526, SPY 5480, XLK 5482, NVDA 5414, GE 5489, KO 5571,
  META 2393, FB 41) but by a relative amount of at most 1.5e-6 (float noise in the adjustment factor); at a 1e-6 tolerance, 7 to 13 bars changed for JPM, MSFT, SPY, XLK, GE and KO, and none for the others.
- Non-payers (GPRO, XYZ, CRWV, CRCL, BBBY, SBNY): 0 changes.
- Consequence: byte-exact comparison of `Adj Close` between fetches is not usable; changes need a tolerance. Over a 24 h window a new dividend
  would legitimately rewrite the whole back-adjusted history, which this short test cannot show.

## Rate limits

Source: `burst_test.py -> data/spikes/burst_result.json`.

- Requests: 200 single-ticker history requests (cap reached), 8 tickers rotated, distinct date windows, no sleep between requests.
- Elapsed: 33.28 s (about 6 requests/s).
- First failure: none. No throttling, no HTTP 429, no empty result.
- Recovery time: not applicable.
- Limit: this says nothing about volumes above 200 requests or a multi-thousand-ticker run. Yahoo is known to throttle without notice, so that stays unproven (#88).
  Outside the burst test the scripts sleep 2 s per ticker.

## Gaps

| Gap | Evidence | Follow-up |
|---|---|---|
| No price history for delisted or bankrupt companies (SIVB, SIVBQ, BBBYQ, FRC, LEHMQ, TWTR all empty) | fetch_sample.py -> `*.first.meta.json` | #87 free alternative sources |
| Symbols are reused: BBBY, SBNY, FB return a different, newer security with no warning | findings.json `long_name`, `first_date` | #87 (alternative sources), #14 (adapter must check the security identity and first date) |
| Old symbols of renamed companies fail (SQ) or return the wrong security (FB); history only under the new symbol | findings.json FB, META, SQ, XYZ | #87, #14 |
| No unadjusted (raw) prices: `Close` is always split-adjusted | analyze_sample.py NVDA 120.89 vs 1208.88 | #87, #17 split-adjusted normalizer |
| `Stock Splits` column mixes real splits and spin-off adjustments (GE 1.04, 1.281, 1.253) | findings.json GE `split_events` | #16 corporate actions store |
| `Adj Close` is not stable between fetches (about 1e-6 noise) and back-rewrites on every dividend | findings.json `refetch` | #14, #17, #16 |
| 24 h re-fetch not yet done (only a 2.5 minute re-fetch) | Re-fetch section | #88 (re-run script with `--tag refetch24h`) |
| Rate-limit behaviour above 200 requests unknown | burst_result.json | #88 |
| Delisted category effectively not testable with a real delisted ticker | Sample section | #87 |
| Fundamentals, classification and share counts not examined | out of scope | #89 |
| No point-in-time universe or membership data from Yahoo (not tested; no delisted names exist to make a survivorship-free universe) | inference from delisted result | #87 |

## Acceptable uses

Ratings are for yfinance daily data as observed in this spike. Each line cites the evidence above.

| Research kind | Rating | Reason |
|---|---|---|
| Exploratory prototyping on current, live tickers | Acceptable | all 12 genuine live tickers had complete, clean daily bars since their first date, and there was no throttling at 200 requests |
| Split-adjusted technical series (base patterns, ATR, relative strength) on live tickers | Acceptable with caveats | `Close` is split-adjusted and complete, but unadjusted prices are unavailable and spin-off rows pollute the split column |
| Dividend-adjusted returns | Acceptable with caveats | `Adj Close` is present for dividend payers, but it jitters by about 1e-6 between fetches and is rewritten on every new dividend, so snapshots must freeze the fetch |
| Survivorship-free universe or backtest | Not acceptable | no history for any genuinely delisted ticker tried; reused symbols return the wrong security |
| Renamed-company history by old symbol | Not acceptable | `SQ` empty, `FB` is a different ETF; only the new symbol works |
| Point-in-time or restated-data research (revision tracking) | Not acceptable yet | only a 2.5 minute re-fetch was done; 24 h behaviour is unmeasured (pending the re-run) |
| Large-universe (thousands of tickers) scheduled fetch | Acceptable with caveats | 200 requests in 33 s ran clean; behaviour at volume untested (#88) |

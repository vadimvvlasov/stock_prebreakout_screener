# ADR-003: GICS-ETF mapping is a versioned table with validity ranges

## Context

Spec question 18 (Q18): should the GICS sector/industry to ETF mapping be
historically fixed for each date, or updated according to a predefined
reference version? Sector ETFs launch, are replaced or change index over time
(XLRE and XLC did not exist before 2015 and 2018). A single current mapping
applied to old dates would look ahead. Spec section 6: a missing industry ETF
must not exclude a stock or lower its rank.

## Decision

The mapping is a versioned table (`gics_etf_mapping`, `src/screener/data/gics_etf_mapping.py`).
Each row carries `valid_from` (inclusive), `valid_to` (exclusive, null means
open-ended), `source`, `version` and `ingested_at`. Lookup is as-of a date: the
row for (`gics_level`, `gics_name`) covering that date is used, never the
nearest one. Ranges of one key must not overlap; touching ranges are fine. A
change of reference version is added as new rows with new ranges, old rows are
kept. Lookup returns a typed result: `available` (ETF ticker, version) or
`unavailable` with reason `no_industry_etf`, `unknown_name` or
`not_valid_on_date`. Names match exactly: no fuzzy matching and no fallback
from an industry to its sector ETF. The seed file has the 11 sector ETFs only.

Seed launch dates (`valid_from`):

- XLRE: 2015-10-08. Secondary web sources (search summaries of SSGA and
  TradingView pages, 2026-12-02) give inception 2015-10-07 and NYSE Arca
  listing 2015-10-08; the first tradable day is used. Not confirmed against a
  primary document (fund prospectus); one day of uncertainty.
- XLC: 2018-06-18. A Select Sector SPDR fact sheet (via search summary) gives
  inception 6/18/18. Not confirmed against the exchange listing date, which may
  be a day later.
- The other nine sector ETFs: 1998-12-22 is an unverified placeholder for the
  original Select Sector SPDR launch (inception reported as December 1998).
  Needs checking against a primary source.

## Alternatives

- One fixed current mapping: simple, but gives look-ahead for dates before an
  ETF existed or changed.
- Overwrite the mapping in place on a new reference version: loses the history
  needed for point-in-time replay.

## Consequences

Backtests see only the ETF that existed on each date. Missing ETFs are an
explicit result, so callers can skip the relative-strength term without
dropping the stock. Industry ETF rows can be added later without a schema
change. Dates above should be re-verified against primary sources.

## Status

accepted

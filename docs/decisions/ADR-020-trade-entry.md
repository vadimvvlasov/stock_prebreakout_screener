# ADR-020: Trade entry at the next open, frozen stop, no trade on a gap through the stop or excessive risk

## Context

Spec section 15.1 says the trade is entered at the open of the next trading
session after the confirming weekly close. Section 15.2 fixes
`Stop = Resistance − WeeklyATR(14)`, `R = Entry − Stop` and
`Target = Entry + 2R`, with resistance and ATR taken from the data available
at the signal. Spec question 13 asks what happens when the next open is at or
below the stop, or when a gap makes the risk excessive, and how slippage and
commissions are defined.

This record decides only the entry part of Q13, implemented in
`src/screener/execution/trade_entry.py` (`compute_trade_entries`, task #48).
Slippage and commissions are still undecided, so the Q13 row in
`open-questions.md` stays `open`. Task #50 closes Q13 by linking this record
and its own ADR. Building the inputs from the panels is #197; calibrating the
risk cap is #198.

## Decision

- Entry is the open of the first session after the signal session
  (`week_end[w]` of the confirming week). If that bar is missing or its open
  is NaN, infinite, 0 or negative, the signal gets `entry_unavailable`: the
  entry is not moved to a later session and the open is not filled.
- The stop is computed from the confirming week's frozen resistance and
  Weekly ATR(14) (ADR-014, ADR-017): `stop = resistance − 1.0 × ATR`. It is
  fixed at signal time and never moved; the next open does not change it.
  A resistance or ATR that is NaN, infinite, 0 or negative, or a computed
  stop `<= 0`, gives `invalid_levels`.
- `open <= stop` gives `gap_through_stop`: no trade is opened.
- Risk cap: `R <= 3 × WeeklyATR(14)`, inclusive. A larger R gives
  `risk_too_large`: no trade is opened.
- The status is decided in the order `invalid_levels`, `entry_unavailable`,
  `gap_through_stop`, `risk_too_large`, `entered`; first match wins.
- Every signal keeps a status (`EntryStatus`). Skipped signals are counted,
  not dropped. The actual open and, for `risk_too_large`, the computed R are
  kept for analytics; target is set only for `entered`.
- No minimum R.
- The signal week's close is returned separately and never used as the
  entry price.
- The multiples (stop 1.0 ATR, target 2.0 R, cap 3.0 ATR) are named defaults
  (`DEFAULT_STOP_ATR`, `DEFAULT_TARGET_R`, `DEFAULT_MAX_RISK_ATR`) and can be
  overridden.

## Alternatives

- Enter anyway and stop out at the open when it gaps through the stop: books
  a loss on a trade a disciplined trader would not take, since the setup is
  already invalid before entry. Rejected.
- Enter at the stop price: that price was never traded at the open, so the
  fill is fictional. Rejected.
- Cap the risk as a percentage of price: ignores the stock's own volatility,
  while the stop is already ATR-based; an ATR cap keeps the rule in one unit.
  Rejected.
- No cap: a large gap-up produces a large R and a far target, which is a
  different trade from the one the setup describes. Rejected.
- Enter on the next session that has a bar when the next one is missing: a
  silent shift of the entry date; rejected per the shared convention of no
  silent gap filling.

## Consequences

Each signal maps to exactly one status, so the share of skipped signals is
measurable. An open just above the stop gives a small but valid R and a
target close to the entry (open 96.25 with stop 96 gives R 0.25); such trades
are kept, which can produce many quick stops or targets and is left to the
backtest metrics. The 3 × ATR cap is an initial value, not calibrated (#198).

## Status

accepted

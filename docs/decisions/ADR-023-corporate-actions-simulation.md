# ADR-023: Corporate actions and missing quotes in the simulation end as a priced trade or as `unresolved`

## Context

Spec question 16 asks for the exact rules for splits, mergers, cash payments,
delistings and missing quotes during a simulated trade. The corporate-actions
store (`corporate_actions.py`) holds only splits and dividends; cash mergers,
stock mergers, ticker changes and delistings are in the schema but never filled
(#106). No free source gives the cash price of a merger or the last price of a
delisted name, so a rule that needs one cannot be computed and must not be
guessed.

This record decides Q16 for `src/screener/execution/trade_simulator.py` and
`corporate_events.py` (task #51). It replaces the `missing_bar` placeholder of
ADR-021. Dividends stay as in ADR-022. The simulator takes events as an input
(`events`, one sequence per signal) and never reads the store; building them
is #204.

## Decision

Event window: an event counts when `entry_date < event_date <=
horizon_end_date` (the window of the ADR-022 dividends). A date on the entry
date is ignored; a date on the horizon end counts. Two events of one kind on
one date for one signal are an error. Events outside the window are ignored.

Common outcome `unresolved`: `SimulationStatus.UNRESOLVED` (replaces
`missing_bar`). The trade is kept in the result with no outcome, no exit price
and NaN result values (as `not_entered`), is excluded from performance metrics
and is counted separately in coverage (#55). A trade that already hit a stop
or a target on a bar before the stopping date stays `closed`: only the
unknown part of the window is unresolved.

| Rule | Resolvable from data | Status | Exit date | Exit price |
|---|---|---|---|---|
| Split, `split_adjusted` panel | yes | unchanged: stop, target, exit and R equal the same trade without the split | as without split | as without split |
| Split, raw panel (no adjusted panel) | no | `unresolved` unless an exit came before the ex-date | none | none |
| Cash merger | no (terms not in the store, #106) | `unresolved` unless an exit came before the event date | none | none |
| Stock merger | no (exchange ratio not in the store, #106) | `unresolved` unless an exit came before the event date | none | none |
| Delisting | no (final price not in the store, #106) | `unresolved` unless an exit came before the event date | none | none |
| Missing quote | no | `unresolved` unless an exit came before the bad bar | the session of the bad bar (diagnostic only) | none |

- **Split.** Prices are split-adjusted (spec 15.5, ADR-022), so a split needs no
  action and changes nothing. On a raw panel the bars from the ex-date on are
  on another basis, so the bars on or after the ex-date are not read.
  The simulator accepts a raw panel only for this detection and never adjusts
  prices itself.
- **Cash merger, stock merger, delisting.** The bars on or after the event date
  are never read. If no stop or target was hit on an earlier bar, the trade is
  `unresolved`, because the exit price is unknown. This holds also when the
  event date is the horizon end (the time-exit close is on or after it). When
  the panel ends before the event date, the trade stays `open` as before.
  No exit price is derived from the last bar before the event.
- **Missing quote.** A session inside the window, before any exit, with an
  open, high, low or close that is NaN, infinite or `<= 0` stops the walk and
  gives `unresolved`; the bad bar is never skipped or filled. A panel that runs
  past the horizon but has no session inside it is also `unresolved`. A bad bar
  after the exit does not change the result.
- When several events stop the walk, the earliest date decides.
- `missing_bar` is replaced, not kept: it was a placeholder for the same
  meaning, and one status lets coverage count every unpriceable trade at once.

## Alternatives

- Value a merger at the last close before the event or at an assumed offer
  price: an invented price that can be far from the real payout. Rejected.
- Value a delisting at the last close or at zero: the first overstates, the
  second understates recovery; both are guesses without data. Rejected.
- Drop trades with such events: hides the data limit and biases results
  upward (survivorship). Rejected; they are kept as `unresolved`.
- Keep `missing_bar` next to `unresolved`: two statuses with the same effect on
  metrics. Rejected.
- Ignore splits on a raw panel and walk on: a split would look like a gap
  through the stop. Rejected.

## Consequences

Every signal ends as a priced `closed` trade, `open`, `not_entered` or
`unresolved`. Until #106 fills merger and delisting events and #204 builds
them per trade, the store gives no such events, so those rules are exercised
only with hand-made events; the table is already fixed. Metrics must not count
`unresolved` in performance but count it in coverage (#55). Trades that end in
a delisting are excluded from results, which can still bias the sample; the
coverage report must show how many.

## Status

accepted

# ADR-002: Universe eligibility policy

## Context

Spec question 19 (Q19): which listed instruments count as individual common
stocks. The Nasdaq Trader directory lists common stocks together with ETFs,
warrants, rights, units, preferred shares, notes, SPACs and depositary
receipts. `Listing` (`src/screener/universe/nasdaq_trader.py`) has no
security-type field, only the `etf` and `test_issue` flags and the free-text
`name`. Name heuristics are therefore the only available signal.
`docs/tasks.md` rule: unknown input never passes a mandatory filter.

## Decision

The universe is individual common stocks on NYSE and NASDAQ. Each listing is
classified `include`, `exclude` or `review` by an ordered list of rules
(`DEFAULT_RULES` in `src/screener/universe/eligibility.py`). Names are
lower-cased and whitespace-collapsed before matching; patterns use word
boundaries. The first matching rule decides. A listing that matches no rule is
`review`, never `include`.

Precedence (top to bottom, which is the rule order): flags, then every
`exclude` pattern, then the `review` pattern, then the `include` patterns,
then the fallback `review`. So any exclusion wins over a common-stock wording
in the same name ("Common Stock Warrants" is excluded).

| Category | Decision | Rule |
| --- | --- | --- |
| Test issue | exclude | `test_issue` flag is true |
| ETF | exclude | `etf` flag is true |
| Warrant | exclude | name matches `\bwarrants?\b` |
| Right | exclude | name matches `\brights\b` or ends with `right` |
| Unit | exclude | name matches `\bunits?\b` (also covers trust and partnership units) |
| Preferred | exclude | name matches `\bpreferred\b` or `\bpfd\b` (covers "Depositary Shares" with preferred wording) |
| Notes, bonds, debentures, LP/trust interests | exclude | name matches `\bnotes?\b`, `\bbonds?\b`, `\bdebentures?\b`, `limited partner(ship) interests?` or `trust units?` |
| SPAC | exclude (heuristic) | name matches `acquisition (corp\|corporation\|co\|company\|holdings)` or `blank check` |
| ADR/ADS | exclude | name matches `american depositary`, `\bads\b` or `\badrs?\b` |
| Dual-class common | include | name matches `class <x> (common stock\|common shares\|ordinary shares)`; each class is its own row, classes are never merged |
| Plain common | include | name matches `common stock`, `common shares` or `ordinary shares` |
| Unknown | review | no rule matches (including punctuation-only names), or "depositary shares" without preferred or ADR wording |

ADR/ADS choice: exclude. A depositary receipt is a claim on a foreign share,
not the common stock itself. Foreign filers report differently and the
receipt's price and liquidity depend on the ratio and the home market. The
rule runs before the common-stock rules because ADR names usually end with
"Ordinary Shares".

## Alternatives

- Include ADRs: rejected, they are not individual common stocks of the listed
  company and add FX and home-market effects. Can be revisited by adding a rule
  ahead of the ADR rule.
- Merge dual-class lines into one issuer: rejected, each class trades on its
  own price series.
- Send conflicting names to `review`: rejected, exclusion is the safe, simple
  and deterministic outcome; review is kept for unknown names.
- Include by default when no exclusion matches: rejected, violates "unknown
  never passes".

## Consequences

- A new category is one new `Rule` in the list, the engine does not change.
- Heuristics give false exclusions (an operating company named "... Acquisition
  Corp", "Right" at the end of a name) and false reviews. Exclusion errors are
  accepted over letting non-stocks in. Manual overrides and a review report are
  out of scope here (#97); Nasdaq financial status is #96.
- The policy depends on directory name wording and may need new patterns when
  the wording changes.

## Status

`accepted`

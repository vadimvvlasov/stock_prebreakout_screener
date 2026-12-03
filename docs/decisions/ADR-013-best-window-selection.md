# ADR-013: Best window is the highest score, shortest on exact ties

## Context

Spec section 18, question 5 (Q5): each ticker has up to 40 eligible base
windows (13 to 52 weeks, `BaseWindows`, task #33). Exactly one must be chosen,
deterministically, and the rule must not prefer one length excessively. The
selector (`src/screener/features/best_window.py`, task #42) takes a quality
score per window as input. The score formula itself is not defined here: Q12
stays open (#44).

## Decision

Per ticker, the candidates are the windows with `eligible == True` and a
finite score. Ineligible, invalid, NaN and infinite-score windows are never
chosen.

- Selection rule: the highest score wins. Scores are compared as given, with
  no bonus or penalty that depends on window length.
- Tie-break for exactly equal top scores: choose the shortest tied window
  (smallest length in weeks). It is a single rule, with no randomness and no
  dependence on input or column order. Equality is exact, with no epsilon.
- Guard against a length preference: window length is used only after the
  top scores tie, never to adjust scores. A tie below the top score has no
  effect.
- No candidate: the result is unavailable (`UNAVAILABLE = -1`, NaN score),
  not an error.

The score formula is not defined by this ADR (Q12, #44). The real-data check
of the length bias of this rule is #162.

## Alternatives

- Longest on ties: favours older, larger bases, which include stale weeks
  before the recent structure. Equally arbitrary, and it pulls toward 52.
- Closest to a reference length (for example 26): needs a reference value that
  the spec does not give, and adds a tuned parameter.
- Length-adjusted scores (bonus or penalty per week): hides a bias inside the
  score, is hard to test and would be an untested weight before data exists.
- First column or input order: makes the result depend on array layout.
- Random choice: not reproducible.

## Consequences

The rule is simple, deterministic and easy to test. The tie-break has a
residual bias toward short windows (13 weeks first) whenever scores tie
exactly; ties should be rare with continuous scores but can be common with
coarse, point-based scores. Whether the score itself favours some lengths is
not handled here and is measured in #162, which may revisit the tie-break.
Freezing the chosen window's boundaries is #43.

## Status

accepted

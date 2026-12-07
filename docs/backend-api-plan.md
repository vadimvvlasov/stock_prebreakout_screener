
## Frontend contract (2026-12-07)

The frontend lives in a separate repository, `vadimvvlasov/breakout-stock-screener` (Lovable, TanStack Start, mock services layer). A review on 2026-12-07 found that its mock computes the screen in the browser and that its states, checks, score and fields diverge from the ADRs. The fields it needs are now fixed in [ADR-016](decisions/ADR-016-screener-candidate-schema.md) (status `proposed`). What this adds to the plan:

1. Run summary with `counts_by_state`, `evaluated` and `facets.sectors` (step 6, #68). The UI reads totals from here, not from the paginated list.
2. Candidate list filters `state`, `q`, `sector`, `min_score` and the `sort_by` allowlist of ADR-016 (step 6, #68). Cursor pagination stays.
3. `candidate_state` includes `not_candidate`; every evaluated instrument is stored with its nine checks (#45, #46, step 7).
4. Candidate detail, overlays and `GET /data/status` follow ADR-016 (#68, #158). Overlays carry dates, swing points carry `extreme_date` and `confirmed_date`.
5. Ratios are fractions, not percent numbers. #155 must apply this when it replaces `docs/api.md`, instead of the draft's `_pct` suffix.
6. A contract test checks the OpenAPI export against ADR-016 (step 1 sets up the export, step 6 adds the candidate schemas).

Until #68, the frontend mock uses static fixtures in ADR-016 shapes, marked `data_kind: "synthetic"`.

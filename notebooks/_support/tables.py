"""Table frames of screening runs, shared by notebooks 07 and 08.

Status is always text plus a marker, never colour alone.
"""

from __future__ import annotations

import pandas as pd

from _support.pipeline import CORRECTIONS, ScreenerRun

RESULT_LABEL = {True: "✓ Pass", False: "✗ Fail", None: "– Not evaluated"}


def checks_frame(run: ScreenerRun) -> pd.DataFrame:
    """The nine mandatory checks of one run."""
    return pd.DataFrame(
        [
            {"Check": f.name, "Result": RESULT_LABEL[f.passed], "Details": f.reason}
            for f in run.filters
        ]
    )


def score_frame(run: ScreenerRun) -> pd.DataFrame:
    """Score groups of one run."""
    return pd.DataFrame(
        [
            {
                "Group": g.label,
                "Weight": g.nominal_weight,
                "Effective weight": round(g.effective_weight, 1),
                "Points": round(g.points, 1),
                "Status": g.state,
            }
            for g in run.groups
        ]
    )


def failed_checks(run: ScreenerRun) -> list[str]:
    """Names of checks that failed or could not be evaluated.

    An untestable market-corrections check does not block, so it is not listed.
    """
    return [
        f.name
        for f in run.filters
        if f.passed is False or (f.passed is None and f.name != CORRECTIONS)
    ]


def comparison_frame(runs: list[ScreenerRun]) -> pd.DataFrame:
    """One row per ticker. Missing numbers become empty strings, not NaN."""
    rows = []
    for r in runs:
        bad = failed_checks(r)
        rows.append(
            {
                "Ticker": r.ticker,
                "State": r.state_label,
                "Score": f"{r.score.total:.1f}" if r.score else "",
                "Groups scored": f"{r.groups_scored}/6",
                "Checks passed": f"{sum(f.passed is True for f in r.filters)}"
                f"/{len(r.filters)}",
                "Failed checks": "; ".join(bad) if bad else "none",
                "Base weeks": str(r.best.weeks) if r.best else "",
                "Data": "synthetic" if r.synthetic else "real",
            }
        )
    return pd.DataFrame(rows)

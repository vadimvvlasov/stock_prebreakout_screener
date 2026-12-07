"""Table frames of screening runs, shared by notebooks 07 and 08.

Status is always text plus a marker, never colour alone. Marker and word are
joined by a no-break space so narrow columns do not split them.
"""

from __future__ import annotations

import pandas as pd

from _support.pipeline import ScreenerRun
from screener.domain.enums import CheckStatus
from screener.filters.mandatory import MandatoryCheck

RESULT_LABEL = {
    CheckStatus.PASSED: "✓\u00a0Pass",
    CheckStatus.FAILED: "✗\u00a0Fail",
    CheckStatus.UNKNOWN: "?\u00a0Unknown",
    CheckStatus.NOT_APPLICABLE: "–\u00a0Not applicable",
}


def check_rows(run: ScreenerRun) -> list[tuple[str, str, str]]:
    """``(numbered name, result label, reason)`` per check, in ADR-016 order."""
    return [
        (f"{i}. {c.name}", RESULT_LABEL[c.status], c.reason)
        for i, c in enumerate(run.checks, start=1)
    ]


def checks_frame(run: ScreenerRun) -> pd.DataFrame:
    """The nine mandatory checks of one run."""
    return pd.DataFrame(check_rows(run), columns=["Check", "Result", "Details"])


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


def _blocking(check: MandatoryCheck) -> bool:
    return check.status in (CheckStatus.FAILED, CheckStatus.UNKNOWN)


def failed_checks(run: ScreenerRun) -> list[str]:
    """Numbered names of checks that failed or had unknown input.

    A not-applicable corrections check does not block, so it is not listed.
    """
    return [
        name for (name, _, _), c in zip(check_rows(run), run.checks) if _blocking(c)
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
                "Checks passed": f"{sum(not _blocking(c) for c in r.checks)}"
                f"/{len(r.checks)}",
                "Failed checks": "; ".join(bad) if bad else "none",
                "Base weeks": str(r.best.weeks) if r.best else "",
                "Data": "synthetic" if r.synthetic else "real",
            }
        )
    return pd.DataFrame(rows)

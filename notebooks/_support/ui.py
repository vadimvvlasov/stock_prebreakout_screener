"""Shared marimo building blocks: synthetic-data banner and methodology.

Every chart or table built from synthetic prices carries a visible banner,
so mock data is never shown as if it were real.
"""

from __future__ import annotations

import marimo as mo

SYNTHETIC_TEXT = (
    "**Synthetic data.** No real market data for this ticker, so the "
    "prices below are generated. Shapes and numbers are illustrative only."
)


def synthetic_banner() -> object:
    """Warning callout that marks synthetic data."""
    return mo.callout(mo.md(SYNTHETIC_TEXT), kind="warn")


def with_data_label(element: object, *, synthetic: bool) -> object:
    """``element`` with the synthetic banner above it when needed."""
    if not synthetic:
        return element
    return mo.vstack([synthetic_banner(), element])


def header(title: str, summary: str, methodology: str) -> object:
    """Title and one-line summary, with the methodology folded away."""
    return mo.vstack(
        [
            mo.md(f"# {title}\n\n{summary}"),
            mo.accordion({"Methodology": mo.md(methodology)}),
        ]
    )

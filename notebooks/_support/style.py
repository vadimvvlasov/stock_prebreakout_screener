"""Shared chart palette and figure sizes for all notebooks.

One place for colours, so a swing high or a base window looks the same in
every notebook. Price-movement colours (UP/DOWN) are never reused to mean
candidate quality.
"""

from __future__ import annotations

from matplotlib.figure import Figure

from _support.helpers import add_synthetic_watermark

# Price movement
UP = "#1b7f5c"
DOWN = "#c2410c"

# Chart overlays
BASE = "#2563eb"
RESISTANCE = "#7c3aed"
IMPULSE = "#d97706"
MOVING_AVERAGE = "#475569"
BENCHMARK = "#0891b2"
HIGHLIGHT = "#ca8a04"
MUTED = "#64748b"
FAINT = "#cbd5e1"

# Mandatory check statuses; always shown with a marker too, never colour alone
CHECK_PASSED = "#0d9488"
CHECK_FAILED = "#b91c1c"
CHECK_UNKNOWN = "#f59e0b"
CHECK_NOT_APPLICABLE = FAINT
CHECK_MISSING = "#ffffff"

# Distinct colours for an unknown number of groups (clusters), cycled
CATEGORICAL = (
    "#2563eb",
    "#d97706",
    "#7c3aed",
    "#0891b2",
    "#db2777",
    "#65a30d",
    "#9333ea",
    "#0d9488",
)

# Figure sizes (width, height) in inches
FIG_PRICE = (14, 7)
FIG_TWO_PANEL = (14, 9)
FIG_STRIP = (14, 3.5)

GRID_ALPHA = 0.25


def finish_figure(fig: Figure, *, synthetic: bool) -> Figure:
    """Tight layout, plus the watermark when any input is synthetic."""
    fig.tight_layout()
    if synthetic:
        add_synthetic_watermark(fig)
    return fig

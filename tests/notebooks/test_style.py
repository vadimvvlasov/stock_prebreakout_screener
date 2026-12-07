"""Tests for the shared figure finishing of the notebooks."""

from __future__ import annotations

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
import pytest
from _support.style import finish_figure


@pytest.mark.parametrize(
    ("synthetic", "texts"), [(True, ["SYNTHETIC DATA"]), (False, [])]
)
def test_finish_figure_watermarks_only_synthetic_figures(synthetic, texts):
    fig, _ = plt.subplots()
    finish_figure(fig, synthetic=synthetic)
    assert [t.get_text() for t in fig.texts] == texts
    plt.close(fig)

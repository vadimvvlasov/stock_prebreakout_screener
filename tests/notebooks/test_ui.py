"""Tests for the shared marimo building blocks of the notebooks."""

from __future__ import annotations

import marimo as mo
from _support.ui import header, with_data_label


def test_real_data_element_is_returned_unchanged():
    element = mo.md("table")
    assert with_data_label(element, synthetic=False) is element


def test_synthetic_element_gets_visible_banner_above_it():
    html = with_data_label(mo.md("the table"), synthetic=True).text
    assert "Synthetic data" in html
    assert html.index("Synthetic data") < html.index("the table")


def test_header_folds_methodology_into_accordion():
    html = header("Title", "One line.", "Long method text").text
    assert "Title" in html
    assert "One line." in html
    assert "marimo-accordion" in html
    assert "Methodology" in html

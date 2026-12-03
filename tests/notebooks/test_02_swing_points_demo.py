"""Integration tests for 02_swing_points_demo.py notebook.

Tests verify:
- Notebook file exists and is valid Python
- Required imports are present (marimo, helpers, swing_points)
- Key widgets and cells are defined
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest


@pytest.fixture
def notebook_path() -> Path:
    """Path to the swing points demo notebook."""
    return Path("notebooks/02_swing_points_demo.py")


@pytest.fixture
def notebook_content(notebook_path: Path) -> str:
    """Read notebook file content."""
    return notebook_path.read_text()


@pytest.fixture
def notebook_ast(notebook_content: str) -> ast.Module:
    """Parse notebook as AST."""
    return ast.parse(notebook_content)


class TestNotebookStructure:
    """Tests for notebook file structure and validity."""

    def test_notebook_file_exists(self, notebook_path: Path) -> None:
        """WHEN notebook file is checked THEN it exists."""
        assert notebook_path.exists()
        assert notebook_path.is_file()

    def test_notebook_is_valid_python(self, notebook_content: str) -> None:
        """WHEN notebook is parsed THEN it is valid Python syntax."""
        # Should not raise SyntaxError
        ast.parse(notebook_content)

    def test_notebook_imports_marimo(self, notebook_ast: ast.Module) -> None:
        """WHEN notebook is parsed THEN it imports marimo."""
        imports = []
        for node in ast.walk(notebook_ast):
            if isinstance(node, ast.Import):
                imports.extend(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                if node.module:
                    imports.append(node.module)

        assert "marimo" in imports

    def test_notebook_imports_helpers(self, notebook_ast: ast.Module) -> None:
        """WHEN notebook is parsed THEN it imports from helpers."""
        imports = []
        for node in ast.walk(notebook_ast):
            if isinstance(node, ast.ImportFrom):
                if node.module:
                    imports.append(node.module)

        assert "helpers" in imports

    def test_notebook_imports_swing_points(self, notebook_ast: ast.Module) -> None:
        """WHEN notebook is parsed THEN it imports swing_points module."""
        imports = []
        for node in ast.walk(notebook_ast):
            if isinstance(node, ast.ImportFrom):
                if node.module and "swing_points" in node.module:
                    imports.append(node.module)

        assert any("swing_points" in imp for imp in imports)

    def test_notebook_has_app_definition(self, notebook_content: str) -> None:
        """WHEN notebook is checked THEN it defines marimo App."""
        assert "app = marimo.App" in notebook_content

    def test_notebook_has_app_cell_decorator(self, notebook_content: str) -> None:
        """WHEN notebook is checked THEN it uses @app.cell decorator."""
        assert "@app.cell" in notebook_content

    def test_notebook_defines_ticker_input(self, notebook_content: str) -> None:
        """WHEN notebook is checked THEN it defines ticker input widget."""
        assert "ticker_input" in notebook_content
        assert "mo.ui.text" in notebook_content

    def test_notebook_defines_lookback_slider(self, notebook_content: str) -> None:
        """WHEN notebook is checked THEN it defines lookback slider widget."""
        assert "lookback_slider" in notebook_content
        assert "mo.ui.slider" in notebook_content

    def test_notebook_calls_detect_swing_points(self, notebook_content: str) -> None:
        """WHEN notebook is checked THEN it calls detect_swing_points."""
        assert "detect_swing_points" in notebook_content

    def test_notebook_handles_synthetic_data(self, notebook_content: str) -> None:
        """WHEN notebook is checked THEN it handles synthetic data warning."""
        assert "synthetic" in notebook_content.lower()
        assert "mo.callout" in notebook_content

    def test_notebook_creates_matplotlib_figure(self, notebook_content: str) -> None:
        """WHEN notebook is checked THEN it creates matplotlib figures."""
        assert "plt.subplots" in notebook_content
        assert "ax." in notebook_content

    def test_notebook_has_documentation(self, notebook_content: str) -> None:
        """WHEN notebook is checked THEN it has docstring and markdown cells."""
        # Should have module docstring
        lines = notebook_content.split("\n")
        assert lines[0].startswith('"""')

        # Should have markdown cells
        assert "mo.md" in notebook_content


class TestNotebookImports:
    """Tests for specific imports used in the notebook."""

    def test_imports_load_ticker_data(self, notebook_content: str) -> None:
        """WHEN notebook is checked THEN it imports load_ticker_data."""
        assert "load_ticker_data" in notebook_content

    def test_imports_validate_ticker(self, notebook_content: str) -> None:
        """WHEN notebook is checked THEN it imports validate_ticker."""
        assert "validate_ticker" in notebook_content

    def test_imports_add_synthetic_watermark(self, notebook_content: str) -> None:
        """WHEN notebook is checked THEN it imports add_synthetic_watermark."""
        assert "add_synthetic_watermark" in notebook_content

    def test_imports_default_demo_ticker(self, notebook_content: str) -> None:
        """WHEN notebook is checked THEN it imports DEFAULT_DEMO_TICKER."""
        assert "DEFAULT_DEMO_TICKER" in notebook_content

    def test_imports_numpy(self, notebook_content: str) -> None:
        """WHEN notebook is checked THEN it imports numpy."""
        assert "import numpy" in notebook_content

    def test_imports_pandas(self, notebook_content: str) -> None:
        """WHEN notebook is checked THEN it imports pandas."""
        assert "import pandas" in notebook_content


class TestNotebookFunctionality:
    """Tests for notebook functional elements."""

    def test_resamples_to_weekly(self, notebook_content: str) -> None:
        """WHEN notebook is checked THEN it resamples data to weekly frequency."""
        assert "resample" in notebook_content
        assert "W-FRI" in notebook_content or "weekly" in notebook_content.lower()

    def test_handles_insufficient_data(self, notebook_content: str) -> None:
        """WHEN notebook is checked THEN it handles insufficient data case."""
        assert "insufficient" in notebook_content.lower() or "len(weekly_df) < 5" in notebook_content

    def test_annotates_swing_points(self, notebook_content: str) -> None:
        """WHEN notebook is checked THEN it annotates swing points."""
        assert "annotate" in notebook_content
        assert "confirm" in notebook_content.lower()

    def test_displays_swing_highs_and_lows(self, notebook_content: str) -> None:
        """WHEN notebook is checked THEN it displays both swing highs and lows."""
        assert "swing_highs" in notebook_content
        assert "swing_lows" in notebook_content

    def test_uses_lookback_parameter(self, notebook_content: str) -> None:
        """WHEN notebook is checked THEN it uses lookback parameter."""
        assert "lookback" in notebook_content
        # Should use lookback to limit displayed points
        assert "-lookback" in notebook_content or "[-lookback" in notebook_content

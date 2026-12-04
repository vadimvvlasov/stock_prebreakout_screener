"""Integration tests for notebook structure and imports.

These tests verify that all 8 notebooks exist, parse as valid Python,
and import the expected modules. They do NOT execute the notebooks
(which would require the marimo runtime).
"""

import ast
from pathlib import Path

import pytest

# The 8 notebook files in the notebooks/ directory
NOTEBOOK_FILES = [
    "01_data_quality_explorer.py",
    "02_swing_points_demo.py",
    "03_resistance_clustering.py",
    "04_base_detection.py",
    "05_prior_impulse_analysis.py",
    "06_rs_line_analysis.py",
    "07_full_screener_demo.py",
    "08_multi_stock_comparison.py",
]


@pytest.mark.parametrize("notebook_name", NOTEBOOK_FILES)
def test_notebook_file_exists(notebook_name):
    """WHEN notebook is requested THEN file exists in notebooks/ directory."""
    notebook_path = Path("notebooks") / notebook_name
    assert notebook_path.exists(), f"Notebook {notebook_name} does not exist"
    assert notebook_path.is_file(), f"{notebook_name} is not a file"


@pytest.mark.parametrize("notebook_name", NOTEBOOK_FILES)
def test_notebook_parses_as_valid_python(notebook_name):
    """WHEN notebook is loaded THEN it parses as valid Python."""
    notebook_path = Path("notebooks") / notebook_name

    with open(notebook_path) as f:
        content = f.read()

    # This will raise SyntaxError if the notebook is not valid Python
    tree = ast.parse(content, filename=str(notebook_path))

    # Verify we got a valid AST
    assert isinstance(tree, ast.Module)


@pytest.mark.parametrize("notebook_name", NOTEBOOK_FILES)
def test_notebook_imports_marimo(notebook_name):
    """WHEN notebook is loaded THEN it imports marimo."""
    notebook_path = Path("notebooks") / notebook_name

    with open(notebook_path) as f:
        content = f.read()

    tree = ast.parse(content)

    # Find all import statements
    imports = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imports.append(alias.name)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imports.append(node.module)

    # Check that marimo is imported
    assert "marimo" in imports, f"{notebook_name} does not import marimo"


@pytest.mark.parametrize("notebook_name", NOTEBOOK_FILES)
def test_notebook_imports_from_screener_modules(notebook_name):
    """WHEN notebook is loaded THEN it imports from src/screener/ modules."""
    notebook_path = Path("notebooks") / notebook_name

    with open(notebook_path) as f:
        content = f.read()

    tree = ast.parse(content)

    # Find all import statements that reference screener modules
    # Notebooks use "from src.screener..." imports
    screener_imports = []
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.ImportFrom)
            and node.module
            and (
                node.module.startswith("src.screener.")
                or node.module.startswith("screener.")
            )
        ):
            screener_imports.append(node.module)

    # Each notebook should import at least one screener module
    assert len(screener_imports) > 0, (
        f"{notebook_name} does not import any screener modules"
    )


@pytest.mark.parametrize("notebook_name", NOTEBOOK_FILES)
def test_notebook_imports_from_helpers(notebook_name):
    """WHEN notebook is loaded THEN it imports from notebooks/helpers."""
    notebook_path = Path("notebooks") / notebook_name

    with open(notebook_path) as f:
        content = f.read()

    tree = ast.parse(content)

    # Find all import statements that reference helpers
    # Notebooks use relative imports like "from helpers import ..."
    # since they modify sys.path to add project root
    helper_imports = []
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.ImportFrom)
            and node.module
            and (
                node.module == "helpers" or node.module.startswith("notebooks.helpers")
            )
        ):
            helper_imports.append(node.module)

    # Each notebook should import from helpers
    # (they use load_ticker_data, validate_ticker, etc.)
    assert len(helper_imports) > 0, (
        f"{notebook_name} does not import from helpers or notebooks.helpers"
    )


def test_all_notebooks_present():
    """WHEN notebooks are created THEN all 8 notebooks exist."""
    notebooks_dir = Path("notebooks")

    assert notebooks_dir.exists(), "notebooks/ directory does not exist"
    assert notebooks_dir.is_dir(), "notebooks/ is not a directory"

    # Check each expected notebook file exists
    for notebook_name in NOTEBOOK_FILES:
        notebook_path = notebooks_dir / notebook_name
        assert notebook_path.exists(), f"Missing notebook: {notebook_name}"

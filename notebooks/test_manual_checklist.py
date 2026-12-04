#!/usr/bin/env python3
"""Manual testing helper for notebooks.

This script validates aspects of notebooks that can be automated:
- File exists and is valid Python
- Imports marimo and helpers
- Opens without syntax errors
"""
import ast
import sys
from pathlib import Path

# List of all notebooks to test
NOTEBOOKS = [
    "01_data_quality_explorer.py",
    "02_swing_points_demo.py",
    "03_resistance_clustering.py",
    "04_base_detection.py",
    "05_prior_impulse_analysis.py",
    "06_rs_line_analysis.py",
    "07_full_screener_demo.py",
    "08_multi_stock_comparison.py",
]


def test_notebook_structure(notebook_path: Path) -> dict:
    """Test notebook structure and imports."""
    results = {
        "exists": False,
        "valid_python": False,
        "imports_marimo": False,
        "imports_helpers": False,
        "has_widgets": False,
        "has_synthetic_check": False,
        "errors": [],
    }

    # Check if file exists
    if not notebook_path.exists():
        results["errors"].append(f"File not found: {notebook_path}")
        return results

    results["exists"] = True

    # Read file content
    try:
        content = notebook_path.read_text()
    except Exception as e:
        results["errors"].append(f"Cannot read file: {e}")
        return results

    # Check if valid Python
    try:
        tree = ast.parse(content)
        results["valid_python"] = True
    except SyntaxError as e:
        results["errors"].append(f"Syntax error: {e}")
        return results

    # Check imports
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name == "marimo":
                    results["imports_marimo"] = True
        elif isinstance(node, ast.ImportFrom):
            if node.module == "helpers":
                results["imports_helpers"] = True

    # Check for UI widgets (mo.ui.)
    if "mo.ui." in content:
        results["has_widgets"] = True

    # Check for synthetic data handling
    if "synthetic" in content.lower() and ("callout" in content or "warn" in content):
        results["has_synthetic_check"] = True

    return results


def main():
    """Run tests on all notebooks."""
    notebooks_dir = Path(__file__).parent
    print("=" * 70)
    print("NOTEBOOK STRUCTURE VALIDATION")
    print("=" * 70)
    print()

    all_passed = True
    summary = []

    for notebook_name in NOTEBOOKS:
        notebook_path = notebooks_dir / notebook_name
        print(f"Testing: {notebook_name}")
        print("-" * 70)

        results = test_notebook_structure(notebook_path)

        # Display results
        status_items = [
            ("Exists", results["exists"]),
            ("Valid Python", results["valid_python"]),
            ("Imports marimo", results["imports_marimo"]),
            ("Imports helpers", results["imports_helpers"]),
            ("Has UI widgets", results["has_widgets"]),
            ("Synthetic check", results["has_synthetic_check"]),
        ]

        for label, passed in status_items:
            status = "✓ PASS" if passed else "✗ FAIL"
            print(f"  {label:20s}: {status}")

        if results["errors"]:
            print("\n  Errors:")
            for error in results["errors"]:
                print(f"    - {error}")

        # Determine overall status
        required_checks = [
            results["exists"],
            results["valid_python"],
            results["imports_marimo"],
            results["imports_helpers"],
        ]
        notebook_passed = all(required_checks)

        if not notebook_passed:
            all_passed = False

        summary.append((notebook_name, notebook_passed))
        print()

    # Print summary
    print("=" * 70)
    print("SUMMARY")
    print("=" * 70)
    for name, passed in summary:
        status = "✓ PASS" if passed else "✗ FAIL"
        print(f"  {name:40s}: {status}")

    print()
    total = len(summary)
    passed_count = sum(1 for _, passed in summary if passed)
    print(f"Total: {passed_count}/{total} notebooks passed structure validation")

    if not all_passed:
        sys.exit(1)


if __name__ == "__main__":
    main()

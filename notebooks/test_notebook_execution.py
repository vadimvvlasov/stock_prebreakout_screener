#!/usr/bin/env python3
"""Test notebook execution with marimo run command.

This script tests if notebooks can execute without errors using marimo run.
"""
import subprocess
import sys
import time
from pathlib import Path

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


def test_notebook_runs(notebook_path: Path, timeout: int = 30) -> tuple[bool, str]:
    """Test if a notebook can run without errors.
    
    Args:
        notebook_path: Path to the notebook
        timeout: Maximum time to wait for execution
        
    Returns:
        Tuple of (success, error_message)
    """
    try:
        # Run notebook with marimo run (non-interactive mode)
        result = subprocess.run(
            ["uv", "run", "marimo", "run", str(notebook_path)],
            capture_output=True,
            text=True,
            timeout=timeout,
            cwd=notebook_path.parent.parent,
        )
        
        # Check for errors in stderr
        stderr_lower = result.stderr.lower()
        
        # Ignore common warnings
        ignored_warnings = [
            "virtual_env",
            "gpu stats",
            "nvidia-smi",
            "rocm-smi",
        ]
        
        # Filter out ignored warnings
        error_lines = []
        for line in result.stderr.split("\n"):
            line_lower = line.lower()
            if any(warning in line_lower for warning in ignored_warnings):
                continue
            if "error" in line_lower or "traceback" in line_lower:
                error_lines.append(line)
        
        if error_lines:
            return False, "\n".join(error_lines)
        
        return True, ""
        
    except subprocess.TimeoutExpired:
        return False, f"Execution timeout after {timeout} seconds"
    except Exception as e:
        return False, str(e)


def main():
    """Test all notebooks for execution."""
    notebooks_dir = Path(__file__).parent
    print("=" * 70)
    print("NOTEBOOK EXECUTION TEST (with synthetic data)")
    print("=" * 70)
    print()
    
    results = []
    
    for notebook_name in NOTEBOOKS:
        notebook_path = notebooks_dir / notebook_name
        print(f"Testing: {notebook_name}")
        print("-" * 70)
        
        if not notebook_path.exists():
            print("  ✗ FAIL: File not found")
            results.append((notebook_name, False))
            print()
            continue
        
        success, error = test_notebook_runs(notebook_path)
        
        if success:
            print("  ✓ PASS: Notebook executes without errors")
            results.append((notebook_name, True))
        else:
            print("  ✗ FAIL: Execution errors detected")
            if error:
                print(f"  Error: {error}")
            results.append((notebook_name, False))
        
        print()
        time.sleep(1)  # Brief pause between tests
    
    # Print summary
    print("=" * 70)
    print("SUMMARY")
    print("=" * 70)
    for name, passed in results:
        status = "✓ PASS" if passed else "✗ FAIL"
        print(f"  {name:40s}: {status}")
    
    print()
    passed_count = sum(1 for _, passed in results if passed)
    total = len(results)
    print(f"Total: {passed_count}/{total} notebooks passed execution test")
    
    if passed_count < total:
        sys.exit(1)


if __name__ == "__main__":
    main()

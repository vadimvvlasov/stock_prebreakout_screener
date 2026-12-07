"""Run every notebook headless and check that all cells execute.

Notebooks run on synthetic data and never touch the network.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

NOTEBOOKS_DIR = Path("notebooks")
NOTEBOOKS = sorted(NOTEBOOKS_DIR.glob("0[1-8]_*.py"))
TIMEOUT_SECONDS = 120


@pytest.mark.parametrize("notebook", NOTEBOOKS, ids=lambda p: p.stem)
def test_notebook_runs_headless(notebook: Path) -> None:
    """WHEN a notebook is run as a script THEN it exits cleanly."""
    result = subprocess.run(
        [sys.executable, str(notebook)],
        capture_output=True,
        text=True,
        timeout=TIMEOUT_SECONDS,
        check=False,
        env={**os.environ, "SCREENER_NOTEBOOKS_OFFLINE": "1"},
    )
    assert result.returncode == 0, result.stderr[-2000:]

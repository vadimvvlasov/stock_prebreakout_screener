import ast
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[2] / "src" / "screener"
DOMAIN = ("features", "filters", "execution", "universe", "data", "calendars", "domain")
ALLOWED_SCREENER = {"api", "services"}
FORBIDDEN_EXTERNAL = {"yfinance", "pandas", "numpy"}


def _imports(path: Path) -> list[str]:
    """Dotted module names imported by a file (``from a import b`` gives ``a.b``)."""
    names = []
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            names += [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            names += [node.module] + [f"{node.module}.{a.name}" for a in node.names]
    return names


def api_violations(api_dir: Path) -> list[str]:
    found = []
    for path in sorted(api_dir.rglob("*.py")):
        for name in _imports(path):
            parts = name.split(".")
            bad_screener = (
                parts[0] == "screener" and len(parts) > 1 and parts[1] not in ALLOWED_SCREENER
            )
            if bad_screener or parts[0] in FORBIDDEN_EXTERNAL:
                found.append(f"{path.name}: {name}")
    return found


def reverse_violations(src_dir: Path) -> list[str]:
    found = []
    for package in DOMAIN:
        for path in sorted((src_dir / package).rglob("*.py")):
            for name in _imports(path):
                if name == "screener.api" or name.startswith("screener.api."):
                    found.append(f"{package}/{path.name}: {name}")
    return found


def test_api_package_imports_no_domain_or_trading_libraries():
    assert api_violations(SRC / "api") == []


def test_domain_packages_do_not_import_api():
    assert reverse_violations(SRC) == []


@pytest.mark.parametrize(
    "source",
    [
        "import screener.features.swings",
        "from screener.filters import x",
        "from screener import execution",
        "import yfinance",
        "import pandas as pd",
        "from numpy import array",
    ],
)
def test_checker_flags_forbidden_api_imports(tmp_path, source):
    (tmp_path / "bad.py").write_text(source + "\n")
    assert api_violations(tmp_path) != []


@pytest.mark.parametrize(
    "source",
    ["from screener.api.errors import X", "import screener.services.runs", "from fastapi import FastAPI"],
)
def test_checker_allows_api_and_services_imports(tmp_path, source):
    (tmp_path / "ok.py").write_text(source + "\n")
    assert api_violations(tmp_path) == []


def test_checker_flags_domain_importing_api(tmp_path):
    (tmp_path / "features").mkdir()
    (tmp_path / "features" / "x.py").write_text("from screener.api import app\n")
    for package in DOMAIN[1:]:
        (tmp_path / package).mkdir()
    assert reverse_violations(tmp_path) == [
        "features/x.py: screener.api",
        "features/x.py: screener.api.app",
    ]


SERVICES_FORBIDDEN = {"fastapi", "starlette", "psycopg", "yfinance"}


def services_violations(services_dir: Path) -> list[str]:
    found = []
    for path in sorted(services_dir.rglob("*.py")):
        for name in _imports(path):
            parts = name.split(".")
            bad_screener = len(parts) > 1 and parts[0] == "screener" and parts[1] == "api"
            if bad_screener or parts[0] in SERVICES_FORBIDDEN:
                found.append(f"{path.name}: {name}")
    return found


def services_reverse_violations(src_dir: Path) -> list[str]:
    found = []
    for package in DOMAIN:
        for path in sorted((src_dir / package).rglob("*.py")):
            for name in _imports(path):
                if name == "screener.services" or name.startswith("screener.services."):
                    found.append(f"{package}/{path.name}: {name}")
    return found


def test_services_package_imports_no_http_db_or_provider_libraries():
    assert services_violations(SRC / "services") == []


def test_domain_packages_do_not_import_services():
    assert services_reverse_violations(SRC) == []


@pytest.mark.parametrize(
    "source",
    ["import fastapi", "from starlette.requests import Request", "import psycopg", "import yfinance", "from screener.api import app"],
)
def test_checker_flags_forbidden_services_imports(tmp_path, source):
    (tmp_path / "bad.py").write_text(source + "\n")
    assert services_violations(tmp_path) != []


def test_checker_allows_services_importing_domain(tmp_path):
    (tmp_path / "ok.py").write_text("from screener.data.snapshot_verify import verify\n")
    assert services_violations(tmp_path) == []


def test_checker_flags_domain_importing_services(tmp_path):
    for package in DOMAIN:
        (tmp_path / package).mkdir()
    (tmp_path / "data" / "x.py").write_text("from screener.services import runs\n")
    assert services_reverse_violations(tmp_path) == [
        "data/x.py: screener.services",
        "data/x.py: screener.services.runs",
    ]

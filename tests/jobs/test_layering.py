import ast
from pathlib import Path

SRC = Path(__file__).resolve().parents[2] / "src" / "screener"
ALLOWED = {"db", "jobs", "worker"}
OTHERS = [p.name for p in SRC.iterdir() if p.is_dir() and p.name not in ALLOWED | {"__pycache__"}]


def _imports(path: Path) -> list[str]:
    names = []
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            names += [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            names += [node.module] + [f"{node.module}.{a.name}" for a in node.names]
    return names


def test_psycopg_is_imported_only_under_db_jobs_worker():
    offenders = [
        str(p.relative_to(SRC))
        for p in SRC.rglob("*.py")
        if p.relative_to(SRC).parts[0] not in ALLOWED
        and any(n.split(".")[0] in {"psycopg", "psycopg_pool"} for n in _imports(p))
    ]
    assert offenders == []


def test_other_packages_do_not_import_db_jobs_or_worker():
    offenders = []
    for package in OTHERS:
        for path in (SRC / package).rglob("*.py"):
            for name in _imports(path):
                parts = name.split(".")
                if parts[0] == "screener" and len(parts) > 1 and parts[1] in ALLOWED:
                    offenders.append(f"{package}/{path.name}: {name}")
    assert offenders == []


def test_checked_packages_exist():
    assert {"services", "domain"} <= set(OTHERS)

from screener.db.connection import connection_source
from screener.worker.main import main


def test_main_without_database_url_exits_2(monkeypatch, capsys):
    monkeypatch.delenv("SCREENER_DATABASE_URL", raising=False)
    assert main([]) == 2
    assert "SCREENER_DATABASE_URL" in capsys.readouterr().err


def test_main_empty_setting_exits_2_instead_of_defaulting(monkeypatch, capsys):
    monkeypatch.setenv("SCREENER_DATABASE_URL", "postgresql://x/y")
    monkeypatch.setenv("SCREENER_WORKER_CONCURRENCY", "")
    assert main(["run"]) == 2
    assert "SCREENER_WORKER_CONCURRENCY" in capsys.readouterr().err


def test_migrate_command_applies_migrations(blank_db_url, monkeypatch, capsys):
    monkeypatch.setenv("SCREENER_DATABASE_URL", blank_db_url)
    assert main(["migrate"]) == 0
    with connection_source(blank_db_url)() as conn:
        rows = conn.execute("SELECT version FROM schema_version ORDER BY version").fetchall()
    assert rows == [(1,), (2,), (3,), (4,), (5,), (6,)]

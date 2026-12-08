from screener.api import main


def test_export_openapi_writes_file(tmp_path):
    out = tmp_path / "openapi.json"
    assert main.main(["export-openapi", "--output", str(out)]) == 0
    assert out.read_text(encoding="utf-8").startswith("{\n")


def test_invalid_port_fails_with_message_naming_variable(monkeypatch, capsys):
    monkeypatch.setenv("SCREENER_PORT", "not-a-port")
    assert main.main([]) == 2
    assert "SCREENER_PORT" in capsys.readouterr().err


def test_serve_passes_configured_host_and_port(monkeypatch):
    calls = {}
    monkeypatch.setenv("SCREENER_PORT", "9123")
    monkeypatch.setattr(main.uvicorn, "run", lambda app, **kw: calls.update(kw))
    assert main.main([]) == 0
    assert calls["host"] == "127.0.0.1"
    assert calls["port"] == 9123

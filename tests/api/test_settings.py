import pytest

from screener.api.settings import Settings, SettingsError


def test_from_env_empty_uses_defaults():
    settings = Settings.from_env({})
    assert settings == Settings(cors_origins=(), log_level="INFO", host="127.0.0.1", port=8000)


def test_from_env_reads_all_variables():
    settings = Settings.from_env(
        {
            "SCREENER_CORS_ORIGINS": "http://a.test, http://b.test",
            "SCREENER_LOG_LEVEL": "debug",
            "SCREENER_HOST": "0.0.0.0",
            "SCREENER_PORT": "9001",
        }
    )
    assert settings.cors_origins == ("http://a.test", "http://b.test")
    assert settings.log_level == "DEBUG"
    assert settings.host == "0.0.0.0"
    assert settings.port == 9001


@pytest.mark.parametrize("value", ["abc", " 80x", "0", "65536", "-1", "8.5"])
def test_from_env_invalid_port_names_variable(value):
    with pytest.raises(SettingsError, match="SCREENER_PORT"):
        Settings.from_env({"SCREENER_PORT": value})


def test_from_env_port_boundaries_accepted():
    assert Settings.from_env({"SCREENER_PORT": "1"}).port == 1
    assert Settings.from_env({"SCREENER_PORT": "65535"}).port == 65535


def test_from_env_invalid_log_level_names_variable():
    with pytest.raises(SettingsError, match="SCREENER_LOG_LEVEL"):
        Settings.from_env({"SCREENER_LOG_LEVEL": "loud"})


def test_from_env_health_settings_default_to_3_and_30_seconds():
    settings = Settings.from_env({})
    assert (settings.health_probe_timeout_seconds, settings.worker_stale_after_seconds) == (3, 30)


def test_from_env_reads_health_settings():
    settings = Settings.from_env(
        {
            "SCREENER_HEALTH_PROBE_TIMEOUT_SECONDS": "5",
            "SCREENER_WORKER_STALE_AFTER_SECONDS": "1",
        }
    )
    assert (settings.health_probe_timeout_seconds, settings.worker_stale_after_seconds) == (5, 1)


@pytest.mark.parametrize(
    "name", ["SCREENER_HEALTH_PROBE_TIMEOUT_SECONDS", "SCREENER_WORKER_STALE_AFTER_SECONDS"]
)
@pytest.mark.parametrize("value", ["0", "-1", "abc", "2.5"])
def test_from_env_invalid_health_setting_names_variable(name, value):
    with pytest.raises(SettingsError, match=name):
        Settings.from_env({name: value})

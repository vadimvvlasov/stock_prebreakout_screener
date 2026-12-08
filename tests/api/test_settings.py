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

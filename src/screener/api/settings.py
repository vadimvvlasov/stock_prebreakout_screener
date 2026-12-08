"""API settings read from ``SCREENER_*`` environment variables."""

from collections.abc import Mapping
from dataclasses import dataclass

PREFIX = "SCREENER_"
LOG_LEVELS = ("DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL")


class SettingsError(ValueError):
    """An environment variable has an invalid value. The message names it."""


@dataclass(frozen=True)
class Settings:
    cors_origins: tuple[str, ...] = ()
    log_level: str = "INFO"
    host: str = "127.0.0.1"
    port: int = 8000

    @classmethod
    def from_env(cls, environ: Mapping[str, str]) -> "Settings":
        defaults = cls()
        return cls(
            cors_origins=_origins(environ.get(PREFIX + "CORS_ORIGINS", "")),
            log_level=_log_level(environ.get(PREFIX + "LOG_LEVEL")) or defaults.log_level,
            host=environ.get(PREFIX + "HOST") or defaults.host,
            port=_port(environ.get(PREFIX + "PORT"), defaults.port),
        )


def _origins(raw: str) -> tuple[str, ...]:
    return tuple(part.strip() for part in raw.split(",") if part.strip())


def _log_level(raw: str | None) -> str | None:
    if not raw:
        return None
    level = raw.strip().upper()
    if level not in LOG_LEVELS:
        raise SettingsError(
            f"{PREFIX}LOG_LEVEL must be one of {', '.join(LOG_LEVELS)}, got {raw!r}"
        )
    return level


def _port(raw: str | None, default: int) -> int:
    if not raw:
        return default
    try:
        port = int(raw)
    except ValueError:
        raise SettingsError(f"{PREFIX}PORT must be an integer, got {raw!r}") from None
    if not 1 <= port <= 65535:
        raise SettingsError(f"{PREFIX}PORT must be between 1 and 65535, got {raw!r}")
    return port

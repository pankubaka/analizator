"""Process-wide settings loaded from environment variables / `.env`."""

from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore", env_ignore_empty=True)

    # Discord
    discord_token: str = ""
    discord_client_id: str = ""
    discord_client_secret: str = ""
    # When set, slash commands are synced instantly to this guild (handy while developing).
    dev_guild_id: int | None = None

    # Storage
    data_dir: Path = Path("data")

    # Web panel
    web_enabled: bool = True
    web_host: str = "0.0.0.0"
    web_port: int = 8080
    # Public base URL of the panel, used for the OAuth2 redirect and badge links.
    public_url: str = "http://localhost:8080"
    session_secret: str = Field(default="change-me", min_length=8)

    # Encrypts stored third-party tokens (Nintendo). Generate with:
    #   uv run python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
    encryption_key: str = ""

    # Integrations (all optional; features switch off when a key is missing)
    anthropic_api_key: str = ""
    ai_model: str = "claude-opus-5-5"
    twitch_client_id: str = ""
    twitch_client_secret: str = ""
    youtube_api_key: str = ""

    # Polling intervals (seconds)
    feed_poll_interval: int = 300
    nintendo_refresh_interval: int = 6 * 3600

    @property
    def db_path(self) -> Path:
        return self.data_dir / "gamebot.db"


@lru_cache
def get_settings() -> Settings:
    return Settings()

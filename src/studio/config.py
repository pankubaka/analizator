from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="STUDIO_", env_file=".env", extra="ignore")

    data_dir: Path = Path.home() / ".vra"
    db_name: str = "studio.db"
    host: str = "127.0.0.1"
    port: int = 8765

    # How the assistants reach Claude:
    # - claude_code: the `claude` CLI (Claude Code) signed in with Kuba's Claude subscription;
    # - api: Claude API billed per token (`ant auth login` or ANTHROPIC_API_KEY);
    # - auto: claude_code when the `claude` command is installed, otherwise api.
    llm_backend: Literal["auto", "claude_code", "api"] = "auto"
    claude_bin: str = "claude"
    claude_timeout_s: int = 600
    anthropic_api_key: SecretStr | None = Field(default=None, validation_alias="ANTHROPIC_API_KEY")

    model: str = "claude-sonnet-5-5"
    research_max_searches: int = 5
    # USD per million tokens (input, output) and per web search, for the UI cost estimate.
    price_input_per_mtok: float = 2.0
    price_output_per_mtok: float = 10.0
    price_per_search: float = 0.01

    @property
    def db_path(self) -> Path:
        return self.data_dir.expanduser() / self.db_name

    @property
    def db_url(self) -> str:
        return f"sqlite:///{self.db_path}"


settings = Settings()

"""Application settings loaded from environment variables and `.env`."""

from __future__ import annotations

from enum import StrEnum
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import AliasChoices, BaseModel, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Platform(StrEnum):
    youtube = "youtube"
    instagram = "instagram"
    facebook = "facebook"
    tiktok = "tiktok"
    other = "other"


class Format(StrEnum):
    """Content format: long-form video or short vertical reel."""

    video = "video"
    reel = "reel"


SHORT_FORM_PLATFORMS = {Platform.instagram, Platform.facebook, Platform.tiktok}


def _env(name: str) -> AliasChoices:
    return AliasChoices(name, name.lower())


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    anthropic_api_key: str = Field("", validation_alias=_env("ANTHROPIC_API_KEY"))
    model: str = Field("claude-sonnet-5-5", validation_alias=_env("VRA_MODEL"))
    # Diagnoses via `claude -p` (Claude subscription, default) or the Anthropic API (needs a key).
    llm_backend: Literal["claude-code", "api"] = Field(
        "claude-code", validation_alias=_env("VRA_LLM_BACKEND")
    )
    claude_bin: str = Field("claude", validation_alias=_env("VRA_CLAUDE_BIN"))
    # Thinking depth / spend for diagnoses: low | medium | high | xhigh | max
    effort: str = Field("medium", validation_alias=_env("VRA_EFFORT"))
    profiles_dir: Path = Field(Path("./config/profiles"), validation_alias=_env("VRA_PROFILES_DIR"))
    data_dir: Path = Field(Path("./data"), validation_alias=_env("VRA_DATA_DIR"))
    # Open the report in the default browser when an analysis finishes.
    open_reports: bool = Field(True, validation_alias=_env("VRA_OPEN_REPORTS"))
    # The creator's own hook ideas, suggested as alternatives in the hook diagnosis.
    hooks_file: Path = Field(Path("~/.vra/hooks.md"), validation_alias=_env("VRA_HOOKS_FILE"))

    # "auto" -> large-v3 on GPU, small on CPU
    whisper_model: str = Field("auto", validation_alias=_env("VRA_WHISPER_MODEL"))
    whisper_device: str = Field("auto", validation_alias=_env("VRA_WHISPER_DEVICE"))
    whisper_language: str | None = Field(None, validation_alias=_env("VRA_WHISPER_LANGUAGE"))

    google_client_secrets: Path = Field(
        Path("~/.vra/client_secret.json"), validation_alias=_env("GOOGLE_CLIENT_SECRETS")
    )
    meta_access_token: str = Field("", validation_alias=_env("META_ACCESS_TOKEN"))
    meta_ig_user_id: str = Field("", validation_alias=_env("META_IG_USER_ID"))
    meta_page_id: str = Field("", validation_alias=_env("META_PAGE_ID"))
    meta_graph_version: str = Field("v25.0", validation_alias=_env("META_GRAPH_VERSION"))

    # OCR runs on every n-th index frame (1 = all frames)
    ocr_stride: int = Field(1, ge=1, validation_alias=_env("VRA_OCR_STRIDE"))

    @property
    def vra_home(self) -> Path:
        return Path("~/.vra").expanduser()

    @property
    def db_path(self) -> Path:
        return self.data_dir / "vra.sqlite"

    def analysis_dir(self, analysis_id: str) -> Path:
        return self.data_dir / analysis_id


class FormatProfile(BaseModel):
    """Per-format thresholds (SPEC 3.1-3.4)."""

    grid_step_s: float
    index_frame_step_s: float
    event_frame_step_s: float
    event_window_pad_s: float
    max_frames_per_window: int = 10
    frame_long_side_px: int = 768
    drop_k: float = 2.0
    min_drop_pp: float
    min_spike_pp: float
    merge_gap_s: float
    plateau_slope_factor: float = 0.5
    min_plateau_s: float
    max_plateaus: int = 2
    max_events: int
    hook_checkpoints_s: tuple[float, ...]
    hook_max_s: float
    hook_fraction: float = 0.15
    ending_max_s: float
    ending_fraction: float
    transcript_lookback_s: float = 15.0


PROFILES: dict[Format, FormatProfile] = {
    Format.video: FormatProfile(
        grid_step_s=1.0,
        index_frame_step_s=1.0,
        event_frame_step_s=0.5,
        event_window_pad_s=5.0,
        min_drop_pp=2.0,
        min_spike_pp=1.0,
        merge_gap_s=2.0,
        min_plateau_s=20.0,
        max_events=8,
        hook_checkpoints_s=(3.0, 10.0, 30.0),
        hook_max_s=30.0,
        ending_max_s=30.0,
        ending_fraction=0.05,
    ),
    Format.reel: FormatProfile(
        grid_step_s=0.25,
        index_frame_step_s=0.5,
        event_frame_step_s=0.25,
        event_window_pad_s=2.0,
        min_drop_pp=4.0,
        min_spike_pp=2.0,
        merge_gap_s=0.5,
        min_plateau_s=3.0,
        max_events=4,
        hook_checkpoints_s=(1.0, 3.0),
        hook_max_s=5.0,
        ending_max_s=5.0,
        ending_fraction=0.1,
    ),
}


def resolve_format(platform: Platform, duration_s: float | None, vertical: bool | None) -> Format:
    """Pick the analysis profile: short-form platforms and short vertical clips are reels."""
    if platform in SHORT_FORM_PLATFORMS:
        return Format.reel
    if vertical and duration_s is not None and duration_s <= 180:
        return Format.reel
    return Format.video


@lru_cache
def get_settings() -> Settings:
    return Settings()

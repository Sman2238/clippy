"""All configuration. Values come from the environment or <root>/.env; nothing secret has a default."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

ROOT = Path(__file__).resolve().parent.parent
CsvInts = Annotated[list[int], NoDecode]
CsvStrs = Annotated[list[str], NoDecode]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ROOT / ".env", env_ignore_empty=True, extra="ignore")

    # --- credentials
    anthropic_api_key: SecretStr | None = None
    telegram_bot_token: SecretStr | None = None
    discord_bot_token: SecretStr | None = None
    link_signing_key: SecretStr | None = None

    # --- access control (empty list == nobody)
    telegram_allowed_users: CsvInts = []
    discord_enabled: bool = False
    discord_allowed_users: CsvInts = []
    discord_allowed_guilds: CsvInts = []
    # "discord:55=telegram:123" makes both accounts share jobs and memory
    owner_links: CsvStrs = []

    # --- infrastructure
    database_url: str = "postgresql+psycopg://autoclipper@127.0.0.1:5440/autoclipper"
    redis_url: str = "redis://127.0.0.1:6390/0"
    storage_dir: Path = ROOT / "storage"
    logs_dir: Path = ROOT / "logs"
    models_dir: Path = ROOT / "models"
    assets_dir: Path = ROOT / "assets"
    # extra read-only directories users may reference videos from
    allowed_media_dirs: CsvStrs = []

    # --- Telegram transport. Cloud API limits are 20 MB down / 50 MB up; a self-hosted
    # Bot API server raises both to 2000 MB.
    telegram_api_base: str | None = None
    telegram_max_download_mb: int = 20
    telegram_max_upload_mb: int = 49
    discord_max_upload_mb: int = 9

    # --- signed download links (off unless a public base URL is set)
    public_base_url: str | None = None
    link_bind_host: str = "127.0.0.1"
    link_bind_port: int = 8765
    link_ttl_hours: int = 48

    # --- Claude
    claude_model: str = "claude-haiku-5-5"      # the cheapest; everything except scripts if a writer is set
    claude_writer_model: str | None = None      # a stronger model only for writing and judging scripts
    claude_effort: Literal["low", "medium", "high", "xhigh", "max"] = "medium"
    claude_review_effort: Literal["low", "medium", "high", "xhigh", "max"] = "low"
    daily_budget_usd: float = 10.0
    job_budget_usd: float = 3.0
    agent_max_turns: int = 12

    # --- speech
    whisper_model: str = "auto"
    whisper_compute_type: str = "auto"
    whisper_language: str | None = None
    diarization_enabled: bool = True

    # --- narration for story mode when only a script is given. "local" is free and offline; the others bill your account.
    tts_provider: Literal["local", "elevenlabs", "openai"] = "local"
    tts_voice: str | None = None
    elevenlabs_api_key: SecretStr | None = None
    elevenlabs_model: str = "eleven_multilingual_v2"
    elevenlabs_base_url: str = "https://api.elevenlabs.io"
    openai_api_key: SecretStr | None = None
    openai_tts_model: str = "gpt-4o-mini-tts"
    openai_base_url: str = "https://api.openai.com"
    tts_usd_per_1k_chars: float = Field(0.30, ge=0)  # estimate for hosted voices, counted against the daily budget; set it to your plan's rate
    max_narration_minutes: float = 10
    story_bitrate_mbps: float = Field(14, ge=4, le=20)
    story_auto_start: bool = True  # narration arriving while unused gameplay is waiting starts a story right away

    # --- autonomous videos: where pictures come from, in this order. Sources without a key or budget are skipped.
    visual_sources: CsvStrs = ["scenes", "library", "stock", "generated"]  # free ones first
    scene_renderer: Literal["browser", "blender"] = "browser"  # who draws the 3D scenes; blender = blocky characters, still being extended
    blender_python: str = ""                      # Python with the bpy package; empty = models_dir/blender/bin/python
    scene_fps: Literal[12, 15, 24, 30] = 24     # pictures per second of the 3D scenes; fewer = made faster, moves less smoothly
    kling_api_key: SecretStr | None = None      # from Kling's developer platform; preferred over fal.ai when both are set
    kling_base_url: str = "https://api-singapore.klingai.com"
    kling_model: Literal["kling-3.0", "kling-3.0-turbo", "kling-4.0", "kling-4.0-flash"] = "kling-3.0"
    kling_resolution: Literal["720p", "1080p"] = "720p"
    fal_key: SecretStr | None = None
    fal_base_url: str = "https://queue.fal.run"
    video_model: str | None = None              # a text-to-video model on fal.ai, e.g. xai/grok-imagine-video/text-to-video
    video_seconds: int = Field(6, ge=2, le=15)  # length of one generated clip; must be one the model offers
    video_usd_per_second: float | None = None   # the model's price; without it nothing is generated
    video_extra: dict = {}                      # more input fields as JSON, e.g. {"resolution": "720p"}
    visual_budget_usd: float = Field(0, ge=0)   # most to spend on generated pictures per video; 0 = never generate
    pexels_api_key: SecretStr | None = None
    pexels_base_url: str = "https://api.pexels.com"
    story_min_score: float = Field(8, ge=1, le=10)  # every quality category must reach this
    script_rewrites: int = Field(3, ge=0, le=6)

    # --- limits
    worker_concurrency: int = 0  # 0 = derive from hardware
    max_active_jobs_per_user: int = 5
    max_video_mb: int = 10_000
    max_video_minutes: int = 240
    max_clips_per_job: int = 30
    min_free_disk_gb: float = 5.0
    ffmpeg_timeout_s: int = 7200
    job_max_attempts: int = 3
    job_stale_seconds: int = 180

    # --- quality control
    qc_enabled: bool = True
    qc_retranscribe: bool = True
    qc_vision: bool = True
    qc_min_score: float = Field(6.5, ge=0, le=10)
    qc_max_corrections: int = Field(2, ge=0, le=5)

    log_level: str = "INFO"

    @field_validator("telegram_allowed_users", "discord_allowed_users", "discord_allowed_guilds", mode="before")
    @classmethod
    def _ints(cls, v):
        return [int(x) for x in v.split(",") if x.strip()] if isinstance(v, str) else v

    @field_validator("allowed_media_dirs", "owner_links", "visual_sources", mode="before")
    @classmethod
    def _strs(cls, v):
        return [x.strip() for x in v.split(",") if x.strip()] if isinstance(v, str) else v

    @property
    def uploads(self) -> Path:
        return self.storage_dir / "uploads"

    @property
    def processing(self) -> Path:
        return self.storage_dir / "processing"

    @property
    def completed(self) -> Path:
        return self.storage_dir / "completed"

    @property
    def failed(self) -> Path:
        return self.storage_dir / "failed"

    @property
    def library(self) -> Path:
        """Gameplay you own, sorted into folders by game: library/minecraft/cave.mp4"""
        return self.storage_dir / "library"

    @property
    def footage(self) -> Path:
        """Pictures the agent generated or licensed."""
        return self.storage_dir / "footage"

    @property
    def voices(self) -> Path:
        """Generated narration. Recorded narration is an original and lives in uploads."""
        return self.storage_dir / "voices"

    @property
    def media_roots(self) -> list[Path]:
        return [self.uploads, self.library, *(Path(p) for p in self.allowed_media_dirs)]

    def ensure_dirs(self) -> None:
        for d in (self.uploads, self.processing, self.completed, self.failed, self.voices, self.library, self.footage, self.logs_dir, self.models_dir):
            d.mkdir(parents=True, exist_ok=True)

    def owner_key(self, platform: str, user_id: int | str) -> str:
        key = f"{platform}:{user_id}"
        for link in self.owner_links:
            src, _, dst = link.partition("=")
            if src.strip() == key and dst.strip():
                return dst.strip()
        return key


@lru_cache
def get_settings() -> Settings:
    return Settings()

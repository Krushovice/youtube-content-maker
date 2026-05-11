from functools import lru_cache
from typing import Literal

from pydantic import Field, PostgresDsn, RedisDsn
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # App
    app_name: str = "youtube-content-maker"
    environment: Literal["development", "staging", "production"] = "development"
    debug: bool = False
    log_level: str = "INFO"

    # Database
    database_url: PostgresDsn = Field(
        default="postgresql+asyncpg://postgres:postgres@localhost:5432/ytcm"
    )
    db_pool_size: int = 10
    db_max_overflow: int = 20

    # Redis
    redis_url: RedisDsn = Field(default="redis://localhost:6379/0")

    # Celery
    celery_broker_url: str = "redis://localhost:6379/0"
    celery_result_backend: str = "redis://localhost:6379/1"

    # AI
    anthropic_api_key: str = ""
    anthropic_model_default: str = "claude-sonnet-4-6"
    anthropic_model_analysis: str = "claude-opus-4-7"

    # Voice
    elevenlabs_api_key: str = ""
    elevenlabs_voice_id: str = "21m00Tcm4TlvDq8ikWAM"
    openai_api_key: str = ""

    # Storage
    storage_path: str = "data/output"
    temp_path: str = "data/temp"
    input_path: str = "data/input"
    max_video_duration_sec: int = 7200  # 2h

    # Whisper / Transcription
    whisper_model: str = "base"  # tiny | base | small | medium | large-v3
    whisper_device: str = "cpu"  # cpu | cuda
    whisper_compute_type: str = "int8"  # int8 | float16 | float32

    # Pipeline
    max_shorts_per_video: int = 10
    min_short_duration_sec: int = 15
    max_short_duration_sec: int = 60
    virality_score_threshold: float = 0.6


@lru_cache
def get_settings() -> Settings:
    return Settings()

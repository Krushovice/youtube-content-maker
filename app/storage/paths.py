import uuid
from pathlib import Path

from app.core.config import get_settings


def _settings():
    return get_settings()


def job_dir(job_id: str) -> Path:
    return Path(_settings().storage_path) / job_id


def temp_dir(job_id: str) -> Path:
    return Path(_settings().temp_path) / job_id


def video_path(job_id: str, ext: str = "mp4") -> Path:
    return temp_dir(job_id) / f"source.{ext}"


def transcript_path(job_id: str) -> Path:
    return temp_dir(job_id) / "transcript.json"


def voiceover_path(job_id: str, short_index: int) -> Path:
    return temp_dir(job_id) / f"voiceover_{short_index:02d}.mp3"


def subtitle_path(job_id: str, short_index: int, fmt: str = "ass") -> Path:
    return temp_dir(job_id) / f"subtitles_{short_index:02d}.{fmt}"


def short_output_path(job_id: str, short_index: int) -> Path:
    return job_dir(job_id) / f"short_{short_index:02d}.mp4"


def thumbnail_path(job_id: str, short_index: int) -> Path:
    return job_dir(job_id) / f"thumb_{short_index:02d}.jpg"


def ensure_dirs(job_id: str) -> None:
    job_dir(job_id).mkdir(parents=True, exist_ok=True)
    temp_dir(job_id).mkdir(parents=True, exist_ok=True)

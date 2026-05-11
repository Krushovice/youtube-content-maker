import shutil
from pathlib import Path

import aiofiles
from pydantic import BaseModel

from app.core.config import Settings
from app.core.exceptions import StorageError
from app.core.logging import get_logger

logger = get_logger(__name__)


class ShortManifestEntry(BaseModel):
    short_id: str
    title: str
    hook_text: str
    hook_type: str
    virality_score: float
    source_start_ms: int
    source_end_ms: int
    duration_sec: float
    output_path: str
    output_filename: str


class JobManifest(BaseModel):
    job_id: str
    created_at: str
    video_title: str
    video_duration_sec: float
    video_width: int
    video_height: int
    source_url: str | None
    shorts_count: int
    shorts: list[ShortManifestEntry]


class StorageService:
    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    def _manifest_path(self, job_id: str) -> Path:
        return Path(self._settings.storage_path) / job_id / "manifest.json"

    def _temp_dir(self, job_id: str) -> Path:
        return Path(self._settings.temp_path) / job_id

    def manifest_exists(self, job_id: str) -> bool:
        return self._manifest_path(job_id).exists()

    async def save_manifest(self, manifest: JobManifest) -> Path:
        path = self._manifest_path(manifest.job_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        async with aiofiles.open(path, "w") as f:
            await f.write(manifest.model_dump_json(indent=2))
        logger.info("storage.manifest_saved", job_id=manifest.job_id, path=str(path))
        return path

    async def load_manifest(self, job_id: str) -> JobManifest:
        path = self._manifest_path(job_id)
        if not path.exists():
            raise StorageError(f"Manifest not found for job {job_id}")
        async with aiofiles.open(path) as f:
            data = await f.read()
        return JobManifest.model_validate_json(data)

    async def cleanup_temp(self, job_id: str) -> None:
        temp = self._temp_dir(job_id)
        if temp.exists():
            shutil.rmtree(str(temp), ignore_errors=True)
            logger.info("storage.temp_cleaned", job_id=job_id)

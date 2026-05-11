import shutil
import uuid
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.exceptions import StorageError
from app.core.logging import get_logger
from app.db.models.job import JobStatus, PipelineJob
from app.db.models.short import Short
from app.db.repositories.job import JobRepository
from app.db.repositories.short import ShortRepository
from app.db.session import get_db
from app.storage import paths as storage
from app.storage.service import JobManifest, StorageService
from app.workers.tasks import run_pipeline

router = APIRouter(prefix="/jobs", tags=["jobs"])
logger = get_logger(__name__)


class JobResponse(BaseModel):
    job_id: str
    status: str
    input_url: str | None
    input_file: str | None
    video_path: str | None
    transcript_path: str | None
    shorts_count: int
    error_message: str | None
    metadata: dict[str, Any]
    created_at: str
    updated_at: str

    @classmethod
    def from_orm(cls, job: PipelineJob) -> "JobResponse":
        return cls(
            job_id=str(job.id),
            status=job.status.value,
            input_url=job.input_url,
            input_file=job.input_file,
            video_path=job.video_path,
            transcript_path=job.transcript_path,
            shorts_count=job.shorts_count,
            error_message=job.error_message,
            metadata=job.metadata_ or {},
            created_at=job.created_at.isoformat(),
            updated_at=job.updated_at.isoformat(),
        )


class ShortResponse(BaseModel):
    short_id: str
    job_id: str
    title: str
    hook_text: str
    hook_type: str
    virality_score: float
    source_start_ms: int
    source_end_ms: int
    duration_sec: float
    output_path: str | None
    created_at: str

    @classmethod
    def from_orm(cls, short: Short) -> "ShortResponse":
        return cls(
            short_id=str(short.id),
            job_id=str(short.job_id),
            title=short.title,
            hook_text=short.hook_text,
            hook_type=short.hook_type,
            virality_score=short.virality_score,
            source_start_ms=short.source_start_ms,
            source_end_ms=short.source_end_ms,
            duration_sec=short.duration_sec,
            output_path=short.output_path,
            created_at=short.created_at.isoformat(),
        )


@router.post("", status_code=202, response_model=JobResponse)
async def create_job(
    url: str | None = Form(default=None),
    file: UploadFile | None = File(default=None),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> JobResponse:
    if not url and not file:
        raise HTTPException(status_code=422, detail="Provide url or file")
    if url and file:
        raise HTTPException(status_code=422, detail="Provide url OR file, not both")

    repo = JobRepository(db)
    job_id = str(uuid.uuid4())

    if file:
        storage.ensure_dirs(job_id)
        ext = Path(file.filename or "video.mp4").suffix or ".mp4"
        dst = storage.video_path(job_id, ext.lstrip("."))
        with open(str(dst), "wb") as f:
            shutil.copyfileobj(file.file, f)
        job = await repo.create(file_path=str(dst), job_id=job_id)
    else:
        job = await repo.create(url=url, job_id=job_id)

    result = run_pipeline.delay(str(job.id))
    await repo.set_status(str(job.id), job.status, celery_task_id=result.id)

    logger.info("job.created", job_id=job.id, url=url, has_file=file is not None)
    return JobResponse.from_orm(job)


@router.get("/{job_id}", response_model=JobResponse)
async def get_job(
    job_id: str,
    db: AsyncSession = Depends(get_db),
) -> JobResponse:
    repo = JobRepository(db)
    job = await repo.get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail=f"Job {job_id} not found")
    return JobResponse.from_orm(job)


@router.get("", response_model=list[JobResponse])
async def list_jobs(
    db: AsyncSession = Depends(get_db),
    limit: int = 20,
    offset: int = 0,
) -> list[JobResponse]:
    result = await db.execute(
        select(PipelineJob)
        .order_by(desc(PipelineJob.created_at))
        .limit(limit)
        .offset(offset)
    )
    return [JobResponse.from_orm(j) for j in result.scalars().all()]


@router.get("/{job_id}/shorts", response_model=list[ShortResponse])
async def list_job_shorts(
    job_id: str,
    db: AsyncSession = Depends(get_db),
) -> list[ShortResponse]:
    repo = JobRepository(db)
    job = await repo.get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail=f"Job {job_id} not found")

    short_repo = ShortRepository(db)
    shorts = await short_repo.list_by_job(job_id)
    return [ShortResponse.from_orm(s) for s in shorts]


@router.delete("/{job_id}", status_code=204)
async def cancel_job(
    job_id: str,
    db: AsyncSession = Depends(get_db),
) -> None:
    repo = JobRepository(db)
    job = await repo.get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail=f"Job {job_id} not found")

    terminal = {JobStatus.done, JobStatus.failed, JobStatus.cancelled}
    if job.status in terminal:
        raise HTTPException(status_code=409, detail=f"Job already in terminal state: {job.status.value}")

    if job.celery_task_id:
        from app.workers.celery_app import celery_app
        celery_app.control.revoke(job.celery_task_id, terminate=True, signal="SIGTERM")

    await repo.set_status(job_id, JobStatus.cancelled)
    logger.info("job.cancelled", job_id=job_id)


@router.get("/{job_id}/manifest", response_model=JobManifest)
async def get_job_manifest(
    job_id: str,
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> JobManifest:
    repo = JobRepository(db)
    job = await repo.get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail=f"Job {job_id} not found")

    svc = StorageService(settings)
    try:
        return await svc.load_manifest(job_id)
    except StorageError:
        raise HTTPException(status_code=404, detail="Manifest not available yet")

import uuid
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.job import JobStatus, PipelineJob


class JobRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def create(
        self,
        url: str | None = None,
        file_path: str | None = None,
        job_id: str | None = None,
    ) -> PipelineJob:
        job = PipelineJob(
            id=job_id or str(uuid.uuid4()),
            input_url=url,
            input_file=file_path,
            status=JobStatus.pending,
        )
        self._session.add(job)
        await self._session.flush()
        return job

    async def get(self, job_id: str) -> PipelineJob | None:
        result = await self._session.execute(
            select(PipelineJob).where(PipelineJob.id == job_id)
        )
        return result.scalar_one_or_none()

    async def set_status(
        self,
        job_id: str,
        status: JobStatus,
        **fields: Any,
    ) -> None:
        values: dict[str, Any] = {"status": status, **fields}
        await self._session.execute(
            update(PipelineJob).where(PipelineJob.id == job_id).values(**values)
        )

    async def set_failed(self, job_id: str, error: str) -> None:
        await self.set_status(job_id, JobStatus.failed, error_message=error[:2000])

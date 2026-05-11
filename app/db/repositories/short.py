import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.short import Short


class ShortRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def create(self, **fields: Any) -> Short:
        short = Short(id=str(uuid.uuid4()), **fields)
        self._session.add(short)
        await self._session.flush()
        return short

    async def list_by_job(self, job_id: str) -> list[Short]:
        result = await self._session.execute(
            select(Short).where(Short.job_id == job_id).order_by(Short.created_at)
        )
        return list(result.scalars().all())

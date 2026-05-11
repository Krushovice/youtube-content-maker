"""
DB repository integration tests.
Uses SQLite in-memory — no running PostgreSQL needed.
"""
import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.db.base import Base
from app.db.models.job import JobStatus
from app.db.repositories.job import JobRepository
from app.db.repositories.short import ShortRepository


@pytest.fixture
async def session():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False, autoflush=False)
    async with factory() as s:
        yield s
    await engine.dispose()


# --- JobRepository ---

async def test_job_create_url(session):
    repo = JobRepository(session)
    job = await repo.create(url="https://youtube.com/watch?v=abc")
    await session.commit()
    assert job.id is not None
    assert job.input_url == "https://youtube.com/watch?v=abc"
    assert job.status == JobStatus.pending
    assert job.input_file is None


async def test_job_create_file(session):
    repo = JobRepository(session)
    job = await repo.create(file_path="/tmp/video.mp4")
    await session.commit()
    assert job.input_file == "/tmp/video.mp4"
    assert job.input_url is None


async def test_job_create_with_explicit_id(session):
    repo = JobRepository(session)
    job = await repo.create(url="https://example.com", job_id="fixed-id-123")
    await session.commit()
    assert job.id == "fixed-id-123"


async def test_job_create_generates_id_when_omitted(session):
    repo = JobRepository(session)
    job = await repo.create(url="https://example.com")
    await session.commit()
    assert job.id is not None
    assert len(str(job.id)) > 0


async def test_job_get_found(session):
    repo = JobRepository(session)
    await repo.create(url="https://youtube.com/watch?v=test", job_id="find-me")
    await session.commit()

    found = await repo.get("find-me")
    assert found is not None
    assert str(found.id) == "find-me"
    assert found.input_url == "https://youtube.com/watch?v=test"


async def test_job_get_not_found(session):
    repo = JobRepository(session)
    found = await repo.get("does-not-exist")
    assert found is None


async def test_job_set_status(session):
    repo = JobRepository(session)
    await repo.create(url="https://example.com", job_id="status-job")
    await session.commit()

    await repo.set_status("status-job", JobStatus.analyzing)
    await session.commit()

    found = await repo.get("status-job")
    assert found is not None
    assert found.status == JobStatus.analyzing


async def test_job_set_status_with_extra_fields(session):
    repo = JobRepository(session)
    await repo.create(url="https://example.com", job_id="meta-job")
    await session.commit()

    await repo.set_status(
        "meta-job",
        JobStatus.transcribing,
        video_path="/data/video.mp4",
        shorts_count=3,
    )
    await session.commit()

    found = await repo.get("meta-job")
    assert found is not None
    assert found.status == JobStatus.transcribing
    assert found.video_path == "/data/video.mp4"
    assert found.shorts_count == 3


async def test_job_set_failed(session):
    repo = JobRepository(session)
    await repo.create(url="https://example.com", job_id="fail-job")
    await session.commit()

    await repo.set_failed("fail-job", "Something went wrong")
    await session.commit()

    found = await repo.get("fail-job")
    assert found is not None
    assert found.status == JobStatus.failed
    assert found.error_message == "Something went wrong"


async def test_job_set_failed_truncates_long_error(session):
    repo = JobRepository(session)
    await repo.create(url="https://example.com", job_id="trunc-job")
    await session.commit()

    await repo.set_failed("trunc-job", "X" * 5000)
    await session.commit()

    found = await repo.get("trunc-job")
    assert found is not None
    assert found.error_message is not None
    assert len(found.error_message) <= 2000


async def test_job_set_status_cancelled(session):
    repo = JobRepository(session)
    await repo.create(url="https://example.com", job_id="cancel-job")
    await session.commit()

    await repo.set_status("cancel-job", JobStatus.cancelled)
    await session.commit()

    found = await repo.get("cancel-job")
    assert found is not None
    assert found.status == JobStatus.cancelled


# --- ShortRepository ---

async def _seed_job(session, job_id: str = "short-parent") -> None:
    repo = JobRepository(session)
    await repo.create(url="https://example.com", job_id=job_id)
    await session.commit()


def _short_fields(job_id: str, idx: int = 0) -> dict:
    return {
        "job_id": job_id,
        "title": f"Short {idx}",
        "hook_text": "You won't believe this",
        "hook_type": "shock",
        "virality_score": 0.5 + idx * 0.1,
        "source_start_ms": idx * 10000,
        "source_end_ms": idx * 10000 + 30000,
        "scenario": {"key": "value"},
        "output_path": f"/data/short_0{idx}.mp4",
        "duration_sec": 30.0,
    }


async def test_short_create(session):
    await _seed_job(session)
    repo = ShortRepository(session)
    short = await repo.create(**_short_fields("short-parent", 0))
    await session.commit()

    assert short.id is not None
    assert short.title == "Short 0"
    assert short.hook_type == "shock"
    assert short.virality_score == pytest.approx(0.5)
    assert short.source_start_ms == 0
    assert short.source_end_ms == 30000


async def test_short_list_by_job(session):
    await _seed_job(session)
    repo = ShortRepository(session)
    for i in range(3):
        await repo.create(**_short_fields("short-parent", i))
    await session.commit()

    shorts = await repo.list_by_job("short-parent")
    assert len(shorts) == 3
    assert all(s.job_id == "short-parent" for s in shorts)


async def test_short_list_by_job_empty(session):
    repo = ShortRepository(session)
    shorts = await repo.list_by_job("nonexistent-job")
    assert shorts == []


async def test_short_isolation_between_jobs(session):
    await _seed_job(session, "job-a")
    await _seed_job(session, "job-b")

    repo = ShortRepository(session)
    await repo.create(**_short_fields("job-a", 0))
    await repo.create(**{**_short_fields("job-b", 0), "hook_type": "secret"})
    await session.commit()

    a_shorts = await repo.list_by_job("job-a")
    b_shorts = await repo.list_by_job("job-b")
    assert len(a_shorts) == 1
    assert len(b_shorts) == 1
    assert a_shorts[0].hook_type == "shock"
    assert b_shorts[0].hook_type == "secret"


async def test_short_multiple_per_job(session):
    await _seed_job(session)
    repo = ShortRepository(session)
    for i in range(5):
        await repo.create(**_short_fields("short-parent", i))
    await session.commit()

    shorts = await repo.list_by_job("short-parent")
    assert len(shorts) == 5
    titles = [s.title for s in shorts]
    assert all(f"Short {i}" in titles for i in range(5))

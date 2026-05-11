"""
End-to-end pipeline integration tests.
Real SQLite DB for all DB ops. External services (Claude, TTS, ffmpeg, yt-dlp) are mocked.
"""
from contextlib import asynccontextmanager
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.db.base import Base
from app.db.models.job import JobStatus
from app.db.repositories.job import JobRepository
from app.db.repositories.short import ShortRepository
from app.services.models import (
    EditingCut,
    ShortScenario,
    SubtitleCue,
    Transcript,
    TranscriptSegment,
    VideoMeta,
    ViralMoment,
)

from app.pipelines.main import run_pipeline_async


# --- Fixture helpers ---

@pytest.fixture
async def db_factory():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(
        engine,
        class_=AsyncSession,
        expire_on_commit=False,
        autoflush=False,
    )
    yield factory
    await engine.dispose()


@pytest.fixture
async def seeded_job(db_factory):
    async with db_factory() as session:
        repo = JobRepository(session)
        await repo.create(url="https://youtube.com/watch?v=test", job_id="pipe-job")
        await session.commit()
    return "pipe-job"


def _patch_session(factory):
    """Patch AsyncSessionLocal in the pipeline module to use the test SQLite factory."""
    @asynccontextmanager
    async def _ctx():
        async with factory() as session:
            yield session

    return patch("app.pipelines.main.AsyncSessionLocal", side_effect=lambda: _ctx())


# --- Domain object builders ---

def _video_meta() -> VideoMeta:
    return VideoMeta(
        title="Test Video",
        duration_sec=120.0,
        width=1920,
        height=1080,
        fps=30.0,
        file_path="/tmp/test.mp4",
        file_size_bytes=1_048_576,
    )


def _transcript() -> Transcript:
    return Transcript(
        language="en",
        duration_sec=120.0,
        segments=[
            TranscriptSegment(
                id=0, start=0.0, end=10.0, text="This is an amazing revelation"
            )
        ],
        word_count=5,
    )


def _moment(idx: int = 0) -> ViralMoment:
    return ViralMoment(
        start_ms=idx * 30_000,
        end_ms=idx * 30_000 + 30_000,
        transcript="This is an amazing revelation",
        virality_score=0.9 - idx * 0.1,
        hook_type="shock",
        emotion_intensity=0.8,
        hook_strength=0.85,
        replay_probability=0.7,
    )


def _scenario(moment: ViralMoment, idx: int = 0) -> ShortScenario:
    return ShortScenario(
        title=f"Short {idx}",
        hook_text="You won't believe this",
        hook_type="shock",
        rewritten_script="Amazing content here",
        voice_over_text="This is incredible",
        subtitle_plan=[
            SubtitleCue(start_ms=0, end_ms=5000, text="Amazing", highlight_word="Amazing")
        ],
        editing_plan=[
            EditingCut(source_start_ms=moment.start_ms, source_end_ms=moment.end_ms)
        ],
        cta="Like and subscribe",
        estimated_duration_sec=30.0,
        virality_score=0.9 - idx * 0.05,
        source_moment=moment,
    )


# --- Tests ---

async def test_pipeline_happy_path_two_shorts(db_factory, seeded_job):
    moments = [_moment(0), _moment(1)]
    scenarios = [_scenario(moments[0], 0), _scenario(moments[1], 1)]

    with (
        _patch_session(db_factory),
        patch("app.pipelines.main.VideoIngestionService") as MockIngest,
        patch("app.pipelines.main.TranscriptionService") as MockTranscript,
        patch("app.pipelines.main.ViralMomentDetector") as MockDetector,
        patch("app.pipelines.main.ShortsScenarioGenerator") as MockGen,
        patch("app.pipelines.main.VoiceOverService") as MockVO,
        patch("app.pipelines.main.SubtitleEngine") as MockSub,
        patch("app.pipelines.main.VideoRenderingPipeline") as MockRender,
    ):
        MockIngest.return_value.ingest = AsyncMock(return_value=_video_meta())
        MockTranscript.return_value.transcribe = AsyncMock(return_value=_transcript())
        MockDetector.return_value.detect = AsyncMock(return_value=moments)
        MockGen.return_value.generate = AsyncMock(return_value=scenarios)
        MockVO.return_value.synthesize_batch = AsyncMock(
            return_value=[Path("/tmp/vo0.mp3"), Path("/tmp/vo1.mp3")]
        )
        MockSub.return_value.generate_ass = AsyncMock(return_value=Path("/tmp/sub0.ass"))
        MockRender.return_value.render = AsyncMock(
            side_effect=[Path("/data/short_00.mp4"), Path("/data/short_01.mp4")]
        )

        result = await run_pipeline_async(seeded_job)

    assert result["status"] == "done"
    assert result["shorts_count"] == 2
    assert result["moments"] == 2

    async with db_factory() as session:
        job = await JobRepository(session).get(seeded_job)
        assert job is not None
        assert job.status == JobStatus.done
        assert job.shorts_count == 2

        shorts = await ShortRepository(session).list_by_job(seeded_job)
        assert len(shorts) == 2
        assert shorts[0].title == "Short 0"
        assert shorts[1].title == "Short 1"
        assert all(s.output_path is not None for s in shorts)


async def test_pipeline_happy_path_single_short(db_factory, seeded_job):
    moment = _moment(0)
    scenario = _scenario(moment, 0)

    with (
        _patch_session(db_factory),
        patch("app.pipelines.main.VideoIngestionService") as MockIngest,
        patch("app.pipelines.main.TranscriptionService") as MockTranscript,
        patch("app.pipelines.main.ViralMomentDetector") as MockDetector,
        patch("app.pipelines.main.ShortsScenarioGenerator") as MockGen,
        patch("app.pipelines.main.VoiceOverService") as MockVO,
        patch("app.pipelines.main.SubtitleEngine") as MockSub,
        patch("app.pipelines.main.VideoRenderingPipeline") as MockRender,
    ):
        MockIngest.return_value.ingest = AsyncMock(return_value=_video_meta())
        MockTranscript.return_value.transcribe = AsyncMock(return_value=_transcript())
        MockDetector.return_value.detect = AsyncMock(return_value=[moment])
        MockGen.return_value.generate = AsyncMock(return_value=[scenario])
        MockVO.return_value.synthesize_batch = AsyncMock(return_value=[Path("/tmp/vo0.mp3")])
        MockSub.return_value.generate_ass = AsyncMock(return_value=Path("/tmp/sub0.ass"))
        MockRender.return_value.render = AsyncMock(return_value=Path("/data/short_00.mp4"))

        result = await run_pipeline_async(seeded_job)

    assert result["shorts_count"] == 1

    async with db_factory() as session:
        shorts = await ShortRepository(session).list_by_job(seeded_job)
        assert len(shorts) == 1
        assert shorts[0].virality_score == pytest.approx(0.9)
        assert shorts[0].hook_type == "shock"


async def test_pipeline_no_moments_exits_early(db_factory, seeded_job):
    with (
        _patch_session(db_factory),
        patch("app.pipelines.main.VideoIngestionService") as MockIngest,
        patch("app.pipelines.main.TranscriptionService") as MockTranscript,
        patch("app.pipelines.main.ViralMomentDetector") as MockDetector,
        patch("app.pipelines.main.ShortsScenarioGenerator") as MockGen,
        patch("app.pipelines.main.VoiceOverService"),
        patch("app.pipelines.main.SubtitleEngine"),
        patch("app.pipelines.main.VideoRenderingPipeline"),
    ):
        MockIngest.return_value.ingest = AsyncMock(return_value=_video_meta())
        MockTranscript.return_value.transcribe = AsyncMock(return_value=_transcript())
        MockDetector.return_value.detect = AsyncMock(return_value=[])
        MockGen.return_value.generate = AsyncMock(return_value=[])

        result = await run_pipeline_async(seeded_job)

    assert result["shorts_count"] == 0

    async with db_factory() as session:
        job = await JobRepository(session).get(seeded_job)
        assert job is not None
        assert job.status == JobStatus.done
        assert job.shorts_count == 0

        shorts = await ShortRepository(session).list_by_job(seeded_job)
        assert shorts == []

    # Generator should not have been called
    MockGen.return_value.generate.assert_not_called()


async def test_pipeline_no_scenarios_exits_early(db_factory, seeded_job):
    moment = _moment(0)

    with (
        _patch_session(db_factory),
        patch("app.pipelines.main.VideoIngestionService") as MockIngest,
        patch("app.pipelines.main.TranscriptionService") as MockTranscript,
        patch("app.pipelines.main.ViralMomentDetector") as MockDetector,
        patch("app.pipelines.main.ShortsScenarioGenerator") as MockGen,
        patch("app.pipelines.main.VoiceOverService"),
        patch("app.pipelines.main.SubtitleEngine"),
        patch("app.pipelines.main.VideoRenderingPipeline"),
    ):
        MockIngest.return_value.ingest = AsyncMock(return_value=_video_meta())
        MockTranscript.return_value.transcribe = AsyncMock(return_value=_transcript())
        MockDetector.return_value.detect = AsyncMock(return_value=[moment])
        MockGen.return_value.generate = AsyncMock(return_value=[])

        result = await run_pipeline_async(seeded_job)

    assert result["shorts_count"] == 0

    async with db_factory() as session:
        job = await JobRepository(session).get(seeded_job)
        assert job is not None
        assert job.status == JobStatus.done

        shorts = await ShortRepository(session).list_by_job(seeded_job)
        assert shorts == []


async def test_pipeline_app_error_marks_failed(db_factory, seeded_job):
    from app.core.exceptions import IngestionError

    with (
        _patch_session(db_factory),
        patch("app.pipelines.main.VideoIngestionService") as MockIngest,
        patch("app.pipelines.main.TranscriptionService"),
        patch("app.pipelines.main.ViralMomentDetector"),
        patch("app.pipelines.main.ShortsScenarioGenerator"),
        patch("app.pipelines.main.VoiceOverService"),
        patch("app.pipelines.main.SubtitleEngine"),
        patch("app.pipelines.main.VideoRenderingPipeline"),
    ):
        MockIngest.return_value.ingest = AsyncMock(
            side_effect=IngestionError("Could not download video")
        )

        with pytest.raises(IngestionError):
            await run_pipeline_async(seeded_job)

    async with db_factory() as session:
        job = await JobRepository(session).get(seeded_job)
        assert job is not None
        assert job.status == JobStatus.failed
        assert "Could not download video" in (job.error_message or "")


async def test_pipeline_unexpected_error_marks_failed(db_factory, seeded_job):
    with (
        _patch_session(db_factory),
        patch("app.pipelines.main.VideoIngestionService") as MockIngest,
        patch("app.pipelines.main.TranscriptionService"),
        patch("app.pipelines.main.ViralMomentDetector"),
        patch("app.pipelines.main.ShortsScenarioGenerator"),
        patch("app.pipelines.main.VoiceOverService"),
        patch("app.pipelines.main.SubtitleEngine"),
        patch("app.pipelines.main.VideoRenderingPipeline"),
    ):
        MockIngest.return_value.ingest = AsyncMock(side_effect=RuntimeError("Network failure"))

        with pytest.raises(RuntimeError):
            await run_pipeline_async(seeded_job)

    async with db_factory() as session:
        job = await JobRepository(session).get(seeded_job)
        assert job is not None
        assert job.status == JobStatus.failed
        assert "Network failure" in (job.error_message or "")


async def test_pipeline_missing_job_raises(db_factory):
    with _patch_session(db_factory):
        with pytest.raises(ValueError, match="not found"):
            await run_pipeline_async("nonexistent-job-id")


async def test_pipeline_status_transitions(db_factory, seeded_job):
    """All 7 status transitions execute in the correct order."""
    moments = [_moment(0)]
    scenarios = [_scenario(moments[0], 0)]
    statuses_seen: list[JobStatus] = []

    original_set_status = JobRepository.set_status

    async def spy_set_status(self, job_id: str, status: JobStatus, **fields):  # type: ignore[override]
        statuses_seen.append(status)
        return await original_set_status(self, job_id, status, **fields)

    with (
        _patch_session(db_factory),
        patch.object(JobRepository, "set_status", spy_set_status),
        patch("app.pipelines.main.VideoIngestionService") as MockIngest,
        patch("app.pipelines.main.TranscriptionService") as MockTranscript,
        patch("app.pipelines.main.ViralMomentDetector") as MockDetector,
        patch("app.pipelines.main.ShortsScenarioGenerator") as MockGen,
        patch("app.pipelines.main.VoiceOverService") as MockVO,
        patch("app.pipelines.main.SubtitleEngine") as MockSub,
        patch("app.pipelines.main.VideoRenderingPipeline") as MockRender,
    ):
        MockIngest.return_value.ingest = AsyncMock(return_value=_video_meta())
        MockTranscript.return_value.transcribe = AsyncMock(return_value=_transcript())
        MockDetector.return_value.detect = AsyncMock(return_value=moments)
        MockGen.return_value.generate = AsyncMock(return_value=scenarios)
        MockVO.return_value.synthesize_batch = AsyncMock(return_value=[Path("/tmp/vo0.mp3")])
        MockSub.return_value.generate_ass = AsyncMock(return_value=Path("/tmp/sub0.ass"))
        MockRender.return_value.render = AsyncMock(return_value=Path("/data/short_00.mp4"))

        await run_pipeline_async(seeded_job)

    assert statuses_seen == [
        JobStatus.downloading,
        JobStatus.transcribing,
        JobStatus.analyzing,
        JobStatus.generating,
        JobStatus.voiceover,
        JobStatus.rendering,
        JobStatus.done,
    ]


async def test_pipeline_short_db_fields(db_factory, seeded_job):
    """Short records have correct source timestamps, virality score, and output path."""
    moment = _moment(0)
    scenario = _scenario(moment, 0)

    with (
        _patch_session(db_factory),
        patch("app.pipelines.main.VideoIngestionService") as MockIngest,
        patch("app.pipelines.main.TranscriptionService") as MockTranscript,
        patch("app.pipelines.main.ViralMomentDetector") as MockDetector,
        patch("app.pipelines.main.ShortsScenarioGenerator") as MockGen,
        patch("app.pipelines.main.VoiceOverService") as MockVO,
        patch("app.pipelines.main.SubtitleEngine") as MockSub,
        patch("app.pipelines.main.VideoRenderingPipeline") as MockRender,
    ):
        MockIngest.return_value.ingest = AsyncMock(return_value=_video_meta())
        MockTranscript.return_value.transcribe = AsyncMock(return_value=_transcript())
        MockDetector.return_value.detect = AsyncMock(return_value=[moment])
        MockGen.return_value.generate = AsyncMock(return_value=[scenario])
        MockVO.return_value.synthesize_batch = AsyncMock(return_value=[Path("/tmp/vo0.mp3")])
        MockSub.return_value.generate_ass = AsyncMock(return_value=Path("/tmp/sub0.ass"))
        MockRender.return_value.render = AsyncMock(return_value=Path("/data/short_00.mp4"))

        await run_pipeline_async(seeded_job)

    async with db_factory() as session:
        shorts = await ShortRepository(session).list_by_job(seeded_job)
        assert len(shorts) == 1
        s = shorts[0]
        assert s.source_start_ms == moment.start_ms
        assert s.source_end_ms == moment.end_ms
        assert s.virality_score == pytest.approx(scenario.virality_score)
        assert s.output_path == "/data/short_00.mp4"
        assert s.duration_sec == pytest.approx(30.0)
        assert s.job_id == seeded_job

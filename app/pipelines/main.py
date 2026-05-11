import asyncio
from datetime import datetime, timezone
from pathlib import Path

from app.ai.scenario_generator import ShortsScenarioGenerator
from app.ai.viral_detector import ViralMomentDetector
from app.core.config import get_settings
from app.core.exceptions import AppError
from app.core.logging import get_logger
from app.db.models.job import JobStatus
from app.db.repositories.job import JobRepository
from app.db.repositories.short import ShortRepository
from app.db.session import AsyncSessionLocal
from app.services.ingestion import VideoIngestionService
from app.services.models import VideoMeta, ViralMoment
from app.storage.paths import subtitle_path
from app.storage.paths import transcript_path as get_transcript_path
from app.storage.paths import voiceover_path
from app.rendering.pipeline import VideoRenderingPipeline
from app.storage.paths import short_output_path
from app.storage.service import JobManifest, ShortManifestEntry, StorageService
from app.subtitles.engine import SubtitleEngine
from app.transcription.service import TranscriptionService
from app.voiceover.service import VoiceOverService

logger = get_logger(__name__)
settings = get_settings()


def _build_manifest(job_id: str, meta: VideoMeta, short_records: list) -> JobManifest:
    return JobManifest(
        job_id=job_id,
        created_at=datetime.now(timezone.utc).isoformat(),
        video_title=meta.title,
        video_duration_sec=meta.duration_sec,
        video_width=meta.width,
        video_height=meta.height,
        source_url=meta.source_url,
        shorts_count=len(short_records),
        shorts=[
            ShortManifestEntry(
                short_id=str(s.id),
                title=s.title,
                hook_text=s.hook_text,
                hook_type=s.hook_type,
                virality_score=s.virality_score,
                source_start_ms=s.source_start_ms,
                source_end_ms=s.source_end_ms,
                duration_sec=s.duration_sec,
                output_path=str(s.output_path),
                output_filename=Path(str(s.output_path)).name,
            )
            for s in short_records
        ],
    )


async def run_pipeline_async(job_id: str) -> dict:
    log = logger.bind(job_id=job_id)
    log.info("pipeline.start")

    async with AsyncSessionLocal() as session:
        repo = JobRepository(session)
        job = await repo.get(job_id)
        if job is None:
            raise ValueError(f"Job {job_id} not found")

        try:
            # Stage 1: Ingestion
            await repo.set_status(job_id, JobStatus.downloading)
            await session.commit()

            ingestion = VideoIngestionService(settings)
            meta = await ingestion.ingest(job_id, job.input_url, job.input_file)

            meta_dict = meta.model_dump(exclude={"raw_info"})
            await repo.set_status(
                job_id,
                JobStatus.transcribing,
                video_path=meta.file_path,
                metadata_=meta_dict,
            )
            await session.commit()
            log.info("pipeline.stage1.done", duration_sec=meta.duration_sec)

            # Stage 2: Transcription
            transcription_svc = TranscriptionService(settings)
            transcript = await transcription_svc.transcribe(job_id, meta.file_path)

            await repo.set_status(
                job_id,
                JobStatus.analyzing,
                transcript_path=str(get_transcript_path(job_id)),
            )
            await session.commit()
            log.info(
                "pipeline.stage2.done",
                language=transcript.language,
                segments=len(transcript.segments),
                words=transcript.word_count,
            )

            # Stage 3: Viral moment detection
            detector = ViralMomentDetector(settings)
            moments = await detector.detect(transcript, video_title=meta.title)

            if not moments:
                log.warning("pipeline.stage3.no_moments", job_id=job_id)
                await repo.set_status(job_id, JobStatus.done)
                await session.commit()
                storage_svc = StorageService(settings)
                await storage_svc.save_manifest(_build_manifest(job_id, meta, []))
                await storage_svc.cleanup_temp(job_id)
                return {"job_id": job_id, "status": "done", "shorts_count": 0}

            log.info("pipeline.stage3.done", moments=len(moments))
            await repo.set_status(job_id, JobStatus.generating)
            await session.commit()

            # Stage 4: Scenario generation
            generator = ShortsScenarioGenerator(settings)
            scenarios = await generator.generate(moments, meta)

            if not scenarios:
                log.warning("pipeline.stage4.no_scenarios", job_id=job_id)
                await repo.set_status(job_id, JobStatus.done)
                await session.commit()
                storage_svc = StorageService(settings)
                await storage_svc.save_manifest(_build_manifest(job_id, meta, []))
                await storage_svc.cleanup_temp(job_id)
                return {"job_id": job_id, "status": "done", "shorts_count": 0}

            log.info("pipeline.stage4.done", scenarios=len(scenarios))

            # Stage 5: Voice-over synthesis
            await repo.set_status(job_id, JobStatus.voiceover)
            await session.commit()

            voiceover_svc = VoiceOverService(settings)
            vo_texts = [
                (scenario.voice_over_text, voiceover_path(job_id, i))
                for i, scenario in enumerate(scenarios)
                if scenario.voice_over_text.strip()
            ]
            vo_paths = await voiceover_svc.synthesize_batch(vo_texts)

            log.info("pipeline.stage5.done", voiceovers=len(vo_paths))

            # Stage 6: Subtitle generation
            sub_engine = SubtitleEngine()
            sub_tasks = [
                sub_engine.generate_ass(scenario.subtitle_plan, subtitle_path(job_id, i))
                for i, scenario in enumerate(scenarios)
                if scenario.subtitle_plan
            ]
            sub_paths = list(await asyncio.gather(*sub_tasks))

            log.info("pipeline.stage6.done", subtitles=len(sub_paths))

            # Stage 7: Video rendering
            await repo.set_status(job_id, JobStatus.rendering)
            await session.commit()

            renderer = VideoRenderingPipeline()
            # Map scenario index → voiceover/subtitle paths produced above
            # vo_texts was built from (scenario_idx, path) so indices align
            vo_index = {i: p for i, (_, p) in enumerate(vo_texts)}
            sub_index = {
                i: subtitle_path(job_id, i)
                for i, scenario in enumerate(scenarios)
                if scenario.subtitle_plan
            }

            renderable = [
                (i, scenario)
                for i, scenario in enumerate(scenarios)
                if scenario.editing_plan
            ]
            render_tasks = [
                renderer.render(
                    source=Path(meta.file_path),
                    editing_plan=scenario.editing_plan,
                    output_path=short_output_path(job_id, i),
                    subtitle_file=sub_index.get(i),
                    voiceover=vo_index.get(i),
                )
                for i, scenario in renderable
            ]
            rendered_paths = list(await asyncio.gather(*render_tasks))

            log.info("pipeline.stage7.done", rendered=len(rendered_paths))

            # Persist Short records
            short_repo = ShortRepository(session)
            short_records = []
            for (i, scenario), output_path in zip(renderable, rendered_paths):
                short = await short_repo.create(
                    job_id=job_id,
                    title=scenario.title,
                    hook_text=scenario.hook_text,
                    hook_type=scenario.hook_type,
                    virality_score=scenario.virality_score,
                    source_start_ms=scenario.source_moment.start_ms,
                    source_end_ms=scenario.source_moment.end_ms,
                    scenario=scenario.model_dump(mode="json"),
                    output_path=str(output_path),
                    duration_sec=scenario.estimated_duration_sec,
                )
                short_records.append(short)

            await repo.set_status(job_id, JobStatus.done, shorts_count=len(short_records))
            await session.commit()

            # Stage 8: Manifest + temp cleanup
            storage_svc = StorageService(settings)
            await storage_svc.save_manifest(_build_manifest(job_id, meta, short_records))
            await storage_svc.cleanup_temp(job_id)
            log.info("pipeline.stage8.done", shorts=len(short_records))

            return {
                "job_id": job_id,
                "status": "done",
                "moments": len(moments),
                "scenarios": len(scenarios),
                "shorts_count": len(short_records),
                "top_score": moments[0].virality_score,
            }

        except AppError as exc:
            log.error("pipeline.failed", error=str(exc), code=exc.code)
            await repo.set_failed(job_id, str(exc))
            await session.commit()
            raise
        except Exception as exc:
            log.exception("pipeline.unexpected_error")
            await repo.set_failed(job_id, str(exc))
            await session.commit()
            raise


async def run_stage_async(job_id: str, stage: str, **kwargs) -> dict:
    log = logger.bind(job_id=job_id, stage=stage)
    log.info("pipeline.stage")
    raise NotImplementedError(f"Stage '{stage}' not yet implemented")

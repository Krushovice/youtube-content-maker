import asyncio
import logging

from app.workers.celery_app import celery_app

logger = logging.getLogger(__name__)


def _run_async(coro):
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(coro)
    finally:
        loop.close()


@celery_app.task(
    name="app.workers.tasks.run_pipeline",
    bind=True,
    max_retries=3,
    default_retry_delay=60,
    acks_late=True,
)
def run_pipeline(self, job_id: str) -> dict:
    from app.core.exceptions import AppError
    from app.pipelines.main import run_pipeline_async

    try:
        return _run_async(run_pipeline_async(job_id))
    except AppError:
        # Business error already recorded in DB — do not retry
        raise
    except Exception as exc:
        logger.exception("Pipeline failed for job %s", job_id)
        raise self.retry(exc=exc)


@celery_app.task(
    name="app.workers.tasks.run_stage",
    bind=True,
    max_retries=2,
    default_retry_delay=30,
    acks_late=True,
)
def run_stage(self, job_id: str, stage: str, **kwargs) -> dict:
    from app.core.exceptions import AppError
    from app.pipelines.main import run_stage_async

    try:
        return _run_async(run_stage_async(job_id, stage, **kwargs))
    except AppError:
        raise
    except Exception as exc:
        logger.exception("Stage %s failed for job %s", stage, job_id)
        raise self.retry(exc=exc)

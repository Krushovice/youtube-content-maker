"""
API tests for /api/v1/jobs endpoints.
Mocks DB session and Celery tasks — no real infra needed.
"""
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from app.db.models.job import JobStatus, PipelineJob
from app.db.models.short import Short
from app.db.session import get_db
from app.main import app


# --- Helpers ---

def _make_job(
    job_id: str = "test-job-id",
    status: JobStatus = JobStatus.pending,
    url: str | None = "https://youtube.com/watch?v=test",
    file_path: str | None = None,
    shorts_count: int = 0,
    error: str | None = None,
    celery_task_id: str | None = "celery-task-abc",
) -> PipelineJob:
    job = MagicMock(spec=PipelineJob)
    job.id = job_id
    job.status = status
    job.input_url = url
    job.input_file = file_path
    job.video_path = None
    job.transcript_path = None
    job.shorts_count = shorts_count
    job.error_message = error
    job.metadata_ = {}
    job.celery_task_id = celery_task_id
    job.created_at = datetime(2025, 1, 1, tzinfo=timezone.utc)
    job.updated_at = datetime(2025, 1, 1, tzinfo=timezone.utc)
    return job


def _make_short(job_id: str = "test-job-id", idx: int = 0) -> Short:
    short = MagicMock(spec=Short)
    short.id = f"short-{idx}"
    short.job_id = job_id
    short.title = f"Short {idx}"
    short.hook_text = "Hook text"
    short.hook_type = "shock"
    short.virality_score = 0.9
    short.source_start_ms = 15000
    short.source_end_ms = 45000
    short.duration_sec = 30.0
    short.output_path = f"/data/output/{job_id}/short_0{idx}.mp4"
    short.created_at = datetime(2025, 1, 1, tzinfo=timezone.utc)
    return short


def _mock_db(job: PipelineJob | None = None, shorts: list | None = None):
    """Returns an async context manager that yields a mocked session."""
    session = AsyncMock()
    session.execute = AsyncMock()

    # Patch repos used inside endpoints
    mock_job_repo = AsyncMock()
    mock_job_repo.get = AsyncMock(return_value=job)
    mock_job_repo.create = AsyncMock(return_value=job or _make_job())
    mock_job_repo.set_status = AsyncMock()

    mock_short_repo = AsyncMock()
    mock_short_repo.list_by_job = AsyncMock(return_value=shorts or [])

    return session, mock_job_repo, mock_short_repo


@pytest.fixture
def client():
    return TestClient(app)


# --- Health ---

def test_health(client):
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"


# --- POST /api/v1/jobs ---

def test_create_job_url(client):
    job = _make_job()
    with (
        patch("app.api.v1.routers.jobs.JobRepository") as MockRepo,
        patch("app.api.v1.routers.jobs.run_pipeline") as mock_task,
    ):
        mock_repo = AsyncMock()
        mock_repo.create = AsyncMock(return_value=job)
        mock_repo.set_status = AsyncMock()
        MockRepo.return_value = mock_repo
        mock_task.delay.return_value = MagicMock(id="celery-xyz")

        db_override = AsyncMock()
        app.dependency_overrides[get_db] = lambda: db_override

        r = client.post(
            "/api/v1/jobs",
            data={"url": "https://youtube.com/watch?v=abc"},
        )

    app.dependency_overrides.clear()
    assert r.status_code == 202
    body = r.json()
    assert body["job_id"] == "test-job-id"
    assert body["status"] == "pending"
    mock_task.delay.assert_called_once_with("test-job-id")


def test_create_job_no_input_returns_422(client):
    r = client.post("/api/v1/jobs", data={})
    assert r.status_code == 422


def test_create_job_both_inputs_returns_422(client):
    import io
    r = client.post(
        "/api/v1/jobs",
        data={"url": "https://youtube.com/watch?v=abc"},
        files={"file": ("test.mp4", io.BytesIO(b"data"), "video/mp4")},
    )
    assert r.status_code == 422


# --- GET /api/v1/jobs/{job_id} ---

def test_get_job_found(client):
    job = _make_job(status=JobStatus.analyzing)
    with patch("app.api.v1.routers.jobs.JobRepository") as MockRepo:
        mock_repo = AsyncMock()
        mock_repo.get = AsyncMock(return_value=job)
        MockRepo.return_value = mock_repo

        db_override = AsyncMock()
        app.dependency_overrides[get_db] = lambda: db_override

        r = client.get("/api/v1/jobs/test-job-id")

    app.dependency_overrides.clear()
    assert r.status_code == 200
    body = r.json()
    assert body["job_id"] == "test-job-id"
    assert body["status"] == "analyzing"


def test_get_job_not_found(client):
    with patch("app.api.v1.routers.jobs.JobRepository") as MockRepo:
        mock_repo = AsyncMock()
        mock_repo.get = AsyncMock(return_value=None)
        MockRepo.return_value = mock_repo

        db_override = AsyncMock()
        app.dependency_overrides[get_db] = lambda: db_override

        r = client.get("/api/v1/jobs/nonexistent-id")

    app.dependency_overrides.clear()
    assert r.status_code == 404


# --- GET /api/v1/jobs ---

def test_list_jobs(client):
    job = _make_job()
    with patch("app.api.v1.routers.jobs.JobRepository"):
        from sqlalchemy import select as sa_select
        mock_result = MagicMock()
        mock_result.scalars.return_value.all.return_value = [job]

        db_override = AsyncMock()
        db_override.execute = AsyncMock(return_value=mock_result)
        app.dependency_overrides[get_db] = lambda: db_override

        r = client.get("/api/v1/jobs")

    app.dependency_overrides.clear()
    assert r.status_code == 200
    assert isinstance(r.json(), list)


# --- GET /api/v1/jobs/{job_id}/shorts ---

def test_list_job_shorts(client):
    job = _make_job(status=JobStatus.done, shorts_count=2)
    shorts = [_make_short(idx=0), _make_short(idx=1)]

    with (
        patch("app.api.v1.routers.jobs.JobRepository") as MockJobRepo,
        patch("app.api.v1.routers.jobs.ShortRepository") as MockShortRepo,
    ):
        mock_job_repo = AsyncMock()
        mock_job_repo.get = AsyncMock(return_value=job)
        MockJobRepo.return_value = mock_job_repo

        mock_short_repo = AsyncMock()
        mock_short_repo.list_by_job = AsyncMock(return_value=shorts)
        MockShortRepo.return_value = mock_short_repo

        db_override = AsyncMock()
        app.dependency_overrides[get_db] = lambda: db_override

        r = client.get("/api/v1/jobs/test-job-id/shorts")

    app.dependency_overrides.clear()
    assert r.status_code == 200
    body = r.json()
    assert len(body) == 2
    assert body[0]["short_id"] == "short-0"
    assert body[0]["hook_type"] == "shock"


def test_list_job_shorts_job_not_found(client):
    with patch("app.api.v1.routers.jobs.JobRepository") as MockRepo:
        mock_repo = AsyncMock()
        mock_repo.get = AsyncMock(return_value=None)
        MockRepo.return_value = mock_repo

        db_override = AsyncMock()
        app.dependency_overrides[get_db] = lambda: db_override

        r = client.get("/api/v1/jobs/nonexistent/shorts")

    app.dependency_overrides.clear()
    assert r.status_code == 404


# --- DELETE /api/v1/jobs/{job_id} ---

def test_cancel_job_success(client):
    job = _make_job(status=JobStatus.analyzing)

    with (
        patch("app.api.v1.routers.jobs.JobRepository") as MockRepo,
        patch("app.workers.celery_app.celery_app") as mock_celery,
    ):
        mock_repo = AsyncMock()
        mock_repo.get = AsyncMock(return_value=job)
        mock_repo.set_status = AsyncMock()
        MockRepo.return_value = mock_repo
        mock_celery.control.revoke = MagicMock()

        db_override = AsyncMock()
        app.dependency_overrides[get_db] = lambda: db_override

        r = client.delete("/api/v1/jobs/test-job-id")

    app.dependency_overrides.clear()
    assert r.status_code == 204


def test_cancel_job_not_found(client):
    with patch("app.api.v1.routers.jobs.JobRepository") as MockRepo:
        mock_repo = AsyncMock()
        mock_repo.get = AsyncMock(return_value=None)
        MockRepo.return_value = mock_repo

        db_override = AsyncMock()
        app.dependency_overrides[get_db] = lambda: db_override

        r = client.delete("/api/v1/jobs/nonexistent")

    app.dependency_overrides.clear()
    assert r.status_code == 404


def test_cancel_job_already_done(client):
    job = _make_job(status=JobStatus.done)

    with patch("app.api.v1.routers.jobs.JobRepository") as MockRepo:
        mock_repo = AsyncMock()
        mock_repo.get = AsyncMock(return_value=job)
        MockRepo.return_value = mock_repo

        db_override = AsyncMock()
        app.dependency_overrides[get_db] = lambda: db_override

        r = client.delete("/api/v1/jobs/test-job-id")

    app.dependency_overrides.clear()
    assert r.status_code == 409


def test_cancel_job_already_failed(client):
    job = _make_job(status=JobStatus.failed)

    with patch("app.api.v1.routers.jobs.JobRepository") as MockRepo:
        mock_repo = AsyncMock()
        mock_repo.get = AsyncMock(return_value=job)
        MockRepo.return_value = mock_repo

        db_override = AsyncMock()
        app.dependency_overrides[get_db] = lambda: db_override

        r = client.delete("/api/v1/jobs/test-job-id")

    app.dependency_overrides.clear()
    assert r.status_code == 409


# --- GET /api/v1/jobs/{job_id}/manifest ---

def _make_manifest_dict(job_id: str = "test-job-id") -> dict:
    return {
        "job_id": job_id,
        "created_at": "2025-01-01T00:00:00+00:00",
        "video_title": "Test Video",
        "video_duration_sec": 120.0,
        "video_width": 1920,
        "video_height": 1080,
        "source_url": "https://youtube.com/watch?v=abc",
        "shorts_count": 1,
        "shorts": [
            {
                "short_id": "short-0",
                "title": "Short 0",
                "hook_text": "Hook",
                "hook_type": "shock",
                "virality_score": 0.9,
                "source_start_ms": 0,
                "source_end_ms": 30000,
                "duration_sec": 30.0,
                "output_path": "/data/test-job-id/short_00.mp4",
                "output_filename": "short_00.mp4",
            }
        ],
    }


def test_get_manifest_found(client):
    from app.storage.service import JobManifest

    job = _make_job(status=JobStatus.done)
    manifest = JobManifest.model_validate(_make_manifest_dict())

    with (
        patch("app.api.v1.routers.jobs.JobRepository") as MockRepo,
        patch("app.api.v1.routers.jobs.StorageService") as MockStorage,
    ):
        mock_repo = AsyncMock()
        mock_repo.get = AsyncMock(return_value=job)
        MockRepo.return_value = mock_repo

        mock_svc = AsyncMock()
        mock_svc.load_manifest = AsyncMock(return_value=manifest)
        MockStorage.return_value = mock_svc

        db_override = AsyncMock()
        app.dependency_overrides[get_db] = lambda: db_override

        r = client.get("/api/v1/jobs/test-job-id/manifest")

    app.dependency_overrides.clear()
    assert r.status_code == 200
    body = r.json()
    assert body["job_id"] == "test-job-id"
    assert body["video_title"] == "Test Video"
    assert body["shorts_count"] == 1
    assert body["shorts"][0]["short_id"] == "short-0"


def test_get_manifest_job_not_found(client):
    with patch("app.api.v1.routers.jobs.JobRepository") as MockRepo:
        mock_repo = AsyncMock()
        mock_repo.get = AsyncMock(return_value=None)
        MockRepo.return_value = mock_repo

        db_override = AsyncMock()
        app.dependency_overrides[get_db] = lambda: db_override

        r = client.get("/api/v1/jobs/nonexistent/manifest")

    app.dependency_overrides.clear()
    assert r.status_code == 404


def test_get_manifest_not_ready(client):
    from app.core.exceptions import StorageError

    job = _make_job(status=JobStatus.rendering)

    with (
        patch("app.api.v1.routers.jobs.JobRepository") as MockRepo,
        patch("app.api.v1.routers.jobs.StorageService") as MockStorage,
    ):
        mock_repo = AsyncMock()
        mock_repo.get = AsyncMock(return_value=job)
        MockRepo.return_value = mock_repo

        mock_svc = AsyncMock()
        mock_svc.load_manifest = AsyncMock(side_effect=StorageError("Manifest not found"))
        MockStorage.return_value = mock_svc

        db_override = AsyncMock()
        app.dependency_overrides[get_db] = lambda: db_override

        r = client.get("/api/v1/jobs/test-job-id/manifest")

    app.dependency_overrides.clear()
    assert r.status_code == 404

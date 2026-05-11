"""
StorageService integration tests.
Uses tmp_path — no real storage infrastructure needed.
"""
import json
from pathlib import Path

import pytest

from app.core.config import Settings
from app.core.exceptions import StorageError
from app.storage.service import JobManifest, ShortManifestEntry, StorageService


def _settings(tmp_path: Path) -> Settings:
    return Settings(
        storage_path=str(tmp_path / "storage"),
        temp_path=str(tmp_path / "temp"),
    )


def _manifest(job_id: str = "test-job", shorts: int = 2) -> JobManifest:
    return JobManifest(
        job_id=job_id,
        created_at="2025-01-01T00:00:00+00:00",
        video_title="Test Video",
        video_duration_sec=120.0,
        video_width=1920,
        video_height=1080,
        source_url="https://youtube.com/watch?v=abc",
        shorts_count=shorts,
        shorts=[
            ShortManifestEntry(
                short_id=f"short-{i}",
                title=f"Short {i}",
                hook_text="You won't believe this",
                hook_type="shock",
                virality_score=0.9 - i * 0.1,
                source_start_ms=i * 30_000,
                source_end_ms=i * 30_000 + 30_000,
                duration_sec=30.0,
                output_path=f"/data/{job_id}/short_0{i}.mp4",
                output_filename=f"short_0{i}.mp4",
            )
            for i in range(shorts)
        ],
    )


async def test_save_manifest_creates_file(tmp_path):
    svc = StorageService(_settings(tmp_path))
    m = _manifest()
    path = await svc.save_manifest(m)
    assert path.exists()
    assert path.name == "manifest.json"


async def test_save_manifest_valid_json(tmp_path):
    svc = StorageService(_settings(tmp_path))
    await svc.save_manifest(_manifest())
    path = tmp_path / "storage" / "test-job" / "manifest.json"
    data = json.loads(path.read_text())
    assert data["job_id"] == "test-job"
    assert data["video_title"] == "Test Video"
    assert data["shorts_count"] == 2
    assert len(data["shorts"]) == 2


async def test_save_manifest_creates_parent_dirs(tmp_path):
    svc = StorageService(_settings(tmp_path))
    m = _manifest(job_id="deep/nested/job")
    path = await svc.save_manifest(m)
    assert path.exists()


async def test_load_manifest_roundtrip(tmp_path):
    svc = StorageService(_settings(tmp_path))
    original = _manifest()
    await svc.save_manifest(original)
    loaded = await svc.load_manifest("test-job")
    assert loaded.job_id == original.job_id
    assert loaded.video_title == original.video_title
    assert loaded.shorts_count == original.shorts_count
    assert len(loaded.shorts) == len(original.shorts)
    assert loaded.shorts[0].short_id == original.shorts[0].short_id
    assert loaded.shorts[1].hook_type == "shock"


async def test_load_manifest_not_found_raises(tmp_path):
    svc = StorageService(_settings(tmp_path))
    with pytest.raises(StorageError, match="Manifest not found"):
        await svc.load_manifest("nonexistent-job")


async def test_manifest_exists_true_after_save(tmp_path):
    svc = StorageService(_settings(tmp_path))
    assert not svc.manifest_exists("test-job")
    await svc.save_manifest(_manifest())
    assert svc.manifest_exists("test-job")


async def test_manifest_exists_false_before_save(tmp_path):
    svc = StorageService(_settings(tmp_path))
    assert not svc.manifest_exists("never-saved")


async def test_cleanup_temp_removes_dir(tmp_path):
    settings = _settings(tmp_path)
    svc = StorageService(settings)
    temp_dir = tmp_path / "temp" / "clean-job"
    temp_dir.mkdir(parents=True)
    (temp_dir / "voiceover_00.mp3").write_bytes(b"audio")
    (temp_dir / "subtitles_00.ass").write_text("subtitle data")

    await svc.cleanup_temp("clean-job")
    assert not temp_dir.exists()


async def test_cleanup_temp_noop_when_missing(tmp_path):
    svc = StorageService(_settings(tmp_path))
    # Should not raise
    await svc.cleanup_temp("nonexistent-job")


async def test_manifest_empty_shorts(tmp_path):
    svc = StorageService(_settings(tmp_path))
    m = _manifest(shorts=0)
    await svc.save_manifest(m)
    loaded = await svc.load_manifest("test-job")
    assert loaded.shorts == []
    assert loaded.shorts_count == 0


async def test_manifest_source_url_none(tmp_path):
    svc = StorageService(_settings(tmp_path))
    m = _manifest()
    m = m.model_copy(update={"source_url": None})
    await svc.save_manifest(m)
    loaded = await svc.load_manifest("test-job")
    assert loaded.source_url is None


async def test_manifest_short_output_filename(tmp_path):
    svc = StorageService(_settings(tmp_path))
    await svc.save_manifest(_manifest())
    loaded = await svc.load_manifest("test-job")
    assert loaded.shorts[0].output_filename == "short_00.mp4"
    assert loaded.shorts[1].output_filename == "short_01.mp4"

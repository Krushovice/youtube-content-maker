"""
Integration tests for VideoIngestionService.
Uses PyAV + imageio-ffmpeg — no system ffmpeg/ffprobe required.
Run with: pytest tests/integration/test_ingestion.py -v
"""
import asyncio
from pathlib import Path

import av
import pytest

from app.core.config import get_settings
from app.core.exceptions import IngestionError, ValidationError
from app.services.ingestion import VideoIngestionService
from app.services.models import VideoMeta


def _make_test_video(path: Path, duration_sec: int = 2, width: int = 320, height: int = 240) -> None:
    """Create minimal MP4 test file using PyAV. No system ffmpeg needed."""
    container = av.open(str(path), mode="w")
    stream = container.add_stream("libx264", rate=24)
    stream.width = width
    stream.height = height
    stream.pix_fmt = "yuv420p"

    for i in range(duration_sec * 24):
        frame = av.VideoFrame(width, height, "yuv420p")
        frame.pts = i
        for packet in stream.encode(frame):
            container.mux(packet)

    for packet in stream.encode():
        container.mux(packet)
    container.close()


@pytest.fixture
def settings(tmp_path):
    s = get_settings()
    s.temp_path = str(tmp_path / "temp")
    s.storage_path = str(tmp_path / "output")
    (tmp_path / "temp").mkdir()
    (tmp_path / "output").mkdir()
    return s


@pytest.fixture
def service(settings):
    return VideoIngestionService(settings)


@pytest.mark.asyncio
async def test_ffprobe_via_av(service, tmp_path):
    """_ffprobe returns correct metadata for a real video file."""
    video = tmp_path / "test.mp4"
    _make_test_video(video, duration_sec=2, width=320, height=240)

    probe = await service._ffprobe(str(video))

    assert probe["width"] == 320
    assert probe["height"] == 240
    assert probe["duration"] == pytest.approx(2.0, abs=0.5)
    assert probe["fps"] == pytest.approx(24.0, abs=1.0)


@pytest.mark.asyncio
async def test_ingest_local_valid(service, tmp_path):
    """Local file ingestion returns correct VideoMeta."""
    video = tmp_path / "source.mp4"
    _make_test_video(video, duration_sec=3, width=640, height=360)

    meta = await service.ingest("local-test-001", url=None, file_path=str(video))

    assert isinstance(meta, VideoMeta)
    assert meta.width == 640
    assert meta.height == 360
    assert meta.duration_sec == pytest.approx(3.0, abs=1.0)
    assert meta.file_size_bytes > 0
    assert meta.title == "source"


@pytest.mark.asyncio
async def test_ingest_missing_file(service):
    with pytest.raises(ValidationError, match="not found"):
        await service.ingest("job-x", url=None, file_path="/nonexistent/video.mp4")


@pytest.mark.asyncio
async def test_ingest_no_input(service):
    with pytest.raises(ValidationError):
        await service.ingest("job-x", url=None, file_path=None)


@pytest.mark.asyncio
async def test_ingest_unsupported_format(service, tmp_path):
    bad_file = tmp_path / "video.txt"
    bad_file.write_text("not a video")

    with pytest.raises(ValidationError, match="Unsupported"):
        await service.ingest("job-x", url=None, file_path=str(bad_file))


@pytest.mark.asyncio
async def test_duration_limit(service, tmp_path, settings):
    settings.max_video_duration_sec = 1  # force tiny limit

    video = tmp_path / "long.mp4"
    _make_test_video(video, duration_sec=3)

    with pytest.raises(ValidationError, match="exceeds limit"):
        await service.ingest("job-limit", url=None, file_path=str(video))

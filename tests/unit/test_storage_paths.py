"""Unit tests for app.storage.paths — filename/structure conventions."""
import pytest
from unittest.mock import MagicMock

import app.storage.paths as paths_module
from app.storage.paths import (
    job_dir,
    short_output_path,
    subtitle_path,
    thumbnail_path,
    transcript_path,
    video_path,
    voiceover_path,
)


@pytest.fixture(autouse=True)
def mock_settings(monkeypatch):
    settings = MagicMock()
    settings.storage_path = "/data/output"
    settings.temp_path = "/data/temp"
    monkeypatch.setattr(paths_module, "_settings", lambda: settings)


def test_job_dir():
    p = job_dir("abc-123")
    assert str(p) == "/data/output/abc-123"


def test_video_path_default_ext():
    p = video_path("abc-123")
    assert p.name == "source.mp4"
    assert "abc-123" in str(p)


def test_video_path_custom_ext():
    p = video_path("abc-123", "webm")
    assert p.name == "source.webm"


def test_transcript_path():
    p = transcript_path("abc-123")
    assert p.name == "transcript.json"
    assert "abc-123" in str(p)


def test_voiceover_path_zero_padded():
    p0 = voiceover_path("abc-123", 0)
    p9 = voiceover_path("abc-123", 9)
    assert p0.name == "voiceover_00.mp3"
    assert p9.name == "voiceover_09.mp3"


def test_subtitle_path_default_fmt():
    p = subtitle_path("abc-123", 0)
    assert p.name == "subtitles_00.ass"


def test_subtitle_path_custom_fmt():
    p = subtitle_path("abc-123", 1, "srt")
    assert p.name == "subtitles_01.srt"


def test_short_output_path_zero_padded():
    p0 = short_output_path("abc-123", 0)
    p5 = short_output_path("abc-123", 5)
    assert p0.name == "short_00.mp4"
    assert p5.name == "short_05.mp4"
    assert "abc-123" in str(p0)


def test_thumbnail_path_zero_padded():
    p = thumbnail_path("abc-123", 2)
    assert p.name == "thumb_02.jpg"
    assert "abc-123" in str(p)


def test_temp_paths_under_temp_dir():
    assert str(video_path("j")).startswith("/data/temp")
    assert str(transcript_path("j")).startswith("/data/temp")
    assert str(voiceover_path("j", 0)).startswith("/data/temp")


def test_output_paths_under_storage_dir():
    assert str(short_output_path("j", 0)).startswith("/data/output")
    assert str(thumbnail_path("j", 0)).startswith("/data/output")

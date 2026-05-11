"""
Integration tests for TranscriptionService.
Uses PyAV to generate test audio/video — no system binaries needed.
Run with: pytest tests/integration/test_transcription.py -v
Whisper model 'base' (~150MB) downloads on first run.
"""
import math
from pathlib import Path

import av
import numpy as np
import pytest

from app.core.config import get_settings
from app.core.exceptions import TranscriptionError
from app.services.models import Transcript
from app.transcription.audio import extract_audio_wav
from app.transcription.service import TranscriptionService


def _make_video_with_audio(path: Path, duration_sec: float = 3.0, freq_hz: float = 440.0) -> None:
    """Create MP4 with a sine-wave audio track (pure tone, detectable by Whisper as silence/noise)."""
    sample_rate = 16000
    container = av.open(str(path), mode="w")

    # Video stream
    v_stream = container.add_stream("libx264", rate=24)
    v_stream.width = 320
    v_stream.height = 240
    v_stream.pix_fmt = "yuv420p"

    # Audio stream
    a_stream = container.add_stream("aac", rate=sample_rate)
    a_stream.layout = "mono"

    num_frames = int(duration_sec * 24)
    for i in range(num_frames):
        vf = av.VideoFrame(320, 240, "yuv420p")
        vf.pts = i
        for pkt in v_stream.encode(vf):
            container.mux(pkt)

    # Generate sine audio
    total_samples = int(duration_sec * sample_rate)
    chunk = 1024
    pts = 0
    for offset in range(0, total_samples, chunk):
        n = min(chunk, total_samples - offset)
        t = (offset + np.arange(n)) / sample_rate
        wave = (np.sin(2 * math.pi * freq_hz * t) * 16000).astype(np.int16)
        af = av.AudioFrame.from_ndarray(wave.reshape(1, -1), format="s16", layout="mono")
        af.sample_rate = sample_rate
        af.pts = pts
        pts += n
        for pkt in a_stream.encode(af):
            container.mux(pkt)

    for pkt in v_stream.encode(None):
        container.mux(pkt)
    for pkt in a_stream.encode(None):
        container.mux(pkt)
    container.close()


def _make_silent_video(path: Path, duration_sec: float = 2.0) -> None:
    """Video with silent audio track."""
    sample_rate = 16000
    container = av.open(str(path), mode="w")

    v_stream = container.add_stream("libx264", rate=24)
    v_stream.width = 160
    v_stream.height = 120
    v_stream.pix_fmt = "yuv420p"

    a_stream = container.add_stream("aac", rate=sample_rate)
    a_stream.layout = "mono"

    for i in range(int(duration_sec * 24)):
        vf = av.VideoFrame(160, 120, "yuv420p")
        vf.pts = i
        for pkt in v_stream.encode(vf):
            container.mux(pkt)

    silence = np.zeros((1, int(duration_sec * sample_rate)), dtype=np.int16)
    af = av.AudioFrame.from_ndarray(silence, format="s16", layout="mono")
    af.sample_rate = sample_rate
    af.pts = 0
    for pkt in a_stream.encode(af):
        container.mux(pkt)

    for pkt in v_stream.encode(None):
        container.mux(pkt)
    for pkt in a_stream.encode(None):
        container.mux(pkt)
    container.close()


@pytest.fixture
def settings(tmp_path):
    s = get_settings()
    s.temp_path = str(tmp_path / "temp")
    s.storage_path = str(tmp_path / "output")
    s.whisper_model = "tiny"  # smallest model for fast tests
    s.whisper_device = "cpu"
    s.whisper_compute_type = "int8"
    (tmp_path / "temp").mkdir()
    (tmp_path / "output").mkdir()
    return s


@pytest.fixture
def service(settings):
    return TranscriptionService(settings)


@pytest.mark.asyncio
async def test_audio_extraction(tmp_path, settings):
    """Audio WAV extracted from video has correct format."""
    video = tmp_path / "source.mp4"
    _make_video_with_audio(video)

    wav_out = str(tmp_path / "audio.wav")
    result = await extract_audio_wav(str(video), wav_out)

    assert Path(result).exists()
    assert Path(result).stat().st_size > 0

    # Verify WAV is valid and has correct sample rate
    container = av.open(result)
    audio = next(s for s in container.streams if s.type == "audio")
    assert audio.sample_rate == 16000
    container.close()


@pytest.mark.asyncio
async def test_audio_extraction_no_audio(tmp_path):
    """Video without audio stream raises TranscriptionError."""
    video = tmp_path / "no_audio.mp4"
    container = av.open(str(video), mode="w")
    v_stream = container.add_stream("libx264", rate=24)
    v_stream.width = 160
    v_stream.height = 120
    v_stream.pix_fmt = "yuv420p"
    for i in range(24):
        vf = av.VideoFrame(160, 120, "yuv420p")
        vf.pts = i
        for pkt in v_stream.encode(vf):
            container.mux(pkt)
    for pkt in v_stream.encode(None):
        container.mux(pkt)
    container.close()

    with pytest.raises(TranscriptionError, match="No audio stream"):
        await extract_audio_wav(str(video), str(tmp_path / "out.wav"))


@pytest.mark.asyncio
async def test_transcribe_returns_transcript(service, tmp_path):
    """Transcription returns valid Transcript structure. Sine tone = no speech segments (correct VAD behavior)."""
    video = tmp_path / "source.mp4"
    _make_video_with_audio(video, duration_sec=3.0)

    transcript = await service.transcribe("test-job-001", str(video))

    assert isinstance(transcript, Transcript)
    assert transcript.language  # language always detected
    assert transcript.duration_sec > 0
    # VAD correctly filters non-speech (sine tone) → empty segments is valid
    for seg in transcript.segments:
        assert seg.start >= 0
        assert seg.end > seg.start
        for word in seg.words:
            assert word.start >= 0
            assert word.end > word.start
            assert 0.0 <= word.probability <= 1.0


@pytest.mark.asyncio
async def test_transcript_persisted_to_disk(service, tmp_path, settings):
    """Transcript JSON always written to temp dir, even with no speech segments."""
    from app.storage.paths import transcript_path

    video = tmp_path / "source.mp4"
    _make_video_with_audio(video, duration_sec=2.0)

    await service.transcribe("persist-test-001", str(video))

    t_path = transcript_path("persist-test-001")
    assert t_path.exists(), f"Transcript file not found at {t_path}"
    content = t_path.read_text()
    assert "language" in content
    assert "segments" in content
    assert "duration_sec" in content


@pytest.mark.asyncio
async def test_transcript_model_serialization(service, tmp_path):
    """Transcript round-trips through JSON without data loss."""
    video = tmp_path / "source.mp4"
    _make_video_with_audio(video, duration_sec=2.0)

    transcript = await service.transcribe("serial-test-001", str(video))
    json_str = transcript.model_dump_json()
    restored = Transcript.model_validate_json(json_str)

    assert restored.language == transcript.language
    assert restored.duration_sec == pytest.approx(transcript.duration_sec, rel=0.01)
    assert len(restored.segments) == len(transcript.segments)
    assert restored.word_count == transcript.word_count

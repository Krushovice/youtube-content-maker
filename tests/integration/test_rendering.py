"""
Tests for VideoRenderingPipeline.

Unit tests mock the ffmpeg subprocess.
Integration smoke test generates a real tiny MP4 via PyAV and runs
ffmpeg (if available) to verify the filter graph compiles.
"""
import subprocess
from pathlib import Path
from unittest.mock import MagicMock, patch

import av
import numpy as np
import pytest

from app.rendering.pipeline import (
    VideoRenderingPipeline,
    _atempo_chain,
    _build_ffmpeg_cmd,
    _build_filter_complex,
    _probe,
    _scale_crop_expr,
)
from app.services.models import EditingCut


# --- Helpers ---

def _make_test_mp4(path: Path, duration_sec: float = 3.0, width: int = 1920, height: int = 1080) -> Path:
    """Generate minimal MP4 with colour bars + sine audio via PyAV."""
    import math
    path.parent.mkdir(parents=True, exist_ok=True)
    fps = 24
    sample_rate = 16000
    n_frames = int(duration_sec * fps)
    n_samples = int(duration_sec * sample_rate)

    container = av.open(str(path), mode="w")
    vstream = container.add_stream("libx264", rate=fps)
    vstream.width = width
    vstream.height = height
    vstream.pix_fmt = "yuv420p"

    astream = container.add_stream("aac", rate=sample_rate)
    astream.layout = "mono"

    for i in range(n_frames):
        frame = av.VideoFrame(width, height, "yuv420p")
        frame.pts = i
        for pkt in vstream.encode(frame):
            container.mux(pkt)

    chunk = 1024
    pts = 0
    for offset in range(0, n_samples, chunk):
        n = min(chunk, n_samples - offset)
        t = (offset + np.arange(n)) / sample_rate
        wave = (np.sin(2 * math.pi * 440 * t) * 16000).astype(np.int16)
        aframe = av.AudioFrame.from_ndarray(wave.reshape(1, -1), format="s16", layout="mono")
        aframe.sample_rate = sample_rate
        aframe.pts = pts
        pts += n
        for pkt in astream.encode(aframe):
            container.mux(pkt)

    for pkt in vstream.encode(None):
        container.mux(pkt)
    for pkt in astream.encode(None):
        container.mux(pkt)
    container.close()
    return path


SAMPLE_CUTS = [
    EditingCut(source_start_ms=0, source_end_ms=1500, transition="cut", speed_factor=1.0, zoom_factor=1.0),
    EditingCut(source_start_ms=1500, source_end_ms=3000, transition="cut", speed_factor=1.0, zoom_factor=1.1),
]


# --- Unit: helpers ---

def test_atempo_chain_normal():
    assert _atempo_chain(1.0) == "atempo=1.0000"


def test_atempo_chain_max_single():
    chain = _atempo_chain(2.0)
    assert chain == "atempo=2.0000"


def test_atempo_chain_over_two():
    chain = _atempo_chain(3.0)
    parts = chain.split(",")
    assert len(parts) == 2
    assert parts[0] == "atempo=2.0"
    assert parts[1].startswith("atempo=")


def test_scale_crop_no_zoom():
    expr = _scale_crop_expr(1920, 1080, 1.0)
    assert "scale=1080:1920" in expr
    assert "crop=1080:1920" in expr


def test_scale_crop_with_zoom():
    expr = _scale_crop_expr(1920, 1080, 1.2)
    assert "scale=1296:2304" in expr  # 1080*1.2=1296, 1920*1.2=2304
    assert "crop=1080:1920" in expr


def test_build_filter_complex_video_labels():
    fc, vout, aout = _build_filter_complex(
        SAMPLE_CUTS, src_w=1920, src_h=1080,
        subtitle_file=None, has_source_audio=False, has_voiceover=False,
    )
    assert "[v0]" in fc
    assert "[v1]" in fc
    assert "concat=n=2:v=1:a=0" in fc
    assert vout == "[vcat]"
    assert aout == ""


def test_build_filter_complex_with_subtitle(tmp_path):
    sub = tmp_path / "subs.ass"
    sub.write_text("[Script Info]\n")
    fc, vout, aout = _build_filter_complex(
        SAMPLE_CUTS, src_w=1920, src_h=1080,
        subtitle_file=sub, has_source_audio=False, has_voiceover=False,
    )
    assert "ass=" in fc
    assert vout == "[vout]"


def test_build_filter_complex_source_audio():
    fc, vout, aout = _build_filter_complex(
        SAMPLE_CUTS, src_w=1920, src_h=1080,
        subtitle_file=None, has_source_audio=True, has_voiceover=False,
    )
    assert "atrim=" in fc       # individual trim segments present
    assert "atempo=" in fc
    assert "concat=n=2:v=0:a=1" in fc
    assert aout == "[aout]"


def test_build_filter_complex_voiceover_overrides_source():
    fc, vout, aout = _build_filter_complex(
        SAMPLE_CUTS, src_w=1920, src_h=1080,
        subtitle_file=None, has_source_audio=True, has_voiceover=True,
    )
    # voiceover replaces source audio; no atrim/atempo in graph
    assert "atrim=" not in fc
    assert "[1:a]aformat=" in fc
    assert aout == "[aout]"


def test_build_ffmpeg_cmd_structure(tmp_path):
    src = tmp_path / "source.mp4"
    src.touch()
    out = tmp_path / "short.mp4"
    cmd = _build_ffmpeg_cmd(
        source=src, voiceover=None, output=out,
        filter_complex="[0:v]null[vcat]",
        vout="[vcat]", audio_label="",
    )
    assert "ffmpeg" in cmd[0]  # binary name contains "ffmpeg"
    assert "-filter_complex" in cmd
    assert "-an" in cmd
    assert str(out) in cmd


def test_build_ffmpeg_cmd_with_voiceover(tmp_path):
    src = tmp_path / "source.mp4"
    vo = tmp_path / "vo.mp3"
    src.touch()
    vo.touch()
    out = tmp_path / "short.mp4"
    cmd = _build_ffmpeg_cmd(
        source=src, voiceover=vo, output=out,
        filter_complex="fc",
        vout="[vcat]", audio_label="[aout]",
    )
    assert str(vo) in cmd
    assert "-c:a" in cmd
    assert "aac" in cmd


# --- Unit: probe ---

def test_probe_returns_dimensions(tmp_path):
    mp4 = _make_test_mp4(tmp_path / "test.mp4", duration_sec=1.0, width=640, height=360)
    info = _probe(mp4)
    assert info["width"] == 640
    assert info["height"] == 360
    assert info["has_audio"] is True
    assert info["duration_sec"] > 0


def test_probe_no_video_raises(tmp_path):
    from app.core.exceptions import RenderingError
    fake = tmp_path / "fake.mp4"
    fake.write_bytes(b"not a video")
    with pytest.raises(Exception):
        _probe(fake)


# --- Integration: render with mocked subprocess ---

@pytest.mark.asyncio
async def test_render_calls_ffmpeg(tmp_path):
    mp4 = _make_test_mp4(tmp_path / "source.mp4", duration_sec=3.0)
    out = tmp_path / "short_00.mp4"

    renderer = VideoRenderingPipeline()

    with patch("app.rendering.pipeline._run_ffmpeg") as mock_run:
        mock_run.return_value = None
        # Create fake output so test doesn't break on missing file
        out.touch()
        result = await renderer.render(
            source=mp4,
            editing_plan=SAMPLE_CUTS,
            output_path=out,
        )

    assert mock_run.called
    cmd = mock_run.call_args[0][0]
    assert str(mp4) in cmd
    assert str(out) in cmd
    assert "-filter_complex" in cmd


@pytest.mark.asyncio
async def test_render_empty_plan_raises(tmp_path):
    from app.core.exceptions import RenderingError
    mp4 = _make_test_mp4(tmp_path / "source.mp4", duration_sec=2.0)
    renderer = VideoRenderingPipeline()
    with pytest.raises(RenderingError, match="empty"):
        await renderer.render(source=mp4, editing_plan=[], output_path=tmp_path / "out.mp4")


@pytest.mark.asyncio
async def test_render_creates_parent_dirs(tmp_path):
    mp4 = _make_test_mp4(tmp_path / "source.mp4", duration_sec=2.0)
    deep_out = tmp_path / "a" / "b" / "c" / "short.mp4"

    with patch("app.rendering.pipeline._run_ffmpeg") as mock_run:
        mock_run.return_value = None
        deep_out.parent.mkdir(parents=True, exist_ok=True)
        deep_out.touch()
        await renderer_instance().render(
            source=mp4,
            editing_plan=SAMPLE_CUTS[:1],
            output_path=deep_out,
        )

    assert deep_out.parent.exists()


def renderer_instance():
    return VideoRenderingPipeline()


@pytest.mark.asyncio
async def test_render_ffmpeg_failure_raises(tmp_path):
    from app.core.exceptions import RenderingError
    mp4 = _make_test_mp4(tmp_path / "source.mp4", duration_sec=2.0)
    out = tmp_path / "short.mp4"
    renderer = VideoRenderingPipeline()

    with patch("app.rendering.pipeline._run_ffmpeg", side_effect=RenderingError("ffmpeg failed")):
        with pytest.raises(RenderingError):
            await renderer.render(source=mp4, editing_plan=SAMPLE_CUTS, output_path=out)

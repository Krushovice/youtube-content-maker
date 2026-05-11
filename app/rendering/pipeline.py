"""
VideoRenderingPipeline: assembles a Short from source video cuts.

Pipeline per Short:
  1. Trim each EditingCut from source
  2. Scale + center-crop to 9:16 (1080x1920)
  3. Apply zoom (scale up → crop back)
  4. Apply speed (setpts / atempo)
  5. Concat all cuts
  6. Burn ASS subtitles (libass)
  7. Mix voiceover (replaces source audio when provided)
"""
from __future__ import annotations

import asyncio
import subprocess
from pathlib import Path

import av
import imageio_ffmpeg

from app.core.exceptions import RenderingError
from app.core.logging import get_logger
from app.services.models import EditingCut

logger = get_logger(__name__)

_FFMPEG = imageio_ffmpeg.get_ffmpeg_exe()

# Output spec
_OUT_W = 1080
_OUT_H = 1920
_OUT_FPS = 30
_OUT_SAR = "1:1"


def _probe(video_path: Path) -> dict:
    """Return {width, height, duration_sec} via PyAV (no subprocess)."""
    with av.open(str(video_path)) as container:
        vs = next((s for s in container.streams if s.type == "video"), None)
        if vs is None:
            raise RenderingError(f"No video stream in {video_path}")
        width = vs.width
        height = vs.height
        duration = float(container.duration or 0) / av.time_base
        has_audio = any(s.type == "audio" for s in container.streams)
    return {"width": width, "height": height, "duration_sec": duration, "has_audio": has_audio}


def _scale_crop_expr(src_w: int, src_h: int, zoom: float) -> str:
    """
    Build scale+crop filter chain that converts any source resolution to 1080x1920.

    Strategy:
      1. Scale to fill 9:16 bounding box (scale up to cover, keep AR).
      2. Center-crop to exactly 1080x1920.
      3. Apply zoom (scale up by zoom_factor, re-crop).
    """
    target_w = _OUT_W * zoom
    target_h = _OUT_H * zoom

    # Scale to cover: whichever axis needs more scaling drives the scale
    # scale=w:h:force_original_aspect_ratio=increase then crop
    scale_w = int(target_w)
    scale_h = int(target_h)

    crop_x = f"(iw-{_OUT_W})/2"
    crop_y = f"(ih-{_OUT_H})/2"

    return (
        f"scale={scale_w}:{scale_h}:force_original_aspect_ratio=increase,"
        f"crop={_OUT_W}:{_OUT_H}:{crop_x}:{crop_y}"
    )


def _build_filter_complex(
    cuts: list[EditingCut],
    src_w: int,
    src_h: int,
    subtitle_file: Path | None,
    has_source_audio: bool,
    has_voiceover: bool,
) -> tuple[str, str, str]:
    """
    Returns (filter_complex_string, video_output_label, audio_output_label).
    audio_output_label is "" when no audio output.
    """
    n = len(cuts)
    vparts: list[str] = []
    apart: list[str] = []

    for i, cut in enumerate(cuts):
        start_s = cut.source_start_ms / 1000
        end_s = cut.source_end_ms / 1000
        speed = max(0.5, min(cut.speed_factor, 4.0))  # atempo range 0.5–4.0
        zoom = max(1.0, cut.zoom_factor)

        scale_crop = _scale_crop_expr(src_w, src_h, zoom)
        pts_expr = f"PTS/{speed}"

        vparts.append(
            f"[0:v]trim=start={start_s}:end={end_s},"
            f"setpts=PTS-STARTPTS,"
            f"{scale_crop},"
            f"fps={_OUT_FPS},"
            f"setpts={pts_expr}[v{i}]"
        )

        if has_source_audio and not has_voiceover:
            # Build audio speed chain (atempo only accepts 0.5–2.0; chain for >2.0)
            atempo_chain = _atempo_chain(speed)
            apart.append(
                f"[0:a]atrim=start={start_s}:end={end_s},"
                f"asetpts=PTS-STARTPTS,"
                f"{atempo_chain}[a{i}]"
            )

    # Concat video
    v_labels = "".join(f"[v{i}]" for i in range(n))
    concat_video = f"{v_labels}concat=n={n}:v=1:a=0[vcat]"

    # Subtitle burn
    if subtitle_file:
        # Escape path for ffmpeg filter (colons and backslashes)
        esc_path = str(subtitle_file).replace("\\", "/").replace(":", "\\:")
        sub_filter = f"[vcat]ass='{esc_path}'[vout]"
        vout = "[vout]"
    else:
        sub_filter = ""
        vout = "[vcat]"

    # Audio output
    aout = ""
    if has_voiceover:
        # voiceover is input index 1; remap to stereo aac
        aout = "[1:a]aformat=channel_layouts=stereo[aout]"
        audio_label = "[aout]"
    elif has_source_audio and apart:
        a_labels = "".join(f"[a{i}]" for i in range(n))
        aout = f"{a_labels}concat=n={n}:v=0:a=1[aout]"
        audio_label = "[aout]"
    else:
        audio_label = ""

    parts = [p for p in [*vparts, concat_video, sub_filter, *apart, aout] if p]
    filter_complex = ";\n".join(parts)
    return filter_complex, vout, audio_label


def _atempo_chain(speed: float) -> str:
    """Build atempo filter chain. atempo accepts [0.5, 2.0]; chain filters for speed > 2.0."""
    if speed <= 2.0:
        return f"atempo={speed:.4f}"
    filters: list[str] = []
    remaining = speed
    while remaining > 2.0:
        filters.append("atempo=2.0")
        remaining /= 2.0
    filters.append(f"atempo={remaining:.4f}")
    return ",".join(filters)


def _build_ffmpeg_cmd(
    source: Path,
    voiceover: Path | None,
    output: Path,
    filter_complex: str,
    vout: str,
    audio_label: str,
) -> list[str]:
    cmd = [_FFMPEG, "-y"]
    cmd += ["-i", str(source)]
    if voiceover:
        cmd += ["-i", str(voiceover)]

    cmd += ["-filter_complex", filter_complex]
    cmd += ["-map", vout]

    if audio_label:
        cmd += ["-map", audio_label]
        cmd += ["-c:a", "aac", "-b:a", "192k", "-ar", "44100"]
    else:
        cmd += ["-an"]

    cmd += [
        "-c:v", "libx264",
        "-preset", "fast",
        "-crf", "23",
        "-pix_fmt", "yuv420p",
        "-movflags", "+faststart",
        str(output),
    ]
    return cmd


class VideoRenderingPipeline:
    def __init__(self) -> None:
        self._log = logger

    async def render(
        self,
        source: Path,
        editing_plan: list[EditingCut],
        output_path: Path,
        subtitle_file: Path | None = None,
        voiceover: Path | None = None,
    ) -> Path:
        log = self._log.bind(source=str(source), output=str(output_path))
        log.info("rendering.start", cuts=len(editing_plan))

        if not editing_plan:
            raise RenderingError("editing_plan is empty — nothing to render")

        info = await asyncio.get_event_loop().run_in_executor(None, _probe, source)
        log.info("rendering.probe", **info)

        has_vo = voiceover is not None and voiceover.exists()
        filter_complex, vout, audio_label = _build_filter_complex(
            editing_plan,
            src_w=info["width"],
            src_h=info["height"],
            subtitle_file=subtitle_file,
            has_source_audio=info["has_audio"],
            has_voiceover=has_vo,
        )

        output_path.parent.mkdir(parents=True, exist_ok=True)
        cmd = _build_ffmpeg_cmd(source, voiceover if has_vo else None, output_path, filter_complex, vout, audio_label)

        log.info("rendering.ffmpeg_start")
        await asyncio.get_event_loop().run_in_executor(None, _run_ffmpeg, cmd, log)
        log.info("rendering.done", output=str(output_path))
        return output_path


def _run_ffmpeg(cmd: list[str], log) -> None:
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        log.error("rendering.ffmpeg_error", stderr=result.stderr[-2000:])
        raise RenderingError(f"ffmpeg failed (exit {result.returncode}): {result.stderr[-500:]}")
    if result.stderr:
        log.debug("rendering.ffmpeg_stderr", stderr=result.stderr[-500:])

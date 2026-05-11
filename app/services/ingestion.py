import asyncio
import os
import shutil
from pathlib import Path

import imageio_ffmpeg
import yt_dlp
from structlog.stdlib import BoundLogger
from tenacity import retry, stop_after_attempt, wait_exponential

from app.core.config import Settings
from app.core.exceptions import IngestionError, ValidationError
from app.core.logging import get_logger
from app.services.models import VideoMeta
from app.storage import paths as storage

FFMPEG_BIN = imageio_ffmpeg.get_ffmpeg_exe()
FFPROBE_BIN = str(Path(FFMPEG_BIN).parent / Path(FFMPEG_BIN).name.replace("ffmpeg", "ffprobe"))


class VideoIngestionService:
    def __init__(self, settings: Settings, logger: BoundLogger | None = None) -> None:
        self._settings = settings
        self._log = logger or get_logger(__name__)

    async def ingest(self, job_id: str, url: str | None, file_path: str | None) -> VideoMeta:
        storage.ensure_dirs(job_id)

        if url:
            return await self._download_youtube(job_id, url)
        if file_path:
            return await self._ingest_local(job_id, file_path)
        raise ValidationError("Provide either url or file_path")

    @retry(
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=2, min=4, max=30),
        reraise=True,
    )
    async def _download_youtube(self, job_id: str, url: str) -> VideoMeta:
        log = self._log.bind(job_id=job_id, url=url)
        log.info("ingestion.download.start")

        output_tmpl = str(storage.temp_dir(job_id) / "source.%(ext)s")

        ydl_opts = {
            "format": "bestvideo[ext=mp4][height<=1080]+bestaudio[ext=m4a]/best[ext=mp4]/best",
            "outtmpl": output_tmpl,
            "quiet": True,
            "no_warnings": True,
            "merge_output_format": "mp4",
            "socket_timeout": 30,
            "retries": 3,
            "fragment_retries": 3,
            "writeinfojson": False,
            "noplaylist": True,
        }

        info = await asyncio.get_event_loop().run_in_executor(
            None, self._run_yt_dlp, url, ydl_opts
        )

        duration = float(info.get("duration") or 0)
        if duration > self._settings.max_video_duration_sec:
            raise ValidationError(
                f"Video duration {duration:.0f}s exceeds limit "
                f"{self._settings.max_video_duration_sec}s"
            )

        video_file = storage.temp_dir(job_id) / "source.mp4"
        if not video_file.exists():
            # yt-dlp may produce a different extension — find and rename
            candidates = list(storage.temp_dir(job_id).glob("source.*"))
            candidates = [c for c in candidates if c.suffix not in (".json", ".part")]
            if not candidates:
                raise IngestionError("Download completed but output file not found")
            actual = candidates[0]
            if actual.suffix != ".mp4":
                video_file = actual.with_suffix(actual.suffix)

        probe = await self._ffprobe(str(video_file))
        log.info("ingestion.download.done", duration_sec=duration, file=str(video_file))

        return VideoMeta(
            title=info.get("title") or "Untitled",
            description=info.get("description") or "",
            channel=info.get("uploader") or info.get("channel") or "",
            duration_sec=duration,
            width=probe["width"],
            height=probe["height"],
            fps=probe["fps"],
            file_path=str(video_file),
            file_size_bytes=video_file.stat().st_size,
            source_url=url,
            thumbnail_url=info.get("thumbnail"),
            upload_date=info.get("upload_date"),
            raw_info={k: v for k, v in info.items() if isinstance(v, (str, int, float, bool))},
        )

    async def _ingest_local(self, job_id: str, file_path: str) -> VideoMeta:
        log = self._log.bind(job_id=job_id, file=file_path)
        log.info("ingestion.local.start")

        src = Path(file_path)
        if not src.exists():
            raise ValidationError(f"File not found: {file_path}")
        if src.suffix.lower() not in {".mp4", ".mov", ".mkv", ".webm", ".avi"}:
            raise ValidationError(f"Unsupported format: {src.suffix}")

        dst = storage.video_path(job_id, src.suffix.lstrip("."))
        if src != dst:
            shutil.copy2(str(src), str(dst))

        probe = await self._ffprobe(str(dst))

        if probe["duration"] > self._settings.max_video_duration_sec:
            raise ValidationError(
                f"Video duration {probe['duration']:.0f}s exceeds limit "
                f"{self._settings.max_video_duration_sec}s"
            )

        log.info("ingestion.local.done", duration_sec=probe["duration"])

        return VideoMeta(
            title=src.stem,
            duration_sec=probe["duration"],
            width=probe["width"],
            height=probe["height"],
            fps=probe["fps"],
            file_path=str(dst),
            file_size_bytes=dst.stat().st_size,
        )

    def _run_yt_dlp(self, url: str, opts: dict) -> dict:
        # Inject bundled ffmpeg so yt-dlp can merge streams without system binary
        opts = {**opts, "ffmpeg_location": str(Path(FFMPEG_BIN).parent)}
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=True)
            if info is None:
                raise IngestionError("yt-dlp returned no info")
            return ydl.sanitize_info(info)

    async def _ffprobe(self, file_path: str) -> dict:
        """Probe video metadata using PyAV (bundles its own ffmpeg libs, no system binary needed)."""
        import av

        def _probe() -> dict:
            try:
                container = av.open(file_path)
            except av.AVError as e:
                raise IngestionError(f"Cannot open video file: {e}") from e

            video = next(
                (s for s in container.streams if s.type == "video"), None
            )
            if video is None:
                container.close()
                raise IngestionError("No video stream found in file")

            fps = float(video.average_rate or video.base_rate or 0)
            duration = float(container.duration or 0) / 1_000_000  # microseconds → seconds
            if duration == 0 and video.duration and video.time_base:
                duration = float(video.duration * video.time_base)

            result = {
                "width": video.width,
                "height": video.height,
                "fps": round(fps, 3),
                "duration": duration,
                "codec": video.codec_context.name if video.codec_context else "",
            }
            container.close()
            return result

        return await asyncio.get_event_loop().run_in_executor(None, _probe)

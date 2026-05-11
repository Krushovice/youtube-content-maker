import asyncio
from pathlib import Path

from faster_whisper import WhisperModel
from structlog.stdlib import BoundLogger

from app.core.config import Settings
from app.core.exceptions import TranscriptionError
from app.core.logging import get_logger
from app.services.models import Transcript, TranscriptSegment, TranscriptWord
from app.storage import paths as storage
from app.transcription.audio import extract_audio_wav

_MODEL_CACHE: dict[str, WhisperModel] = {}


def _get_model(model_size: str, device: str, compute_type: str) -> WhisperModel:
    key = f"{model_size}:{device}:{compute_type}"
    if key not in _MODEL_CACHE:
        _MODEL_CACHE[key] = WhisperModel(model_size, device=device, compute_type=compute_type)
    return _MODEL_CACHE[key]


class TranscriptionService:
    def __init__(self, settings: Settings, logger: BoundLogger | None = None) -> None:
        self._settings = settings
        self._log = logger or get_logger(__name__)
        self._model_size = getattr(settings, "whisper_model", "base")
        self._device = getattr(settings, "whisper_device", "cpu")
        self._compute_type = getattr(settings, "whisper_compute_type", "int8")

    async def transcribe(
        self,
        job_id: str,
        video_path: str,
        language: str | None = None,
    ) -> Transcript:
        log = self._log.bind(job_id=job_id, video=video_path, model=self._model_size)
        log.info("transcription.start")

        storage.ensure_dirs(job_id)
        audio_path = str(storage.temp_dir(job_id) / "audio.wav")

        log.info("transcription.audio_extract")
        await extract_audio_wav(video_path, audio_path)

        log.info("transcription.whisper_run", language=language or "auto")
        transcript = await asyncio.get_event_loop().run_in_executor(
            None,
            self._run_whisper,
            audio_path,
            language,
        )

        # Persist transcript JSON
        transcript_file = storage.transcript_path(job_id)
        transcript_file.write_text(transcript.model_dump_json(indent=2))
        log.info(
            "transcription.done",
            language=transcript.language,
            segments=len(transcript.segments),
            words=transcript.word_count,
        )
        return transcript

    def _run_whisper(self, audio_path: str, language: str | None) -> Transcript:
        model = _get_model(self._model_size, self._device, self._compute_type)

        segments_gen, info = model.transcribe(
            audio_path,
            language=language,
            word_timestamps=True,
            vad_filter=True,
            vad_parameters={"min_silence_duration_ms": 500},
            beam_size=5,
        )

        segments: list[TranscriptSegment] = []
        total_words = 0

        for seg in segments_gen:
            words: list[TranscriptWord] = []
            if seg.words:
                for w in seg.words:
                    words.append(
                        TranscriptWord(
                            word=w.word,
                            start=round(w.start, 3),
                            end=round(w.end, 3),
                            probability=round(w.probability, 4),
                        )
                    )
            total_words += len(words)
            segments.append(
                TranscriptSegment(
                    id=seg.id,
                    start=round(seg.start, 3),
                    end=round(seg.end, 3),
                    text=seg.text.strip(),
                    words=words,
                )
            )

        if not segments:
            import structlog
            structlog.get_logger(__name__).warning(
                "transcription.no_speech",
                audio=audio_path,
                language=info.language,
            )

        return Transcript(
            language=info.language,
            duration_sec=info.duration,
            segments=segments,
            word_count=total_words,
        )

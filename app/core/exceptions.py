class AppError(Exception):
    """Base application error."""

    def __init__(self, message: str, code: str | None = None) -> None:
        super().__init__(message)
        self.code = code or self.__class__.__name__


class IngestionError(AppError):
    """Video download or extraction failed."""


class TranscriptionError(AppError):
    """Transcription failed."""


class AIError(AppError):
    """LLM call failed."""


class RenderingError(AppError):
    """ffmpeg rendering failed."""


class StorageError(AppError):
    """File storage operation failed."""


class ValidationError(AppError):
    """Input validation failed."""


class JobNotFoundError(AppError):
    """Pipeline job not found."""

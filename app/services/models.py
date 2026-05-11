from typing import Any
from pydantic import BaseModel, Field

from app.hooks.scoring import HookType


class VideoMeta(BaseModel):
    title: str
    description: str = ""
    channel: str = ""
    duration_sec: float
    width: int
    height: int
    fps: float
    file_path: str
    file_size_bytes: int
    source_url: str | None = None
    thumbnail_url: str | None = None
    upload_date: str | None = None
    raw_info: dict[str, Any] = Field(default_factory=dict)


class TranscriptWord(BaseModel):
    word: str
    start: float
    end: float
    probability: float = 1.0


class TranscriptSegment(BaseModel):
    id: int
    start: float
    end: float
    text: str
    words: list[TranscriptWord] = Field(default_factory=list)
    speaker: str | None = None


class Transcript(BaseModel):
    language: str
    duration_sec: float
    segments: list[TranscriptSegment]
    word_count: int = 0

    def full_text(self) -> str:
        return " ".join(s.text.strip() for s in self.segments)


class ViralMoment(BaseModel):
    start_ms: int
    end_ms: int
    transcript: str
    virality_score: float = Field(ge=0.0, le=1.0)
    hook_type: HookType
    emotion_intensity: float = Field(ge=0.0, le=1.0)
    hook_strength: float = Field(ge=0.0, le=1.0)
    replay_probability: float = Field(ge=0.0, le=1.0)
    reasoning: str = ""


class SubtitleCue(BaseModel):
    start_ms: int
    end_ms: int
    text: str
    highlight_word: str | None = None


class EditingCut(BaseModel):
    source_start_ms: int
    source_end_ms: int
    transition: str = "cut"  # cut | fade | zoom
    speed_factor: float = 1.0
    zoom_factor: float = 1.0


class ShortScenario(BaseModel):
    title: str
    hook_text: str
    hook_type: HookType
    rewritten_script: str
    voice_over_text: str
    subtitle_plan: list[SubtitleCue] = Field(default_factory=list)
    editing_plan: list[EditingCut] = Field(default_factory=list)
    cta: str
    estimated_duration_sec: float
    virality_score: float
    source_moment: ViralMoment

---
name: pipeline
description: >
  Master plan executor for YouTube Shorts AI pipeline. Guides implementation of each pipeline
  stage in correct order with correct architecture. Use when user says "implement pipeline",
  "build next stage", "what's next", "next step", "/pipeline", or asks which service to build next.
---

# YouTube Shorts Pipeline — Implementation Skill

When invoked, assess current project state, then guide or execute the next stage.

## Stage Order

```
Stage 0: Scaffold     — project structure, Docker, Poetry, DB migrations, Celery
Stage 1: Ingestion    — VideoIngestionService (yt-dlp + ffmpeg)
Stage 2: Transcription — TranscriptionService (faster-whisper, word timestamps)
Stage 3: AI Analysis  — ViralMomentDetector (Claude API, virality scoring)
Stage 4: Scenarios    — ShortsScenariosGenerator (hooks, scripts, editing plans)
Stage 5: Voice        — VoiceOverService (ElevenLabs → OpenAI TTS → Edge TTS)
Stage 6: Subtitles    — SubtitleEngine (karaoke ASS, word highlight)
Stage 7: Rendering    — VideoRenderingPipeline (ffmpeg 9:16, face crop, zoom, burn subs)
Stage 8: API          — FastAPI endpoints, Celery task wiring, job status polling
Stage 9: Tests        — Integration tests per service, end-to-end pipeline test
```

## Per-Stage Rules

**Always:**
- Typed (strict mypy), async-first, Pydantic v2 models
- Structured logging via structlog
- Retries with exponential backoff on all external calls (tenacity)
- Dependency injection — no module-level singletons

**LLM calls (stages 3, 4):**
- Use `claude-sonnet-4-6` default, `claude-opus-4-7` for deep analysis
- Enable prompt caching on all system prompts
- Return Pydantic v2 models — never raw strings
- Log token usage per call

**External services:**
- yt-dlp: async subprocess, timeout 300s, retry 3x
- ffmpeg: subprocess + asyncio, never block event loop
- faster-whisper: run in thread pool (CPU-bound)
- ElevenLabs/TTS: httpx async client, fallback chain on 4xx/5xx

## Architecture Template per Service

```python
# app/services/<name>.py
class <Name>Service:
    def __init__(self, config: <Name>Config, logger: BoundLogger): ...
    async def process(self, input: InputModel) -> OutputModel: ...
```

All services wired via DI container in `app/core/container.py`.

## When User Asks "What's Next"

1. `ls app/` to check which directories exist
2. Check which services have implementation (not just `__init__.py`)
3. Report current stage + next stage
4. Offer to implement next stage

## Short Formula (enforce in stages 3–7)

Every generated Short must have:
- Hook in ≤2 seconds (shock / secret / mistake / revelation pattern)
- Jump cuts, pattern interrupt every 2–4 sec
- Word-highlight dynamic captions (ASS format, TikTok style)
- AI voice commentary (energetic, contextual)
- Transformed narrative — not a clip dump

## Data Models (core)

```python
class ViralMoment(BaseModel):
    start_ms: int
    end_ms: int
    transcript: str
    virality_score: float  # 0.0–1.0
    hook_type: Literal["shock", "secret", "mistake", "revelation", "insight", "conflict"]
    emotion_intensity: float

class ShortScenario(BaseModel):
    title: str
    hook_text: str
    rewritten_script: str
    subtitle_plan: list[SubtitleCue]
    editing_plan: list[EditingCut]
    voice_over_text: str
    cta: str
    estimated_duration_sec: float

class PipelineJob(BaseModel):
    job_id: UUID
    status: Literal["pending", "running", "done", "failed"]
    input_url: str | None
    input_file: str | None
    shorts: list[ShortResult]
    created_at: datetime
    updated_at: datetime
```

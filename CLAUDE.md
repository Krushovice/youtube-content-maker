# YouTube Shorts AI Content Pipeline — CLAUDE.md

## Project Goal

Production-ready system: long YouTube video → multiple viral YouTube Shorts.
Not a reupload tool — transformed content with new narrative, AI commentary, captions, voice-over.

## Tech Stack

- **Python 3.13+**, Poetry
- **FastAPI** + Pydantic v2 (API layer)
- **SQLAlchemy 2** + PostgreSQL (persistence)
- **Redis** + Celery (task queue)
- **Docker** (all services)
- **yt-dlp** + **ffmpeg** (video I/O, rendering)
- **faster-whisper** (transcription, word-level timestamps)
- **Claude API** (viral moment detection, script rewriting, scenario generation)
- **ElevenLabs / OpenAI TTS / Edge TTS** (voice-over, fallback chain)

## Architecture Principles

- Clean architecture: domain → application → infrastructure
- Async-first (asyncio throughout)
- Dependency injection (no global state)
- No god files, no spaghetti
- Typed code (strict mypy)
- Structured logging (structlog)
- Retries + idempotency on all external calls
- ffmpeg-first rendering (moviepy only when unavoidable)

## Project Structure

```
app/
  api/            # FastAPI routers, request/response schemas
  services/       # Business logic (orchestration)
  pipelines/      # Pipeline definitions (DAGs of steps)
  ai/             # LLM calls: viral detection, script rewriting, scenario gen
  rendering/      # ffmpeg wrappers, subtitle burn-in, zoom, crop
  transcription/  # faster-whisper integration, word timestamps
  shorts/         # Short model, scenario, CTA generation
  hooks/          # Hook writing, virality scoring
  storage/        # S3/local file abstraction
  workers/        # Celery tasks
  core/           # Config, logging, DB, DI container
tests/
docker/
```

## Pipeline Flow

```
Input (URL | mp4)
  → VideoIngestionService       [yt-dlp / file copy]
  → TranscriptionService        [faster-whisper, word timestamps]
  → ViralMomentDetector         [LLM: score emotion, conflict, surprise]
  → ShortsScenariosGenerator    [LLM: hook, script, subtitle plan, editing plan]
  → VoiceOverService            [ElevenLabs → OpenAI TTS → Edge TTS]
  → SubtitleEngine              [karaoke / word-highlight ASS/SRT]
  → VideoRenderingPipeline      [ffmpeg: 9:16 crop, face track, zoom, burn subs]
  → StorageService              [save manifest + files]
```

## Short Requirements (every Short must have)

1. **Hook** in first 1–2 seconds (pattern: shock / secret / mistake / revelation)
2. **Fast pacing**: jump cuts, pattern interrupts every 2–4 sec, no dead air
3. **Dynamic captions**: word highlighting, TikTok/Reels style, large font
4. **AI voice commentary**: energetic, contextual, retention-boosting
5. **Transformed narrative**: not a clip dump — new structure, new angle

## LLM Usage

- All AI calls via Anthropic SDK with **prompt caching**
- Model: `claude-sonnet-4-6` default, `claude-opus-4-7` for complex analysis
- Structured outputs via Pydantic v2 models
- Every LLM call: retry with exponential backoff, structured error logging

## Code Rules

- No comments explaining WHAT — only WHY when non-obvious
- No backwards-compat shims — change the code
- No error handling for impossible scenarios
- Validate only at boundaries (API input, external service responses)
- Tests: integration tests hit real services (no DB mocks)

## Environment Variables

```
DATABASE_URL=postgresql+asyncpg://...
REDIS_URL=redis://...
ANTHROPIC_API_KEY=...
ELEVENLABS_API_KEY=...
OPENAI_API_KEY=...
STORAGE_PATH=/data/output
```

## Commands

```bash
poetry install
docker-compose up -d          # postgres, redis
poetry run alembic upgrade head
poetry run uvicorn app.main:app --reload
poetry run celery -A app.workers worker -l info
poetry run pytest tests/
```

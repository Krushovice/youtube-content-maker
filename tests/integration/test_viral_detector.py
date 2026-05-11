"""
Tests for ViralMomentDetector.
Mocks Anthropic API — no real API key needed.
"""
import json
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.ai.viral_detector import (
    ViralMomentDetector,
    _chunk_transcript,
    _deduplicate,
    _format_transcript,
    _parse_moments,
)
from app.core.config import get_settings
from app.services.models import Transcript, TranscriptSegment, TranscriptWord, ViralMoment


# --- Fixtures ---

def _make_segment(id_: int, start: float, end: float, text: str) -> TranscriptSegment:
    words = [
        TranscriptWord(word=w, start=start + i * 0.3, end=start + i * 0.3 + 0.25, probability=0.95)
        for i, w in enumerate(text.split())
    ]
    return TranscriptSegment(id=id_, start=start, end=end, text=text, words=words)


def _make_transcript(segments: list[TranscriptSegment]) -> Transcript:
    duration = segments[-1].end if segments else 0
    return Transcript(
        language="en",
        duration_sec=duration,
        segments=segments,
        word_count=sum(len(s.words) for s in segments),
    )


SAMPLE_SEGMENTS = [
    _make_segment(0, 0.0, 15.0, "Welcome to this podcast today we have a very special guest"),
    _make_segment(1, 15.0, 40.0, "I lost everything overnight my company went from ten million to zero"),
    _make_segment(2, 40.0, 65.0, "Nobody told me this secret about fundraising that every founder needs to know"),
    _make_segment(3, 65.0, 90.0, "The biggest mistake I made was trusting my co-founder with the cap table"),
    _make_segment(4, 90.0, 120.0, "This one decision made me rethink everything about how startups work"),
]

SAMPLE_TRANSCRIPT = _make_transcript(SAMPLE_SEGMENTS)

MOCK_CLAUDE_RESPONSE = json.dumps({
    "viral_moments": [
        {
            "start_ms": 15000,
            "end_ms": 45000,
            "hook_type": "shock",
            "virality_score": 0.92,
            "emotion_intensity": 0.95,
            "hook_strength": 0.90,
            "replay_probability": 0.85,
            "reasoning": "Dramatic financial collapse story creates immediate emotional hook.",
            "transcript_excerpt": "I lost everything overnight my company went from ten million to zero",
        },
        {
            "start_ms": 40000,
            "end_ms": 70000,
            "hook_type": "secret",
            "virality_score": 0.78,
            "emotion_intensity": 0.70,
            "hook_strength": 0.82,
            "replay_probability": 0.75,
            "reasoning": "Secret knowledge framing triggers strong curiosity gap.",
            "transcript_excerpt": "Nobody told me this secret about fundraising",
        },
        {
            "start_ms": 65000,
            "end_ms": 95000,
            "hook_type": "mistake",
            "virality_score": 0.71,
            "emotion_intensity": 0.75,
            "hook_strength": 0.68,
            "replay_probability": 0.70,
            "reasoning": "Trust betrayal story with concrete financial consequence.",
            "transcript_excerpt": "The biggest mistake I made was trusting my co-founder",
        },
    ]
})


def _mock_anthropic_response(text: str) -> MagicMock:
    content_block = MagicMock()
    content_block.text = text
    usage = MagicMock()
    usage.input_tokens = 500
    usage.output_tokens = 300
    usage.cache_read_input_tokens = 0
    usage.cache_creation_input_tokens = 0
    response = MagicMock()
    response.content = [content_block]
    response.usage = usage
    return response


@pytest.fixture
def settings():
    s = get_settings()
    s.anthropic_api_key = "sk-ant-test-key"
    s.anthropic_model_default = "claude-sonnet-4-6"
    s.virality_score_threshold = 0.6
    s.max_shorts_per_video = 10
    return s


@pytest.fixture
def detector(settings):
    return ViralMomentDetector(settings)


# --- Unit tests for helpers ---

def test_format_transcript():
    text = _format_transcript(SAMPLE_TRANSCRIPT)
    assert "[0ms–15000ms]" in text
    assert "Welcome to this podcast" in text
    assert "[15000ms–40000ms]" in text


def test_chunk_transcript_small():
    text = "line1\nline2\nline3"
    chunks = _chunk_transcript(text, max_chars=10000)
    assert len(chunks) == 1
    assert chunks[0] == text


def test_chunk_transcript_large():
    # Short lines (realistic transcript segments)
    lines = [f"[{i*5000}ms–{(i+1)*5000}ms] This is segment number {i} with some spoken words." for i in range(200)]
    text = "\n".join(lines)
    chunks = _chunk_transcript(text, max_chars=2000)
    assert len(chunks) > 1
    # No chunk should be more than ~3x max_chars (10 overlap lines × avg line length)
    for chunk in chunks:
        assert len(chunk) < 6000


def test_parse_moments_valid():
    moments = _parse_moments(MOCK_CLAUDE_RESPONSE)
    assert len(moments) == 3
    assert moments[0].start_ms == 15000
    assert moments[0].hook_type == "shock"
    assert moments[0].virality_score == pytest.approx(0.92)


def test_parse_moments_markdown_fence():
    wrapped = f"```json\n{MOCK_CLAUDE_RESPONSE}\n```"
    moments = _parse_moments(wrapped)
    assert len(moments) == 3


def test_parse_moments_invalid_json():
    moments = _parse_moments("not json at all")
    assert moments == []


def test_parse_moments_missing_fields():
    bad = json.dumps({"viral_moments": [{"start_ms": 1000}]})
    moments = _parse_moments(bad)
    assert moments == []  # missing end_ms → skipped


def test_deduplicate_no_overlap():
    m1 = ViralMoment(start_ms=0, end_ms=30000, transcript="a", virality_score=0.9,
                     hook_type="shock", emotion_intensity=0.8, hook_strength=0.8, replay_probability=0.8)
    m2 = ViralMoment(start_ms=35000, end_ms=65000, transcript="b", virality_score=0.7,
                     hook_type="secret", emotion_intensity=0.6, hook_strength=0.7, replay_probability=0.6)
    result = _deduplicate([m1, m2])
    assert len(result) == 2


def test_deduplicate_heavy_overlap():
    m1 = ViralMoment(start_ms=0, end_ms=30000, transcript="a", virality_score=0.9,
                     hook_type="shock", emotion_intensity=0.8, hook_strength=0.8, replay_probability=0.8)
    m2 = ViralMoment(start_ms=5000, end_ms=28000, transcript="b", virality_score=0.7,
                     hook_type="shock", emotion_intensity=0.7, hook_strength=0.7, replay_probability=0.7)
    result = _deduplicate([m1, m2])
    assert len(result) == 1
    assert result[0].virality_score == pytest.approx(0.9)  # kept higher score


# --- Integration tests with mocked API ---

@pytest.mark.asyncio
async def test_detect_returns_moments(detector):
    mock_response = _mock_anthropic_response(MOCK_CLAUDE_RESPONSE)
    with patch("app.ai.viral_detector.get_client") as mock_get_client:
        mock_client = AsyncMock()
        mock_client.messages.create = AsyncMock(return_value=mock_response)
        mock_get_client.return_value = mock_client

        moments = await detector.detect(SAMPLE_TRANSCRIPT, video_title="Startup Failure Story")

    assert len(moments) == 3
    assert all(isinstance(m, ViralMoment) for m in moments)
    # Sorted by virality_score descending
    scores = [m.virality_score for m in moments]
    assert scores == sorted(scores, reverse=True)


@pytest.mark.asyncio
async def test_detect_filters_by_threshold(settings, detector):
    settings.virality_score_threshold = 0.80  # only 1 moment passes (0.92)

    mock_response = _mock_anthropic_response(MOCK_CLAUDE_RESPONSE)
    with patch("app.ai.viral_detector.get_client") as mock_get_client:
        mock_client = AsyncMock()
        mock_client.messages.create = AsyncMock(return_value=mock_response)
        mock_get_client.return_value = mock_client

        moments = await detector.detect(SAMPLE_TRANSCRIPT, video_title="Test")

    assert len(moments) == 1
    assert moments[0].virality_score == pytest.approx(0.92)


@pytest.mark.asyncio
async def test_detect_empty_transcript(detector):
    empty = Transcript(language="en", duration_sec=0, segments=[], word_count=0)
    moments = await detector.detect(empty)
    assert moments == []


@pytest.mark.asyncio
async def test_detect_no_moments_response(detector):
    empty_response = _mock_anthropic_response('{"viral_moments": []}')
    with patch("app.ai.viral_detector.get_client") as mock_get_client:
        mock_client = AsyncMock()
        mock_client.messages.create = AsyncMock(return_value=empty_response)
        mock_get_client.return_value = mock_client

        moments = await detector.detect(SAMPLE_TRANSCRIPT)

    assert moments == []


@pytest.mark.asyncio
async def test_detect_prompt_caching_used(detector):
    """Verify prompt caching params are sent in API call."""
    mock_response = _mock_anthropic_response(MOCK_CLAUDE_RESPONSE)
    with patch("app.ai.viral_detector.get_client") as mock_get_client:
        mock_client = AsyncMock()
        mock_client.messages.create = AsyncMock(return_value=mock_response)
        mock_get_client.return_value = mock_client

        await detector.detect(SAMPLE_TRANSCRIPT, video_title="Test")

    call_kwargs = mock_client.messages.create.call_args
    system_blocks = call_kwargs.kwargs.get("system") or call_kwargs.args[0] if call_kwargs.args else []
    system_blocks = call_kwargs.kwargs.get("system", [])

    assert len(system_blocks) == 1
    assert system_blocks[0]["cache_control"] == {"type": "ephemeral"}


@pytest.mark.asyncio
async def test_detect_caps_at_max_shorts(settings, detector):
    settings.max_shorts_per_video = 2
    settings.virality_score_threshold = 0.0  # all pass

    mock_response = _mock_anthropic_response(MOCK_CLAUDE_RESPONSE)
    with patch("app.ai.viral_detector.get_client") as mock_get_client:
        mock_client = AsyncMock()
        mock_client.messages.create = AsyncMock(return_value=mock_response)
        mock_get_client.return_value = mock_client

        moments = await detector.detect(SAMPLE_TRANSCRIPT)

    assert len(moments) <= 2

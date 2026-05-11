"""
Tests for ShortsScenarioGenerator.
Mocks Anthropic API — no real API key needed.
"""
import json
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.ai.scenario_generator import (
    ShortsScenarioGenerator,
    _build_user_message,
    _parse_scenario,
)
from app.core.config import get_settings
from app.services.models import EditingCut, ShortScenario, SubtitleCue, VideoMeta, ViralMoment


# --- Fixtures ---

@pytest.fixture
def settings():
    s = get_settings()
    s.anthropic_api_key = "sk-ant-test-key"
    s.anthropic_model_default = "claude-sonnet-4-6"
    return s


@pytest.fixture
def generator(settings):
    return ShortsScenarioGenerator(settings)


SAMPLE_MOMENT = ViralMoment(
    start_ms=15000,
    end_ms=45000,
    transcript="I lost everything overnight my company went from ten million to zero",
    virality_score=0.92,
    hook_type="shock",
    emotion_intensity=0.95,
    hook_strength=0.90,
    replay_probability=0.85,
    reasoning="Dramatic financial collapse story creates immediate emotional hook.",
)

SAMPLE_META = VideoMeta(
    title="How I Lost $10M in One Night",
    description="",
    channel="Startup Stories",
    duration_sec=3600.0,
    width=1920,
    height=1080,
    fps=30.0,
    file_path="/data/video.mp4",
    file_size_bytes=500_000_000,
)

MOCK_SCENARIO_RESPONSE = json.dumps({
    "title": "Lost $10M overnight",
    "hook_text": "I lost everything in one night.",
    "rewritten_script": "[AI_VO] What would you do if you lost everything overnight?\n[ORIGINAL_AUDIO] I lost everything overnight my company went from ten million to zero\n[AI_VO] That's the reality this founder faced.",
    "voice_over_text": "What would you do if you lost everything overnight? That's the reality this founder faced.",
    "cta": "Follow for more founder stories",
    "estimated_duration_sec": 42.0,
    "subtitle_plan": [
        {"start_ms": 0, "end_ms": 2000, "text": "Lost $10M overnight", "highlight_word": "Lost"},
        {"start_ms": 2000, "end_ms": 5000, "text": "I lost everything in one night.", "highlight_word": "everything"},
    ],
    "editing_plan": [
        {"source_start_ms": 15000, "source_end_ms": 25000, "transition": "cut", "speed_factor": 1.0, "zoom_factor": 1.1},
        {"source_start_ms": 25000, "source_end_ms": 45000, "transition": "cut", "speed_factor": 1.05, "zoom_factor": 1.0},
    ],
})


def _mock_anthropic_response(text: str) -> MagicMock:
    content_block = MagicMock()
    content_block.text = text
    usage = MagicMock()
    usage.input_tokens = 800
    usage.output_tokens = 400
    usage.cache_read_input_tokens = 0
    usage.cache_creation_input_tokens = 0
    response = MagicMock()
    response.content = [content_block]
    response.usage = usage
    return response


# --- Unit tests for helpers ---

def test_build_user_message_contains_fields():
    msg = _build_user_message(SAMPLE_MOMENT, SAMPLE_META)
    assert "How I Lost $10M in One Night" in msg
    assert "Startup Stories" in msg
    assert "15000ms" in msg
    assert "45000ms" in msg
    assert "shock" in msg
    assert "0.92" in msg
    assert "I lost everything overnight" in msg


def test_parse_scenario_valid():
    scenario = _parse_scenario(MOCK_SCENARIO_RESPONSE, SAMPLE_MOMENT)
    assert scenario is not None
    assert scenario.title == "Lost $10M overnight"
    assert scenario.hook_text == "I lost everything in one night."
    assert scenario.hook_type == "shock"
    assert scenario.estimated_duration_sec == pytest.approx(42.0)
    assert scenario.virality_score == pytest.approx(0.92)
    assert scenario.source_moment is SAMPLE_MOMENT


def test_parse_scenario_subtitle_plan():
    scenario = _parse_scenario(MOCK_SCENARIO_RESPONSE, SAMPLE_MOMENT)
    assert scenario is not None
    assert len(scenario.subtitle_plan) == 2
    assert scenario.subtitle_plan[0].start_ms == 0
    assert scenario.subtitle_plan[0].highlight_word == "Lost"


def test_parse_scenario_editing_plan():
    scenario = _parse_scenario(MOCK_SCENARIO_RESPONSE, SAMPLE_MOMENT)
    assert scenario is not None
    assert len(scenario.editing_plan) == 2
    assert scenario.editing_plan[0].source_start_ms == 15000
    assert scenario.editing_plan[0].zoom_factor == pytest.approx(1.1)


def test_parse_scenario_markdown_fence():
    wrapped = f"```json\n{MOCK_SCENARIO_RESPONSE}\n```"
    scenario = _parse_scenario(wrapped, SAMPLE_MOMENT)
    assert scenario is not None
    assert scenario.title == "Lost $10M overnight"


def test_parse_scenario_invalid_json():
    scenario = _parse_scenario("not json at all", SAMPLE_MOMENT)
    assert scenario is None


def test_parse_scenario_missing_required_field():
    bad = json.dumps({"hook_text": "Something"})  # missing title
    scenario = _parse_scenario(bad, SAMPLE_MOMENT)
    assert scenario is None


# --- Integration tests with mocked API ---

@pytest.mark.asyncio
async def test_generate_returns_scenarios(generator):
    mock_response = _mock_anthropic_response(MOCK_SCENARIO_RESPONSE)
    with patch("app.ai.scenario_generator.get_client") as mock_get_client:
        mock_client = AsyncMock()
        mock_client.messages.create = AsyncMock(return_value=mock_response)
        mock_get_client.return_value = mock_client

        scenarios = await generator.generate([SAMPLE_MOMENT], SAMPLE_META)

    assert len(scenarios) == 1
    assert isinstance(scenarios[0], ShortScenario)
    assert scenarios[0].virality_score == pytest.approx(0.92)


@pytest.mark.asyncio
async def test_generate_multiple_moments(generator):
    moment2 = ViralMoment(
        start_ms=40000, end_ms=70000,
        transcript="Nobody told me this secret about fundraising",
        virality_score=0.78, hook_type="secret",
        emotion_intensity=0.70, hook_strength=0.82, replay_probability=0.75,
    )

    mock_response = _mock_anthropic_response(MOCK_SCENARIO_RESPONSE)
    with patch("app.ai.scenario_generator.get_client") as mock_get_client:
        mock_client = AsyncMock()
        mock_client.messages.create = AsyncMock(return_value=mock_response)
        mock_get_client.return_value = mock_client

        scenarios = await generator.generate([SAMPLE_MOMENT, moment2], SAMPLE_META)

    assert len(scenarios) == 2
    # one API call per moment
    assert mock_client.messages.create.call_count == 2


@pytest.mark.asyncio
async def test_generate_empty_moments(generator):
    scenarios = await generator.generate([], SAMPLE_META)
    assert scenarios == []


@pytest.mark.asyncio
async def test_generate_skips_unparseable_response(generator):
    bad_response = _mock_anthropic_response("not valid json")
    with patch("app.ai.scenario_generator.get_client") as mock_get_client:
        mock_client = AsyncMock()
        mock_client.messages.create = AsyncMock(return_value=bad_response)
        mock_get_client.return_value = mock_client

        scenarios = await generator.generate([SAMPLE_MOMENT], SAMPLE_META)

    assert scenarios == []


@pytest.mark.asyncio
async def test_generate_prompt_caching_used(generator):
    """Verify cache_control: ephemeral sent on system prompt."""
    mock_response = _mock_anthropic_response(MOCK_SCENARIO_RESPONSE)
    with patch("app.ai.scenario_generator.get_client") as mock_get_client:
        mock_client = AsyncMock()
        mock_client.messages.create = AsyncMock(return_value=mock_response)
        mock_get_client.return_value = mock_client

        await generator.generate([SAMPLE_MOMENT], SAMPLE_META)

    call_kwargs = mock_client.messages.create.call_args.kwargs
    system_blocks = call_kwargs.get("system", [])
    assert len(system_blocks) == 1
    assert system_blocks[0]["cache_control"] == {"type": "ephemeral"}


@pytest.mark.asyncio
async def test_generate_scenario_has_source_moment(generator):
    mock_response = _mock_anthropic_response(MOCK_SCENARIO_RESPONSE)
    with patch("app.ai.scenario_generator.get_client") as mock_get_client:
        mock_client = AsyncMock()
        mock_client.messages.create = AsyncMock(return_value=mock_response)
        mock_get_client.return_value = mock_client

        scenarios = await generator.generate([SAMPLE_MOMENT], SAMPLE_META)

    assert scenarios[0].source_moment.start_ms == 15000
    assert scenarios[0].source_moment.hook_type == "shock"

"""
Tests for VoiceOverService.
Mocks all external TTS providers — no real API keys needed.
"""
import io
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.core.config import get_settings
from app.voiceover.service import (
    VoiceOverError,
    VoiceOverService,
    _EdgeTTSProvider,
    _ElevenLabsProvider,
    _OpenAIProvider,
)

SAMPLE_TEXT = "What would you do if you lost everything overnight? This founder did."


# --- Fixtures ---

@pytest.fixture
def settings_with_keys():
    s = get_settings()
    s.elevenlabs_api_key = "el-test-key"
    s.elevenlabs_voice_id = "test-voice-id"
    s.openai_api_key = "sk-test-key"
    return s


@pytest.fixture
def settings_no_keys():
    s = get_settings()
    s.elevenlabs_api_key = ""
    s.openai_api_key = ""
    return s


@pytest.fixture
def tmp_output(tmp_path) -> Path:
    return tmp_path / "vo_00.mp3"


FAKE_MP3 = b"ID3\x00" + b"\x00" * 100  # minimal fake mp3 bytes


# --- Provider chain tests ---

def test_chain_with_all_keys(settings_with_keys):
    svc = VoiceOverService(settings_with_keys)
    names = [p.name for p in svc._providers]
    assert names == ["elevenlabs", "openai", "edge-tts"]


def test_chain_no_keys_falls_to_edge_tts(settings_no_keys):
    svc = VoiceOverService(settings_no_keys)
    names = [p.name for p in svc._providers]
    assert names == ["edge-tts"]


def test_chain_only_openai():
    s = get_settings()
    s.elevenlabs_api_key = ""
    s.openai_api_key = "sk-test"
    svc = VoiceOverService(s)
    names = [p.name for p in svc._providers]
    assert names == ["openai", "edge-tts"]


# --- ElevenLabs provider ---

@pytest.mark.asyncio
async def test_elevenlabs_synthesize_success():
    provider = _ElevenLabsProvider(api_key="el-key", voice_id="voice-id")
    mock_response = MagicMock()
    mock_response.content = FAKE_MP3
    mock_response.raise_for_status = MagicMock()

    with patch("app.voiceover.service.httpx.AsyncClient") as mock_client_cls:
        mock_client = AsyncMock()
        mock_client.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client.__aexit__ = AsyncMock(return_value=False)
        mock_client.post = AsyncMock(return_value=mock_response)
        mock_client_cls.return_value = mock_client

        result = await provider.synthesize(SAMPLE_TEXT)

    assert result == FAKE_MP3


@pytest.mark.asyncio
async def test_elevenlabs_synthesize_http_error():
    provider = _ElevenLabsProvider(api_key="el-key", voice_id="voice-id")
    import httpx

    with patch("app.voiceover.service.httpx.AsyncClient") as mock_client_cls:
        mock_client = AsyncMock()
        mock_client.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client.__aexit__ = AsyncMock(return_value=False)
        mock_response = MagicMock()
        mock_response.raise_for_status.side_effect = httpx.HTTPStatusError(
            "401 Unauthorized", request=MagicMock(), response=MagicMock()
        )
        mock_client.post = AsyncMock(return_value=mock_response)
        mock_client_cls.return_value = mock_client

        with pytest.raises(httpx.HTTPStatusError):
            await provider.synthesize(SAMPLE_TEXT)


# --- OpenAI provider ---

@pytest.mark.asyncio
async def test_openai_synthesize_success():
    provider = _OpenAIProvider(api_key="sk-test")

    async def fake_aiter_bytes():
        yield FAKE_MP3[:50]
        yield FAKE_MP3[50:]

    mock_speech = MagicMock()
    mock_speech.aiter_bytes = fake_aiter_bytes

    with patch.object(provider._client.audio.speech, "create", new=AsyncMock(return_value=mock_speech)):
        result = await provider.synthesize(SAMPLE_TEXT)

    assert result == FAKE_MP3


# --- edge-tts provider ---

@pytest.mark.asyncio
async def test_edge_tts_synthesize_success():
    provider = _EdgeTTSProvider()

    async def fake_stream():
        yield {"type": "audio", "data": FAKE_MP3[:50]}
        yield {"type": "WordBoundary", "data": {}}  # non-audio chunk, should be ignored
        yield {"type": "audio", "data": FAKE_MP3[50:]}

    mock_communicate = MagicMock()
    mock_communicate.stream = fake_stream

    with patch("app.voiceover.service.edge_tts.Communicate", return_value=mock_communicate):
        result = await provider.synthesize(SAMPLE_TEXT)

    assert result == FAKE_MP3


# --- VoiceOverService.synthesize integration ---

@pytest.mark.asyncio
async def test_synthesize_uses_first_provider(settings_with_keys, tmp_output):
    svc = VoiceOverService(settings_with_keys)
    svc._providers[0].synthesize = AsyncMock(return_value=FAKE_MP3)

    result = await svc.synthesize(SAMPLE_TEXT, tmp_output)

    assert result == tmp_output
    assert tmp_output.read_bytes() == FAKE_MP3


@pytest.mark.asyncio
async def test_synthesize_falls_back_on_failure(settings_with_keys, tmp_output):
    svc = VoiceOverService(settings_with_keys)
    svc._providers[0].synthesize = AsyncMock(side_effect=Exception("ElevenLabs down"))
    svc._providers[1].synthesize = AsyncMock(side_effect=Exception("OpenAI down"))
    svc._providers[2].synthesize = AsyncMock(return_value=FAKE_MP3)

    result = await svc.synthesize(SAMPLE_TEXT, tmp_output)

    assert result == tmp_output
    assert tmp_output.read_bytes() == FAKE_MP3


@pytest.mark.asyncio
async def test_synthesize_all_fail_raises(settings_with_keys, tmp_output):
    svc = VoiceOverService(settings_with_keys)
    for p in svc._providers:
        p.synthesize = AsyncMock(side_effect=Exception("provider down"))

    with pytest.raises(VoiceOverError, match="All TTS providers failed"):
        await svc.synthesize(SAMPLE_TEXT, tmp_output)


@pytest.mark.asyncio
async def test_synthesize_creates_parent_dirs(settings_no_keys, tmp_path):
    svc = VoiceOverService(settings_no_keys)
    deep_path = tmp_path / "a" / "b" / "c" / "vo.mp3"
    svc._providers[0].synthesize = AsyncMock(return_value=FAKE_MP3)

    await svc.synthesize(SAMPLE_TEXT, deep_path)
    assert deep_path.exists()


@pytest.mark.asyncio
async def test_synthesize_batch_concurrent(settings_no_keys, tmp_path):
    svc = VoiceOverService(settings_no_keys)
    svc._providers[0].synthesize = AsyncMock(return_value=FAKE_MP3)

    texts = [
        (f"Text number {i}", tmp_path / f"vo_{i:02d}.mp3")
        for i in range(3)
    ]
    results = await svc.synthesize_batch(texts)

    assert len(results) == 3
    assert all(p.exists() for p in results)
    assert svc._providers[0].synthesize.call_count == 3

"""
VoiceOverService: ElevenLabs → OpenAI TTS → edge-tts fallback chain.
Each provider tried in order; first success wins.
"""
import asyncio
import io
from pathlib import Path
from typing import Protocol

import aiofiles
import edge_tts
import httpx
from openai import AsyncOpenAI
from structlog.stdlib import BoundLogger

from app.core.config import Settings
from app.core.exceptions import AppError
from app.core.logging import get_logger


class VoiceOverError(AppError):
    """All TTS providers failed."""


class _TTSProvider(Protocol):
    async def synthesize(self, text: str) -> bytes: ...

    @property
    def name(self) -> str: ...


class _ElevenLabsProvider:
    name = "elevenlabs"

    def __init__(self, api_key: str, voice_id: str) -> None:
        self._api_key = api_key
        self._voice_id = voice_id

    async def synthesize(self, text: str) -> bytes:
        url = f"https://api.elevenlabs.io/v1/text-to-speech/{self._voice_id}"
        headers = {
            "xi-api-key": self._api_key,
            "Content-Type": "application/json",
        }
        payload = {
            "text": text,
            "model_id": "eleven_turbo_v2",
            "voice_settings": {"stability": 0.5, "similarity_boost": 0.75},
        }
        async with httpx.AsyncClient(timeout=60) as client:
            response = await client.post(url, headers=headers, json=payload)
            response.raise_for_status()
            return response.content


class _OpenAIProvider:
    name = "openai"

    def __init__(self, api_key: str) -> None:
        self._client = AsyncOpenAI(api_key=api_key)

    async def synthesize(self, text: str) -> bytes:
        response = await self._client.audio.speech.create(
            model="tts-1",
            voice="onyx",
            input=text,
            response_format="mp3",
        )
        buf = io.BytesIO()
        async for chunk in response.aiter_bytes():
            buf.write(chunk)
        return buf.getvalue()


class _EdgeTTSProvider:
    name = "edge-tts"
    _VOICE = "en-US-GuyNeural"

    async def synthesize(self, text: str) -> bytes:
        communicate = edge_tts.Communicate(text, self._VOICE)
        buf = io.BytesIO()
        async for chunk in communicate.stream():
            if chunk["type"] == "audio":
                buf.write(chunk["data"])
        return buf.getvalue()


class VoiceOverService:
    def __init__(self, settings: Settings, logger: BoundLogger | None = None) -> None:
        self._settings = settings
        self._log = logger or get_logger(__name__)
        self._providers = self._build_chain(settings)

    def _build_chain(self, settings: Settings) -> list[_TTSProvider]:
        providers: list[_TTSProvider] = []
        if settings.elevenlabs_api_key:
            providers.append(_ElevenLabsProvider(settings.elevenlabs_api_key, settings.elevenlabs_voice_id))
        if settings.openai_api_key:
            providers.append(_OpenAIProvider(settings.openai_api_key))
        # edge-tts always available — free, no API key
        providers.append(_EdgeTTSProvider())
        return providers

    async def synthesize(self, text: str, output_path: Path) -> Path:
        """Synthesize text to mp3 file. Returns output_path on success."""
        log = self._log.bind(output=str(output_path), chars=len(text))
        log.info("voiceover.start")

        last_error: Exception | None = None
        for provider in self._providers:
            try:
                log.info("voiceover.try_provider", provider=provider.name)
                audio_bytes = await provider.synthesize(text)
                output_path.parent.mkdir(parents=True, exist_ok=True)
                async with aiofiles.open(output_path, "wb") as f:
                    await f.write(audio_bytes)
                log.info("voiceover.done", provider=provider.name, bytes=len(audio_bytes))
                return output_path
            except Exception as exc:
                log.warning("voiceover.provider_failed", provider=provider.name, error=str(exc))
                last_error = exc
                continue

        raise VoiceOverError(f"All TTS providers failed. Last error: {last_error}") from last_error

    async def synthesize_batch(
        self,
        texts: list[tuple[str, Path]],
    ) -> list[Path]:
        """Synthesize multiple texts concurrently. Returns list of output paths."""
        tasks = [self.synthesize(text, path) for text, path in texts]
        return list(await asyncio.gather(*tasks))

import json
import re
from typing import Any

import anthropic
from structlog.stdlib import BoundLogger
from tenacity import retry, stop_after_attempt, wait_exponential

from app.ai.client import get_client
from app.ai.prompts import VIRAL_DETECTOR_SYSTEM
from app.core.config import Settings
from app.core.exceptions import AIError
from app.core.logging import get_logger
from app.services.models import Transcript, ViralMoment

# Approximate token budget per chunk (system prompt ~800 tokens, leave room for response)
_CHUNK_CHARS = 12_000


class ViralMomentDetector:
    def __init__(self, settings: Settings, logger: BoundLogger | None = None) -> None:
        self._settings = settings
        self._log = logger or get_logger(__name__)

    async def detect(self, transcript: Transcript, video_title: str = "") -> list[ViralMoment]:
        log = self._log.bind(language=transcript.language, segments=len(transcript.segments))
        log.info("viral_detector.start")

        if not transcript.segments:
            log.warning("viral_detector.no_segments")
            return []

        transcript_text = _format_transcript(transcript)
        chunks = _chunk_transcript(transcript_text, _CHUNK_CHARS)
        log.info("viral_detector.chunks", count=len(chunks))

        all_moments: list[ViralMoment] = []
        for i, chunk in enumerate(chunks):
            log.info("viral_detector.chunk", index=i, chars=len(chunk))
            moments = await self._analyze_chunk(chunk, video_title)
            all_moments.extend(moments)

        # Deduplicate overlapping moments — keep highest-scoring per region
        all_moments = _deduplicate(all_moments)

        # Filter by threshold
        threshold = self._settings.virality_score_threshold
        filtered = [m for m in all_moments if m.virality_score >= threshold]
        filtered.sort(key=lambda m: m.virality_score, reverse=True)

        # Cap at max_shorts_per_video
        cap = self._settings.max_shorts_per_video
        result = filtered[:cap]

        log.info(
            "viral_detector.done",
            total_found=len(all_moments),
            after_filter=len(filtered),
            returned=len(result),
        )
        return result

    @retry(
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=2, min=4, max=30),
        reraise=True,
    )
    async def _analyze_chunk(self, transcript_chunk: str, video_title: str) -> list[ViralMoment]:
        client = get_client()
        model = self._settings.anthropic_model_default

        user_content = f"Video title: {video_title}\n\n---\n\n{transcript_chunk}"

        try:
            response = await client.messages.create(
                model=model,
                max_tokens=4096,
                system=[
                    {
                        "type": "text",
                        "text": VIRAL_DETECTOR_SYSTEM,
                        "cache_control": {"type": "ephemeral"},
                    }
                ],
                messages=[{"role": "user", "content": user_content}],
            )
        except anthropic.APIError as e:
            raise AIError(f"Claude API error: {e}") from e

        self._log.info(
            "viral_detector.tokens",
            input=response.usage.input_tokens,
            output=response.usage.output_tokens,
            cache_read=getattr(response.usage, "cache_read_input_tokens", 0),
            cache_created=getattr(response.usage, "cache_creation_input_tokens", 0),
        )

        raw = response.content[0].text if response.content else ""
        return _parse_moments(raw)


def _format_transcript(transcript: Transcript) -> str:
    lines: list[str] = []
    for seg in transcript.segments:
        start_ms = int(seg.start * 1000)
        end_ms = int(seg.end * 1000)
        lines.append(f"[{start_ms}ms–{end_ms}ms] {seg.text}")
    return "\n".join(lines)


def _chunk_transcript(text: str, max_chars: int) -> list[str]:
    if len(text) <= max_chars:
        return [text]

    lines = text.splitlines()
    chunks: list[str] = []
    current: list[str] = []
    current_len = 0

    for line in lines:
        if current_len + len(line) > max_chars and current:
            chunks.append("\n".join(current))
            # Overlap: keep last 10 lines for context continuity
            current = current[-10:]
            current_len = sum(len(l) for l in current)
        current.append(line)
        current_len += len(line)

    if current:
        chunks.append("\n".join(current))

    return chunks


def _parse_moments(raw: str) -> list[ViralMoment]:
    # Extract JSON from response (handle markdown code fences)
    json_match = re.search(r"\{.*\}", raw, re.DOTALL)
    if not json_match:
        return []

    try:
        data = json.loads(json_match.group())
    except json.JSONDecodeError:
        return []

    moments: list[ViralMoment] = []
    for item in data.get("viral_moments", []):
        try:
            # Map LLM response fields → ViralMoment
            moment = ViralMoment(
                start_ms=int(item["start_ms"]),
                end_ms=int(item["end_ms"]),
                transcript=item.get("transcript_excerpt", ""),
                virality_score=float(item.get("virality_score", 0.0)),
                hook_type=item.get("hook_type", "insight"),
                emotion_intensity=float(item.get("emotion_intensity", 0.5)),
                hook_strength=float(item.get("hook_strength", 0.5)),
                replay_probability=float(item.get("replay_probability", 0.5)),
                reasoning=item.get("reasoning", ""),
            )
            moments.append(moment)
        except (KeyError, ValueError):
            continue

    return moments


def _deduplicate(moments: list[ViralMoment]) -> list[ViralMoment]:
    """Remove overlapping moments, keeping highest virality_score."""
    if not moments:
        return []
    moments = sorted(moments, key=lambda m: m.virality_score, reverse=True)
    kept: list[ViralMoment] = []
    for candidate in moments:
        overlap = any(
            _overlap_ratio(candidate, existing) > 0.5 for existing in kept
        )
        if not overlap:
            kept.append(candidate)
    return kept


def _overlap_ratio(a: ViralMoment, b: ViralMoment) -> float:
    overlap = max(0, min(a.end_ms, b.end_ms) - max(a.start_ms, b.start_ms))
    shorter = min(a.end_ms - a.start_ms, b.end_ms - b.start_ms)
    return overlap / shorter if shorter > 0 else 0.0

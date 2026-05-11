import json
import re

import anthropic
from structlog.stdlib import BoundLogger
from tenacity import retry, stop_after_attempt, wait_exponential

from app.ai.client import get_client
from app.ai.prompts import SCENARIO_GENERATOR_SYSTEM
from app.core.config import Settings
from app.core.exceptions import AIError
from app.core.logging import get_logger
from app.services.models import EditingCut, ShortScenario, SubtitleCue, VideoMeta, ViralMoment


class ShortsScenarioGenerator:
    def __init__(self, settings: Settings, logger: BoundLogger | None = None) -> None:
        self._settings = settings
        self._log = logger or get_logger(__name__)

    async def generate(
        self,
        moments: list[ViralMoment],
        meta: VideoMeta,
    ) -> list[ShortScenario]:
        log = self._log.bind(moments=len(moments), title=meta.title)
        log.info("scenario_generator.start")

        if not moments:
            return []

        scenarios: list[ShortScenario] = []
        for i, moment in enumerate(moments):
            log.info("scenario_generator.moment", index=i, start_ms=moment.start_ms, end_ms=moment.end_ms)
            scenario = await self._generate_scenario(moment, meta)
            if scenario is not None:
                scenarios.append(scenario)

        log.info("scenario_generator.done", generated=len(scenarios))
        return scenarios

    @retry(
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=2, min=4, max=30),
        reraise=True,
    )
    async def _generate_scenario(self, moment: ViralMoment, meta: VideoMeta) -> ShortScenario | None:
        client = get_client()
        model = self._settings.anthropic_model_default

        user_content = _build_user_message(moment, meta)

        try:
            response = await client.messages.create(
                model=model,
                max_tokens=4096,
                system=[
                    {
                        "type": "text",
                        "text": SCENARIO_GENERATOR_SYSTEM,
                        "cache_control": {"type": "ephemeral"},
                    }
                ],
                messages=[{"role": "user", "content": user_content}],
            )
        except anthropic.APIError as e:
            raise AIError(f"Claude API error: {e}") from e

        self._log.info(
            "scenario_generator.tokens",
            input=response.usage.input_tokens,
            output=response.usage.output_tokens,
            cache_read=getattr(response.usage, "cache_read_input_tokens", 0),
            cache_created=getattr(response.usage, "cache_creation_input_tokens", 0),
        )

        raw = response.content[0].text if response.content else ""
        return _parse_scenario(raw, moment)


def _build_user_message(moment: ViralMoment, meta: VideoMeta) -> str:
    duration_sec = (moment.end_ms - moment.start_ms) / 1000
    return (
        f"Video title: {meta.title}\n"
        f"Channel: {meta.channel}\n"
        f"Video duration: {meta.duration_sec:.0f}s\n\n"
        f"---\n\n"
        f"## Viral Moment\n"
        f"Timestamp: {moment.start_ms}ms – {moment.end_ms}ms ({duration_sec:.1f}s)\n"
        f"Hook type: {moment.hook_type}\n"
        f"Virality score: {moment.virality_score:.2f}\n"
        f"Emotion intensity: {moment.emotion_intensity:.2f}\n"
        f"Hook strength: {moment.hook_strength:.2f}\n"
        f"Replay probability: {moment.replay_probability:.2f}\n"
        f"Analysis: {moment.reasoning}\n\n"
        f"## Transcript Excerpt\n"
        f"{moment.transcript}"
    )


def _parse_scenario(raw: str, moment: ViralMoment) -> ShortScenario | None:
    json_match = re.search(r"\{.*\}", raw, re.DOTALL)
    if not json_match:
        return None

    try:
        data = json.loads(json_match.group())
    except json.JSONDecodeError:
        return None

    try:
        subtitle_plan = [
            SubtitleCue(
                start_ms=int(c["start_ms"]),
                end_ms=int(c["end_ms"]),
                text=c["text"],
                highlight_word=c.get("highlight_word"),
            )
            for c in data.get("subtitle_plan", [])
        ]
        editing_plan = [
            EditingCut(
                source_start_ms=int(c["source_start_ms"]),
                source_end_ms=int(c["source_end_ms"]),
                transition=c.get("transition", "cut"),
                speed_factor=float(c.get("speed_factor", 1.0)),
                zoom_factor=float(c.get("zoom_factor", 1.0)),
            )
            for c in data.get("editing_plan", [])
        ]
        return ShortScenario(
            title=data["title"],
            hook_text=data["hook_text"],
            hook_type=moment.hook_type,
            rewritten_script=data["rewritten_script"],
            voice_over_text=data["voice_over_text"],
            subtitle_plan=subtitle_plan,
            editing_plan=editing_plan,
            cta=data["cta"],
            estimated_duration_sec=float(data.get("estimated_duration_sec", 30.0)),
            virality_score=moment.virality_score,
            source_moment=moment,
        )
    except (KeyError, ValueError):
        return None

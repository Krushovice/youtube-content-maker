"""
SubtitleEngine: generates ASS (Advanced SubStation Alpha) and SRT subtitle files.

ASS output uses TikTok-style formatting:
  - Large bold white text with thick black outline
  - Word-level highlight via inline colour tags
  - Centred bottom placement, 9:16 canvas (1080x1920)
"""
from __future__ import annotations

from pathlib import Path

import aiofiles

from app.core.logging import get_logger
from app.services.models import SubtitleCue

logger = get_logger(__name__)

# ASS colour format is &HAABBGGRR (alpha=00 = fully opaque)
_WHITE = "&H00FFFFFF"
_BLACK = "&H00000000"
_YELLOW = "&H0000FFFF"   # highlight colour
_TRANSPARENT = "&H00000000"


def _ms_to_ass(ms: int) -> str:
    """Convert milliseconds to ASS timestamp H:MM:SS.cs."""
    cs = ms // 10
    s, cs = divmod(cs, 100)
    m, s = divmod(s, 60)
    h, m = divmod(m, 60)
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def _ms_to_srt(ms: int) -> str:
    """Convert milliseconds to SRT timestamp HH:MM:SS,mmm."""
    h = ms // 3_600_000
    ms %= 3_600_000
    m = ms // 60_000
    ms %= 60_000
    s = ms // 1000
    ms %= 1000
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def _tiktok_style(
    name: str = "Default",
    font: str = "Arial",
    font_size: int = 90,
    primary: str = _WHITE,
    outline_colour: str = _BLACK,
    outline: float = 6,
    res_x: int = 1080,
    res_y: int = 1920,
) -> str:
    # Alignment 2 = centred bottom
    return (
        f"Style: {name},{font},{font_size},"
        f"{primary},{_TRANSPARENT},{outline_colour},{_BLACK},"
        f"-1,0,0,0,100,100,0,0,1,{outline},0,2,50,50,80,1"
    )


def _ass_text(text: str, highlight_word: str | None) -> str:
    """Wrap highlight_word in colour tags; leave rest plain."""
    if not highlight_word:
        return text
    idx = text.lower().find(highlight_word.lower())
    if idx == -1:
        return text
    before = text[:idx]
    word = text[idx: idx + len(highlight_word)]
    after = text[idx + len(highlight_word):]
    return f"{before}{{\\c{_YELLOW}&}}{word}{{\\r}}{after}"


def _build_ass(
    cues: list[SubtitleCue],
    res_x: int = 1080,
    res_y: int = 1920,
) -> str:
    lines: list[str] = []

    lines += [
        "[Script Info]",
        "ScriptType: v4.00+",
        f"PlayResX: {res_x}",
        f"PlayResY: {res_y}",
        "WrapStyle: 1",
        "ScaledBorderAndShadow: yes",
        "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, "
        "OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, "
        "ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
        "Alignment, MarginL, MarginR, MarginV, Encoding",
        _tiktok_style(res_x=res_x, res_y=res_y),
        "",
        "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]

    for cue in cues:
        start = _ms_to_ass(cue.start_ms)
        end = _ms_to_ass(cue.end_ms)
        text = _ass_text(cue.text, cue.highlight_word)
        # Escape literal newlines → \N in ASS
        text = text.replace("\n", "\\N")
        lines.append(f"Dialogue: 0,{start},{end},Default,,0,0,0,,{text}")

    return "\n".join(lines) + "\n"


def _build_srt(cues: list[SubtitleCue]) -> str:
    blocks: list[str] = []
    for i, cue in enumerate(cues, start=1):
        start = _ms_to_srt(cue.start_ms)
        end = _ms_to_srt(cue.end_ms)
        blocks.append(f"{i}\n{start} --> {end}\n{cue.text}\n")
    return "\n".join(blocks)


class SubtitleEngine:
    def __init__(self) -> None:
        self._log = logger

    async def generate_ass(
        self,
        cues: list[SubtitleCue],
        output_path: Path,
        res_x: int = 1080,
        res_y: int = 1920,
    ) -> Path:
        log = self._log.bind(output=str(output_path), cues=len(cues))
        log.info("subtitle_engine.ass.start")

        content = _build_ass(cues, res_x=res_x, res_y=res_y)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        async with aiofiles.open(output_path, "w", encoding="utf-8") as f:
            await f.write(content)

        log.info("subtitle_engine.ass.done", bytes=len(content))
        return output_path

    async def generate_srt(
        self,
        cues: list[SubtitleCue],
        output_path: Path,
    ) -> Path:
        log = self._log.bind(output=str(output_path), cues=len(cues))
        log.info("subtitle_engine.srt.start")

        content = _build_srt(cues)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        async with aiofiles.open(output_path, "w", encoding="utf-8") as f:
            await f.write(content)

        log.info("subtitle_engine.srt.done", bytes=len(content))
        return output_path

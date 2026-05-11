"""
Tests for SubtitleEngine — ASS and SRT generation.
Pure Python, no external services.
"""
import re
from pathlib import Path

import pytest

from app.services.models import SubtitleCue
from app.subtitles.engine import (
    SubtitleEngine,
    _ass_text,
    _build_ass,
    _build_srt,
    _ms_to_ass,
    _ms_to_srt,
)


# --- Timestamp conversion ---

def test_ms_to_ass_zero():
    assert _ms_to_ass(0) == "0:00:00.00"


def test_ms_to_ass_one_second():
    assert _ms_to_ass(1000) == "0:00:01.00"


def test_ms_to_ass_complex():
    # 1h 2m 3.45s = 3_723_450ms
    assert _ms_to_ass(3_723_450) == "1:02:03.45"


def test_ms_to_srt_zero():
    assert _ms_to_srt(0) == "00:00:00,000"


def test_ms_to_srt_complex():
    assert _ms_to_srt(3_723_456) == "01:02:03,456"


# --- ASS text highlight ---

def test_ass_text_no_highlight():
    result = _ass_text("Hello world", None)
    assert result == "Hello world"


def test_ass_text_with_highlight():
    result = _ass_text("Hello world today", "world")
    assert "{\\c" in result
    assert "world" in result
    assert "{\\r}" in result
    assert "Hello " in result
    assert " today" in result


def test_ass_text_case_insensitive():
    result = _ass_text("Hello WORLD today", "world")
    assert "{\\c" in result
    assert "WORLD" in result


def test_ass_text_word_not_found():
    result = _ass_text("Hello world", "missing")
    assert result == "Hello world"
    assert "{\\c" not in result


# --- ASS structure ---

SAMPLE_CUES = [
    SubtitleCue(start_ms=0, end_ms=2000, text="Lost $10M overnight", highlight_word="Lost"),
    SubtitleCue(start_ms=2000, end_ms=5000, text="I lost everything in one night.", highlight_word="everything"),
    SubtitleCue(start_ms=5000, end_ms=8000, text="Plain text cue", highlight_word=None),
]


def test_build_ass_has_sections():
    content = _build_ass(SAMPLE_CUES)
    assert "[Script Info]" in content
    assert "[V4+ Styles]" in content
    assert "[Events]" in content


def test_build_ass_resolution():
    content = _build_ass(SAMPLE_CUES, res_x=1080, res_y=1920)
    assert "PlayResX: 1080" in content
    assert "PlayResY: 1920" in content


def test_build_ass_dialogue_count():
    content = _build_ass(SAMPLE_CUES)
    dialogue_lines = [l for l in content.splitlines() if l.startswith("Dialogue:")]
    assert len(dialogue_lines) == 3


def test_build_ass_timestamps():
    content = _build_ass(SAMPLE_CUES)
    assert "0:00:00.00" in content
    assert "0:00:02.00" in content
    assert "0:00:05.00" in content


def test_build_ass_highlight_in_dialogue():
    content = _build_ass(SAMPLE_CUES)
    # First cue highlights "Lost"
    first_dialogue = [l for l in content.splitlines() if l.startswith("Dialogue:")][0]
    assert "{\\c" in first_dialogue
    assert "Lost" in first_dialogue


def test_build_ass_no_highlight_plain():
    content = _build_ass(SAMPLE_CUES)
    last_dialogue = [l for l in content.splitlines() if l.startswith("Dialogue:")][2]
    assert "{\\c" not in last_dialogue
    assert "Plain text cue" in last_dialogue


def test_build_ass_style_bold():
    content = _build_ass(SAMPLE_CUES)
    # Bold flag = -1 in style line
    style_line = next(l for l in content.splitlines() if l.startswith("Style:"))
    assert "-1" in style_line  # bold = -1


def test_build_ass_newline_escaped():
    cues = [SubtitleCue(start_ms=0, end_ms=1000, text="line1\nline2")]
    content = _build_ass(cues)
    assert "\\N" in content
    assert "\nline2" not in content


# --- SRT structure ---

def test_build_srt_sequence_numbers():
    content = _build_srt(SAMPLE_CUES)
    # SRT starts with "1\n" (no leading newline before first block)
    assert content.startswith("1\n")
    assert "\n2\n" in content
    assert "\n3\n" in content


def test_build_srt_timestamps():
    content = _build_srt(SAMPLE_CUES)
    assert "00:00:00,000 --> 00:00:02,000" in content
    assert "00:00:02,000 --> 00:00:05,000" in content


def test_build_srt_text():
    content = _build_srt(SAMPLE_CUES)
    assert "Lost $10M overnight" in content
    assert "Plain text cue" in content


def test_build_srt_no_ass_tags():
    content = _build_srt(SAMPLE_CUES)
    assert "{\\c" not in content


# --- Async file I/O ---

@pytest.mark.asyncio
async def test_generate_ass_writes_file(tmp_path):
    engine = SubtitleEngine()
    out = tmp_path / "test.ass"
    result = await engine.generate_ass(SAMPLE_CUES, out)
    assert result == out
    assert out.exists()
    content = out.read_text(encoding="utf-8")
    assert "[Script Info]" in content
    assert "Dialogue:" in content


@pytest.mark.asyncio
async def test_generate_ass_creates_parent_dirs(tmp_path):
    engine = SubtitleEngine()
    deep = tmp_path / "a" / "b" / "c" / "subs.ass"
    await engine.generate_ass(SAMPLE_CUES, deep)
    assert deep.exists()


@pytest.mark.asyncio
async def test_generate_srt_writes_file(tmp_path):
    engine = SubtitleEngine()
    out = tmp_path / "test.srt"
    result = await engine.generate_srt(SAMPLE_CUES, out)
    assert result == out
    assert out.exists()
    content = out.read_text(encoding="utf-8")
    assert "-->" in content


@pytest.mark.asyncio
async def test_generate_ass_empty_cues(tmp_path):
    engine = SubtitleEngine()
    out = tmp_path / "empty.ass"
    await engine.generate_ass([], out)
    assert out.exists()
    content = out.read_text(encoding="utf-8")
    assert "[Events]" in content
    dialogue_lines = [l for l in content.splitlines() if l.startswith("Dialogue:")]
    assert len(dialogue_lines) == 0

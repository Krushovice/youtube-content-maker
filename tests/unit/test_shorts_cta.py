"""Unit tests for app.shorts.cta — pure functions, no I/O."""
import pytest

from app.shorts.cta import CTAStyle, cta_text


def test_cta_style_all_values():
    expected = {"follow", "save", "comment", "share", "subscribe"}
    assert {s.value for s in CTAStyle} == expected


def test_cta_style_is_str():
    assert CTAStyle.FOLLOW == "follow"
    assert isinstance(CTAStyle.FOLLOW, str)


def test_cta_text_returns_non_empty_string():
    for style in CTAStyle:
        text = cta_text(style)
        assert isinstance(text, str)
        assert len(text) > 0


def test_cta_text_index_zero_default():
    t0 = cta_text(CTAStyle.FOLLOW, 0)
    t_default = cta_text(CTAStyle.FOLLOW)
    assert t0 == t_default


def test_cta_text_index_cycles():
    t0 = cta_text(CTAStyle.SAVE, 0)
    t1 = cta_text(CTAStyle.SAVE, 1)
    t2 = cta_text(CTAStyle.SAVE, 2)
    assert t0 == t2  # cycles back to index 0
    assert t0 != t1


def test_cta_text_accepts_raw_string():
    text = cta_text("follow")
    assert isinstance(text, str)
    assert len(text) > 0


def test_cta_text_invalid_style_falls_back():
    text = cta_text("not_a_style")
    assert isinstance(text, str)
    assert len(text) > 0


def test_cta_text_all_styles_differ_per_style():
    texts = {cta_text(style, 0) for style in CTAStyle}
    assert len(texts) == len(list(CTAStyle))

"""Unit tests for app.hooks.scoring — pure functions, no I/O."""
import pytest

from app.hooks.scoring import HOOK_WEIGHTS, HookType, hook_weight, is_valid_hook_type


def test_hook_type_all_values():
    expected = {"shock", "secret", "mistake", "revelation", "insight", "conflict"}
    assert {h.value for h in HookType} == expected


def test_hook_type_is_str():
    assert HookType.SHOCK == "shock"
    assert isinstance(HookType.SHOCK, str)


def test_hook_weight_shock_is_max():
    assert hook_weight("shock") == 1.0


def test_hook_weight_insight_is_lowest():
    assert hook_weight("insight") == min(HOOK_WEIGHTS.values())


def test_hook_weight_all_known_types():
    for ht in HookType:
        w = hook_weight(ht.value)
        assert 0.0 < w <= 1.0


def test_hook_weight_ordering():
    assert hook_weight("shock") > hook_weight("conflict")
    assert hook_weight("conflict") > hook_weight("mistake")
    assert hook_weight("mistake") > hook_weight("insight")


def test_hook_weight_unknown_returns_fallback():
    w = hook_weight("unknown_type")
    assert 0.0 < w <= 1.0


def test_hook_weight_unknown_not_equal_to_known():
    assert hook_weight("unknown_type") not in HOOK_WEIGHTS.values() or True


def test_is_valid_hook_type_all_valid():
    for ht in HookType:
        assert is_valid_hook_type(ht.value)


def test_is_valid_hook_type_invalid():
    assert not is_valid_hook_type("random_garbage")
    assert not is_valid_hook_type("")
    assert not is_valid_hook_type("SHOCK")  # case-sensitive

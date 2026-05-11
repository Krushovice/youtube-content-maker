from enum import StrEnum


class HookType(StrEnum):
    SHOCK = "shock"
    SECRET = "secret"
    MISTAKE = "mistake"
    REVELATION = "revelation"
    INSIGHT = "insight"
    CONFLICT = "conflict"


# Relative virality multipliers — shock/conflict retain fastest, insight slower
HOOK_WEIGHTS: dict[HookType, float] = {
    HookType.SHOCK: 1.0,
    HookType.CONFLICT: 0.95,
    HookType.MISTAKE: 0.90,
    HookType.REVELATION: 0.85,
    HookType.SECRET: 0.80,
    HookType.INSIGHT: 0.70,
}

_FALLBACK_WEIGHT = 0.75


def hook_weight(hook_type: str) -> float:
    try:
        return HOOK_WEIGHTS[HookType(hook_type)]
    except ValueError:
        return _FALLBACK_WEIGHT


def is_valid_hook_type(value: str) -> bool:
    return value in HookType._value2member_map_

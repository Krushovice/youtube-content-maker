from enum import StrEnum


class CTAStyle(StrEnum):
    FOLLOW = "follow"
    SAVE = "save"
    COMMENT = "comment"
    SHARE = "share"
    SUBSCRIBE = "subscribe"


_TEMPLATES: dict[CTAStyle, list[str]] = {
    CTAStyle.FOLLOW: [
        "Follow for more breakdowns like this.",
        "Follow if you want more of this content.",
    ],
    CTAStyle.SAVE: [
        "Save this before it's gone.",
        "Save this — you'll want to watch it again.",
    ],
    CTAStyle.COMMENT: [
        "Comment your take below.",
        "Drop your thoughts in the comments.",
    ],
    CTAStyle.SHARE: [
        "Share this with someone who needs to see it.",
        "Send this to a friend.",
    ],
    CTAStyle.SUBSCRIBE: [
        "Subscribe so you don't miss the next one.",
        "Hit subscribe for weekly breakdowns.",
    ],
}


def cta_text(style: "str | CTAStyle", index: int = 0) -> str:
    """Return CTA text for given style. index cycles through available variants."""
    try:
        key = CTAStyle(style)
    except ValueError:
        key = CTAStyle.FOLLOW
    templates = _TEMPLATES[key]
    return templates[index % len(templates)]

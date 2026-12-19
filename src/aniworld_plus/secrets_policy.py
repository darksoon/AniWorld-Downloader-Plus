"""Which settings hold secrets, shared by every place that prints settings.

Kept free of imports so the light CLI paths can use it without loading config.
"""

from __future__ import annotations

# Settings that are secret even though their name does not say so.
SECRET_KEYS = frozenset(
    {
        "ANIWORLD_WEBHOOK_BODY",
        "ANIWORLD_WEBHOOK_HEADERS",
        "ANIWORLD_WEBHOOK_URL",
    }
)
# A key containing any of these is treated as secret.
SECRET_MARKS = ("TOKEN", "SECRET", "PASS", "KEY", "PRIVATE", "COOKIE", "CREDENTIAL")


def is_secret(key: str) -> bool:
    """True when the value of this setting must not be shown in clear."""
    name = str(key or "").strip().upper()
    return name in SECRET_KEYS or any(mark in name for mark in SECRET_MARKS)

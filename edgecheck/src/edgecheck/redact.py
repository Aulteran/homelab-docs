"""Secret registry and text redaction. Every user-visible error passes through redact()."""

from __future__ import annotations

import threading

_MIN_SECRET_LENGTH = 4
_MASK = "***"

_lock = threading.Lock()
_secrets: set[str] = set()


def register_secret(secret: str) -> None:
    """Remember a secret value so redact() can mask it. Values under 4 chars are ignored."""
    if len(secret) < _MIN_SECRET_LENGTH:
        return
    with _lock:
        _secrets.add(secret)


def clear_secrets() -> None:
    """Forget all registered secrets (used by tests)."""
    with _lock:
        _secrets.clear()


def redact(text: str) -> str:
    """Replace every registered secret in ``text`` with ``***`` (longest secrets first)."""
    with _lock:
        ordered = sorted(_secrets, key=lambda s: (-len(s), s))
    for secret in ordered:
        text = text.replace(secret, _MASK)
    return text

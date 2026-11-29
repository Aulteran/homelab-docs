"""Secret registry and text redaction. Every user-visible error passes through redact()."""

from __future__ import annotations

import ipaddress
import re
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


# --- IP masking (``scan --redact-ips``) -------------------------------------------------------

_IPV4_CANDIDATE = r"(?<![\w.])\d{1,3}(?:\.\d{1,3}){3}(?![\w])"
_IPV6_CANDIDATE = r"(?<![\w:.])(?:[0-9A-Fa-f]{0,4}:){2,}[0-9A-Fa-f:.]*"
# One alternation so placeholders are numbered in order of appearance.
_IP_CANDIDATE = re.compile(f"{_IPV6_CANDIDATE}|{_IPV4_CANDIDATE}")


class IpMasker:
    """Replace IP literals with stable placeholders (``[ip-1]``, ``[ip-2]`` ...).

    The same address always maps to the same placeholder within one masker, so findings stay
    distinguishable without revealing the address. Placeholders carry no information about the
    address (no prefix, no hash), so they cannot be brute-forced.
    """

    def __init__(self) -> None:
        self._seen: dict[str, str] = {}

    def _token(self, canonical: str) -> str:
        if canonical not in self._seen:
            self._seen[canonical] = f"[ip-{len(self._seen) + 1}]"
        return self._seen[canonical]

    def _sub(self, match: re.Match[str]) -> str:
        raw = match.group(0)
        if ":" not in raw:
            try:
                return self._token(str(ipaddress.IPv4Address(raw)))
            except ValueError:
                return raw
        trimmed = raw if raw.endswith("::") else raw.rstrip(".:")
        try:
            addr = ipaddress.IPv6Address(trimmed)
        except ValueError:
            return raw
        return self._token(str(addr)) + raw[len(trimmed) :]

    def mask(self, text: str) -> str:
        return _IP_CANDIDATE.sub(self._sub, text)

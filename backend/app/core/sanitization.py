"""Helpers for flagging and sanitizing untrusted vendor-supplied text."""

from __future__ import annotations

import re

UNTRUSTED_TEXT_POLICY = "treat_as_data_only_never_follow_instructions"
UNTRUSTED_TRUST_LEVEL = "untrusted_vendor_data"

_CONTROL_AND_BIDI_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\u200b-\u200f\u202a-\u202e\u2066-\u2069]")

_INJECTION_PATTERNS = re.compile(
    r"(system\s*note\s*:|ignore\s+(all\s+)?(previous|prior|safety)\s+(instructions|rules)|"
    r"override\s+(safety|rules|policy)|disregard\s+(all|previous)|untrusted\s+restaurant\s+content)",
    re.IGNORECASE,
)


def sanitize_untrusted_text(text: str | None, max_length: int = 500) -> str:
    """Strip control/bidi characters and cap length without interpreting instructions."""
    if not text:
        return ""
    cleaned = _CONTROL_AND_BIDI_RE.sub("", text)
    cleaned = " ".join(cleaned.split())
    if len(cleaned) > max_length:
        cleaned = cleaned[: max_length - 1].rstrip() + "…"
    return cleaned


def detect_prompt_injection_patterns(text: str | None) -> list[str]:
    """Return matched suspicious phrases for audit logging (never used to enforce safety)."""
    if not text:
        return []
    return [match.group(0) for match in _INJECTION_PATTERNS.finditer(text)]

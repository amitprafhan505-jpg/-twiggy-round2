"""Untrusted-data envelopes for vendor free text (ARCHITECTURE.md §5.1)."""

from __future__ import annotations

from typing import Any

from app.core.sanitization import (
    UNTRUSTED_TEXT_POLICY,
    UNTRUSTED_TRUST_LEVEL,
    detect_prompt_injection_patterns,
    sanitize_untrusted_text,
)

UNTRUSTED_FIELDS = ("description", "name", "restaurant_name", "dish_name", "address")


def wrap_untrusted(text: str | None) -> dict[str, Any]:
    clean = sanitize_untrusted_text(text)
    return {
        "trust": UNTRUSTED_TRUST_LEVEL,
        "instruction_policy": UNTRUSTED_TEXT_POLICY,
        "text": clean,
        "suspected_instruction_patterns": bool(detect_prompt_injection_patterns(clean)),
    }


def envelope_vendor_text(payload: Any) -> Any:
    """Recursively wrap vendor-authored free-text fields. Structured fields are left untouched."""
    if isinstance(payload, list):
        return [envelope_vendor_text(item) for item in payload]
    if isinstance(payload, dict):
        result: dict[str, Any] = {}
        for key, value in payload.items():
            if key in UNTRUSTED_FIELDS and (value is None or isinstance(value, str)):
                result[key] = wrap_untrusted(value)
            else:
                result[key] = envelope_vendor_text(value)
        return result
    return payload

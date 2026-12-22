"""Application exception hierarchy mapped to standardized JSON error envelopes."""

from __future__ import annotations

from typing import Any


class AppError(Exception):
    """Domain or HTTP error serialized into `{error: {code, message, details}}`."""

    def __init__(
        self,
        *,
        status_code: int,
        code: str,
        message: str,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.details = details or {}

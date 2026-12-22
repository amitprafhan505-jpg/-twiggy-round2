"""Cryptographic security helpers: bcrypt password hashing and strict JWT management."""

from __future__ import annotations

import secrets
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

import bcrypt
from jose import ExpiredSignatureError, JWTError, jwt

from app.config import Settings

MAX_BCRYPT_PASSWORD_BYTES = 72
BCRYPT_ROUNDS = 12

# Precomputed once at import time for constant-work verification when an email does not exist.
_DUMMY_PASSWORD_HASH: str = bcrypt.hashpw(b"twiggy-timing-equalizer-not-a-real-password", bcrypt.gensalt(rounds=BCRYPT_ROUNDS)).decode("utf-8")


@dataclass(frozen=True)
class DecodedAccessToken:
    user_id: uuid.UUID
    jti: str
    is_eval: bool
    expires_at: datetime


class TokenValidationError(Exception):
    """Raised when a JWT fails signature, algorithm, claim, or expiry checks."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def hash_password(password: str) -> str:
    """Hash a password using bcrypt with a fresh salt; rejects inputs exceeding 72 UTF-8 bytes."""
    encoded = password.encode("utf-8")
    if len(encoded) == 0:
        raise ValueError("Password must not be empty.")
    if len(encoded) > MAX_BCRYPT_PASSWORD_BYTES:
        raise ValueError(f"Password must not exceed {MAX_BCRYPT_PASSWORD_BYTES} UTF-8 bytes.")
    salt = bcrypt.gensalt(rounds=BCRYPT_ROUNDS)
    return bcrypt.hashpw(encoded, salt).decode("utf-8")


def verify_password(password: str, password_hash: str | None) -> bool:
    """Verify a password against a stored bcrypt hash using constant-time comparison."""
    encoded = password.encode("utf-8")
    if len(encoded) == 0 or len(encoded) > MAX_BCRYPT_PASSWORD_BYTES:
        return False
    target_hash = (password_hash or _DUMMY_PASSWORD_HASH).encode("utf-8")
    try:
        matched = bcrypt.checkpw(encoded, target_hash)
    except ValueError:
        return False
    return bool(password_hash) and matched


def create_access_token(
    *,
    user_id: uuid.UUID,
    is_eval: bool,
    settings: Settings,
    expires_delta: timedelta | None = None,
) -> tuple[str, str, datetime]:
    """Create a signed access JWT containing only identity/session metadata (no trusted profile data)."""
    if not settings.jwt_secret:
        raise ValueError("JWT_SECRET must be configured before issuing tokens.")

    now = datetime.now(timezone.utc)
    delta = expires_delta if expires_delta is not None else timedelta(minutes=settings.jwt_expire_minutes)
    expires_at = now + delta
    jti = secrets.token_hex(16)

    claims: dict[str, Any] = {
        "sub": str(user_id),
        "jti": jti,
        "iat": int(now.timestamp()),
        "exp": int(expires_at.timestamp()),
        "typ": "access",
        "is_eval": bool(is_eval),
    }
    token = jwt.encode(claims, settings.jwt_secret, algorithm=settings.jwt_algorithm)
    return token, jti, expires_at


def decode_access_token(token: str, settings: Settings) -> DecodedAccessToken:
    """Strictly verify JWT signature, configured algorithm, expiry, and required claims."""
    if not settings.jwt_secret:
        raise TokenValidationError("SERVER_CONFIG_ERROR", "JWT_SECRET is not configured.")
    if not token or not token.strip():
        raise TokenValidationError("AUTH_REQUIRED", "Bearer token is required.")

    try:
        payload = jwt.decode(
            token,
            settings.jwt_secret,
            algorithms=[settings.jwt_algorithm],
            options={
                "verify_signature": True,
                "verify_exp": True,
                "verify_iat": True,
                "require_exp": True,
                "require_sub": True,
                "require_iat": True,
            },
        )
    except ExpiredSignatureError as exc:
        raise TokenValidationError("TOKEN_EXPIRED", "Authentication token has expired.") from exc
    except JWTError as exc:
        raise TokenValidationError("INVALID_TOKEN", "Authentication token is invalid.") from exc

    if payload.get("typ") != "access":
        raise TokenValidationError("INVALID_TOKEN", "Invalid token type.")

    raw_sub = payload.get("sub")
    raw_jti = payload.get("jti")
    raw_exp = payload.get("exp")

    if not isinstance(raw_sub, str) or not isinstance(raw_jti, str) or not raw_jti.strip():
        raise TokenValidationError("INVALID_TOKEN", "Authentication token is missing required claims.")

    try:
        user_id = uuid.UUID(raw_sub)
    except ValueError as exc:
        raise TokenValidationError("INVALID_TOKEN", "Authentication token subject is invalid.") from exc

    if not isinstance(raw_exp, (int, float)):
        raise TokenValidationError("INVALID_TOKEN", "Authentication token expiry claim is invalid.")

    return DecodedAccessToken(
        user_id=user_id,
        jti=raw_jti.strip(),
        is_eval=bool(payload.get("is_eval", False)),
        expires_at=datetime.fromtimestamp(float(raw_exp), tz=timezone.utc),
    )

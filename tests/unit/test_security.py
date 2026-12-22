"""Phase 2 unit tests for bcrypt password hashing and strict JWT verification."""

from __future__ import annotations

import base64
import json
import secrets
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from jose import jwt

from app.config import Settings
from app.core.security import (
    TokenValidationError,
    create_access_token,
    decode_access_token,
    hash_password,
    verify_password,
)


def _make_settings(secret: str | None = None) -> Settings:
    return Settings(
        _env_file=None,
        app_env="test",
        jwt_secret=secret or secrets.token_urlsafe(48),
        jwt_algorithm="HS256",
        jwt_expire_minutes=60,
    )


def test_bcrypt_hash_is_salted_and_verifies() -> None:
    h1 = hash_password("StrongPass!234")
    h2 = hash_password("StrongPass!234")
    assert h1.startswith("$2")
    assert h1 != h2
    assert h1 != "StrongPass!234"
    assert verify_password("StrongPass!234", h1) is True
    assert verify_password("WrongPass!234", h1) is False
    assert verify_password("StrongPass!234", None) is False


def test_bcrypt_rejects_empty_or_oversized_password() -> None:
    with pytest.raises(ValueError):
        hash_password("")
    with pytest.raises(ValueError):
        hash_password("a" * 73)


def test_jwt_roundtrip_and_claims() -> None:
    settings = _make_settings()
    uid = uuid.uuid4()
    token, jti, _exp = create_access_token(user_id=uid, is_eval=True, settings=settings)

    decoded = decode_access_token(token, settings)
    assert decoded.user_id == uid
    assert decoded.jti == jti
    assert decoded.is_eval is True


def test_jwt_rejects_expired_token() -> None:
    settings = _make_settings()
    token, _jti, _exp = create_access_token(
        user_id=uuid.uuid4(),
        is_eval=False,
        settings=settings,
        expires_delta=timedelta(seconds=-10),
    )
    with pytest.raises(TokenValidationError) as exc_info:
        decode_access_token(token, settings)
    assert exc_info.value.code == "TOKEN_EXPIRED"


def test_jwt_rejects_wrong_signature() -> None:
    settings_a = _make_settings()
    settings_b = _make_settings()
    token, _jti, _exp = create_access_token(user_id=uuid.uuid4(), is_eval=False, settings=settings_a)

    with pytest.raises(TokenValidationError) as exc_info:
        decode_access_token(token, settings_b)
    assert exc_info.value.code == "INVALID_TOKEN"


def test_jwt_rejects_alg_none_forgery() -> None:
    settings = _make_settings()
    now = int(datetime.now(timezone.utc).timestamp())
    header = base64.urlsafe_b64encode(json.dumps({"alg": "none", "typ": "JWT"}).encode()).rstrip(b"=")
    payload = base64.urlsafe_b64encode(
        json.dumps(
            {
                "sub": str(uuid.uuid4()),
                "jti": secrets.token_hex(8),
                "iat": now,
                "exp": now + 3600,
                "typ": "access",
            }
        ).encode()
    ).rstrip(b"=")
    forged = f"{header.decode()}.{payload.decode()}."

    with pytest.raises(TokenValidationError) as exc_info:
        decode_access_token(forged, settings)
    assert exc_info.value.code == "INVALID_TOKEN"


def test_jwt_rejects_missing_claims_and_bad_type() -> None:
    settings = _make_settings()
    assert settings.jwt_secret is not None
    now = int(datetime.now(timezone.utc).timestamp())

    wrong_type = jwt.encode(
        {"sub": str(uuid.uuid4()), "jti": "abc", "iat": now, "exp": now + 600, "typ": "refresh"},
        settings.jwt_secret,
        algorithm="HS256",
    )
    with pytest.raises(TokenValidationError):
        decode_access_token(wrong_type, settings)

    bad_sub = jwt.encode(
        {"sub": "not-a-uuid", "jti": "abc", "iat": now, "exp": now + 600, "typ": "access"},
        settings.jwt_secret,
        algorithm="HS256",
    )
    with pytest.raises(TokenValidationError):
        decode_access_token(bad_sub, settings)

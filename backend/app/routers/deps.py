"""Shared FastAPI dependencies for settings, database sessions, and JWT authentication."""

from __future__ import annotations

from dataclasses import dataclass

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.config import Settings
from app.core.errors import AppError
from app.core.security import DecodedAccessToken, TokenValidationError, decode_access_token
from app.db.models import RevokedToken, User
from app.db.session import get_db

_bearer_scheme = HTTPBearer(auto_error=False)


@dataclass(frozen=True)
class AuthContext:
    user: User
    token: DecodedAccessToken
    raw_token: str


def get_app_settings(request: Request) -> Settings:
    return request.app.state.settings


def get_auth_context(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer_scheme),
    settings: Settings = Depends(get_app_settings),
    db: Session = Depends(get_db),
) -> AuthContext:
    """Validate Bearer JWT signature, expiry, revocation, and DB user existence on every request."""
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise AppError(
            status_code=401,
            code="AUTH_REQUIRED",
            message="Missing or invalid Authorization Bearer token.",
        )

    try:
        decoded = decode_access_token(credentials.credentials, settings)
    except TokenValidationError as exc:
        raise AppError(status_code=401, code=exc.code, message=exc.message) from exc

    revoked = db.get(RevokedToken, decoded.jti)
    if revoked is not None:
        raise AppError(
            status_code=401,
            code="TOKEN_REVOKED",
            message="Authentication token has been revoked.",
        )

    user = db.get(User, decoded.user_id)
    if user is None:
        raise AppError(
            status_code=401,
            code="USER_NOT_FOUND",
            message="Authenticated user no longer exists.",
        )
    if not user.is_active:
        raise AppError(
            status_code=401,
            code="USER_INACTIVE",
            message="Authenticated user account is inactive.",
        )

    return AuthContext(user=user, token=decoded, raw_token=credentials.credentials)


def get_current_user(auth: AuthContext = Depends(get_auth_context)) -> User:
    return auth.user

"""Authentication and isolated user-profile endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app.config import Settings
from app.db.models import User
from app.db.session import get_db
from app.routers.deps import AuthContext, get_app_settings, get_auth_context, get_current_user
from app.schemas.auth import (
    AuthTokenResponse,
    LoginRequest,
    LogoutResponse,
    ProfileUpdateRequest,
    RegisterRequest,
    UserMeResponse,
)
from app.services.auth_service import (
    login_user,
    register_user,
    revoke_token,
    serialize_user_me,
    update_user_profile,
)

router = APIRouter(prefix="/api", tags=["auth"])


@router.post("/auth/register", response_model=AuthTokenResponse, status_code=status.HTTP_201_CREATED)
def register(
    payload: RegisterRequest,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> AuthTokenResponse:
    return register_user(db, payload, settings)


@router.post("/auth/login", response_model=AuthTokenResponse)
def login(
    payload: LoginRequest,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> AuthTokenResponse:
    return login_user(db, payload, settings)


@router.post("/auth/logout", response_model=LogoutResponse)
def logout(
    auth: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> LogoutResponse:
    revoke_token(db, jti=auth.token.jti, user_id=auth.user.id, expires_at=auth.token.expires_at)
    return LogoutResponse(revoked=True)


@router.get("/me", response_model=UserMeResponse)
def get_me(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> UserMeResponse:
    return serialize_user_me(db, current_user)


@router.patch("/me/profile", response_model=UserMeResponse)
def patch_my_profile(
    payload: ProfileUpdateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> UserMeResponse:
    return update_user_profile(db, current_user, payload)

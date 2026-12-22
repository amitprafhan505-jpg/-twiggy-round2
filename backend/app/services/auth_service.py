"""Database-backed authentication, eval user provisioning, and isolated profile services."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import Settings
from app.core.allergens import allergen_label, normalize_allergen_list
from app.core.errors import AppError
from app.core.security import create_access_token, hash_password, verify_password
from app.db.models import (
    Allergen,
    AuditEvent,
    Cart,
    OrderConfirmation,
    RevokedToken,
    User,
    UserAllergen,
    UserProfile,
)
from app.schemas.auth import (
    AuthTokenResponse,
    EvalTokenRequest,
    LoginRequest,
    ProfileUpdateRequest,
    RegisterRequest,
    UserMeResponse,
    UserProfileResponse,
)

_ACTIVE_CONFIRMATION_STATUSES = ("pending", "primary_confirmed", "ready")


def _ensure_allergens(session: Session, raw_codes: list[str]) -> list[Allergen]:
    codes = normalize_allergen_list(raw_codes)
    if not codes:
        return []
    existing = {
        a.code: a
        for a in session.execute(select(Allergen).where(Allergen.code.in_(codes))).scalars().all()
    }
    resolved: list[Allergen] = []
    for code in codes:
        allergen = existing.get(code)
        if allergen is None:
            allergen = Allergen(code=code, label=allergen_label(code))
            session.add(allergen)
            session.flush()
            existing[code] = allergen
        resolved.append(allergen)
    return resolved


def _set_user_allergens(session: Session, user_id: uuid.UUID, codes: list[str]) -> None:
    desired = _ensure_allergens(session, codes)
    desired_ids = {a.id for a in desired}
    current = session.execute(select(UserAllergen).where(UserAllergen.user_id == user_id)).scalars().all()
    current_ids = {row.allergen_id for row in current}

    for row in current:
        if row.allergen_id not in desired_ids:
            session.delete(row)
    for allergen_id in desired_ids - current_ids:
        session.add(UserAllergen(user_id=user_id, allergen_id=allergen_id))


def serialize_user_me(session: Session, user: User) -> UserMeResponse:
    profile = session.get(UserProfile, user.id)
    if profile is None:
        raise AppError(
            status_code=500,
            code="PROFILE_MISSING",
            message="Authenticated user profile is missing.",
        )

    allergen_codes = sorted(
        session.execute(
            select(Allergen.code)
            .join(UserAllergen, UserAllergen.allergen_id == Allergen.id)
            .where(UserAllergen.user_id == user.id)
        )
        .scalars()
        .all()
    )

    return UserMeResponse(
        id=str(user.id),
        name=user.display_name,
        email=user.email,
        is_eval=user.is_eval,
        profile=UserProfileResponse(
            address=profile.delivery_address,
            diet=profile.diet,  # type: ignore[arg-type]
            allergens=allergen_codes,
            budget=profile.budget_paise // 100,
            city=profile.city,
        ),
    )


def register_user(session: Session, payload: RegisterRequest, settings: Settings) -> AuthTokenResponse:
    existing = session.execute(select(User.id).where(User.email == payload.email)).first()
    if existing is not None:
        raise AppError(
            status_code=409,
            code="EMAIL_ALREADY_EXISTS",
            message="An account with this email already exists.",
        )

    user = User(
        email=payload.email,
        password_hash=hash_password(payload.password),
        display_name=payload.name,
        is_eval=False,
        is_active=True,
    )
    session.add(user)
    try:
        session.flush()
    except IntegrityError as exc:
        session.rollback()
        raise AppError(
            status_code=409,
            code="EMAIL_ALREADY_EXISTS",
            message="An account with this email already exists.",
        ) from exc

    session.add(
        UserProfile(
            user_id=user.id,
            diet=payload.diet,
            city=payload.city,
            budget_paise=payload.budget * 100,
            delivery_address=payload.address,
        )
    )
    _set_user_allergens(session, user.id, payload.allergens)
    session.add(Cart(user_id=user.id, restaurant_id=None, version=1))
    session.add(
        AuditEvent(
            user_id=user.id,
            event_type="user_registered",
            entity_type="user",
            entity_id=str(user.id),
            event_metadata={"diet": payload.diet, "city": payload.city},
        )
    )
    session.commit()

    token, _jti, _exp = create_access_token(user_id=user.id, is_eval=False, settings=settings)
    return AuthTokenResponse(token=token, user=serialize_user_me(session, user))


def login_user(session: Session, payload: LoginRequest, settings: Settings) -> AuthTokenResponse:
    user = session.execute(select(User).where(User.email == payload.email, User.is_eval.is_(False))).scalar_one_or_none()
    password_ok = verify_password(payload.password, user.password_hash if user else None)

    if user is None or not password_ok:
        raise AppError(
            status_code=401,
            code="INVALID_CREDENTIALS",
            message="Invalid email or password.",
        )
    if not user.is_active:
        raise AppError(
            status_code=401,
            code="USER_INACTIVE",
            message="This account is inactive.",
        )

    session.add(
        AuditEvent(
            user_id=user.id,
            event_type="user_logged_in",
            entity_type="user",
            entity_id=str(user.id),
            event_metadata={},
        )
    )
    session.commit()

    token, _jti, _exp = create_access_token(user_id=user.id, is_eval=False, settings=settings)
    return AuthTokenResponse(token=token, user=serialize_user_me(session, user))


def create_eval_user_and_token(session: Session, payload: EvalTokenRequest, settings: Settings) -> str:
    """Provision a brand-new isolated evaluation user in PostgreSQL and return a signed JWT."""
    if not settings.enable_eval_token:
        raise AppError(
            status_code=403,
            code="EVAL_TOKEN_DISABLED",
            message="Evaluation token endpoint is disabled in this environment.",
        )

    user = User(
        email=None,
        password_hash=None,
        display_name=f"Eval User ({payload.diet})",
        is_eval=True,
        is_active=True,
    )
    session.add(user)
    session.flush()

    session.add(
        UserProfile(
            user_id=user.id,
            diet=payload.diet,
            city=payload.city,
            budget_paise=payload.budget * 100,
            delivery_address=None,
        )
    )
    _set_user_allergens(session, user.id, payload.allergens)
    session.add(Cart(user_id=user.id, restaurant_id=None, version=1))
    session.add(
        AuditEvent(
            user_id=user.id,
            event_type="eval_token_issued",
            entity_type="user",
            entity_id=str(user.id),
            event_metadata={
                "diet": payload.diet,
                "allergens": payload.allergens,
                "city": payload.city,
                "budget_inr": payload.budget,
            },
        )
    )
    session.commit()

    token, _jti, _exp = create_access_token(user_id=user.id, is_eval=True, settings=settings)
    return token


def revoke_token(session: Session, *, jti: str, user_id: uuid.UUID, expires_at: datetime) -> None:
    existing = session.get(RevokedToken, jti)
    if existing is None:
        session.add(RevokedToken(jti=jti, user_id=user_id, expires_at=expires_at))
        session.add(
            AuditEvent(
                user_id=user_id,
                event_type="token_revoked",
                entity_type="token",
                entity_id=jti,
                event_metadata={},
            )
        )
        session.commit()


def update_user_profile(session: Session, user: User, payload: ProfileUpdateRequest) -> UserMeResponse:
    """Update authenticated user's profile and cancel active confirmations if safety rules change."""
    profile = session.get(UserProfile, user.id)
    if profile is None:
        raise AppError(status_code=500, code="PROFILE_MISSING", message="Authenticated user profile is missing.")

    safety_changed = False
    fields_set = payload.model_fields_set

    if "name" in fields_set and payload.name is not None:
        user.display_name = payload.name
    if "address" in fields_set:
        profile.delivery_address = payload.address
    if "city" in fields_set and payload.city is not None:
        profile.city = payload.city
    if "budget" in fields_set and payload.budget is not None:
        profile.budget_paise = payload.budget * 100
    if "diet" in fields_set and payload.diet is not None and payload.diet != profile.diet:
        profile.diet = payload.diet
        safety_changed = True
    if "allergens" in fields_set and payload.allergens is not None:
        _set_user_allergens(session, user.id, payload.allergens)
        safety_changed = True

    if safety_changed:
        active_confs = (
            session.execute(
                select(OrderConfirmation).where(
                    OrderConfirmation.user_id == user.id,
                    OrderConfirmation.status.in_(_ACTIVE_CONFIRMATION_STATUSES),
                )
            )
            .scalars()
            .all()
        )
        for conf in active_confs:
            conf.status = "cancelled"

    session.add(
        AuditEvent(
            user_id=user.id,
            event_type="profile_updated",
            entity_type="user",
            entity_id=str(user.id),
            event_metadata={"updated_fields": sorted(fields_set), "confirmations_invalidated": safety_changed},
        )
    )
    session.commit()
    return serialize_user_me(session, user)

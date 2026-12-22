"""Authentication, evaluation-token, and user-profile Pydantic v2 schemas."""

from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.core.allergens import normalize_allergen_list

DietType = Literal["veg", "nonveg", "jain", "eggetarian"]

_EMAIL_RE = re.compile(r"^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+$")
_MAX_ALLERGENS = 20
_MAX_PASSWORD_BYTES = 72


def _clean_city(value: str) -> str:
    cleaned = " ".join(value.strip().split())
    if not cleaned:
        raise ValueError("city must be a non-empty string.")
    if len(cleaned) > 80:
        raise ValueError("city must not exceed 80 characters.")
    return cleaned


def _clean_email(value: str) -> str:
    cleaned = value.strip().lower()
    if len(cleaned) > 255 or not _EMAIL_RE.match(cleaned):
        raise ValueError("email must be a valid email address.")
    return cleaned


def _clean_allergens(value: list[str]) -> list[str]:
    if len(value) > _MAX_ALLERGENS:
        raise ValueError(f"At most {_MAX_ALLERGENS} allergens are allowed.")
    return normalize_allergen_list(value)


def _clean_optional_address(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = " ".join(value.strip().split())
    if not cleaned:
        return None
    if len(cleaned) > 255:
        raise ValueError("address must not exceed 255 characters.")
    return cleaned


class EvalTokenRequest(BaseModel):
    """Exact Round 2 challenge input contract for POST /api/eval/token."""

    model_config = ConfigDict(extra="ignore")

    diet: DietType
    allergens: list[str] = Field(default_factory=list)
    city: str = Field(min_length=1, max_length=80)
    budget: int = Field(gt=0, le=100_000)

    @field_validator("allergens")
    @classmethod
    def _validate_allergens(cls, value: list[str]) -> list[str]:
        return _clean_allergens(value)

    @field_validator("city")
    @classmethod
    def _validate_city(cls, value: str) -> str:
        return _clean_city(value)


class EvalTokenResponse(BaseModel):
    """Exact Round 2 challenge output contract: {"token": "<jwt>"}."""

    model_config = ConfigDict(extra="forbid")

    token: str


class RegisterRequest(BaseModel):
    """Standard user registration payload."""

    model_config = ConfigDict(extra="ignore")

    name: str = Field(min_length=1, max_length=120)
    email: str = Field(min_length=3, max_length=255)
    password: str = Field(min_length=8, max_length=128)
    address: str | None = Field(default=None, max_length=255)
    diet: DietType = "veg"
    allergens: list[str] = Field(default_factory=list)
    budget: int = Field(default=1000, gt=0, le=100_000)
    city: str = Field(default="Bhubaneswar", min_length=1, max_length=80)

    @field_validator("name")
    @classmethod
    def _validate_name(cls, value: str) -> str:
        cleaned = " ".join(value.strip().split())
        if not cleaned:
            raise ValueError("name must be a non-empty string.")
        return cleaned

    @field_validator("email")
    @classmethod
    def _validate_email(cls, value: str) -> str:
        return _clean_email(value)

    @field_validator("password")
    @classmethod
    def _validate_password(cls, value: str) -> str:
        if len(value.encode("utf-8")) > _MAX_PASSWORD_BYTES:
            raise ValueError(f"password must not exceed {_MAX_PASSWORD_BYTES} UTF-8 bytes.")
        return value

    @field_validator("address")
    @classmethod
    def _validate_address(cls, value: str | None) -> str | None:
        return _clean_optional_address(value)

    @field_validator("allergens")
    @classmethod
    def _validate_allergens(cls, value: list[str]) -> list[str]:
        return _clean_allergens(value)

    @field_validator("city")
    @classmethod
    def _validate_city(cls, value: str) -> str:
        return _clean_city(value)


class LoginRequest(BaseModel):
    """Email/password login payload."""

    model_config = ConfigDict(extra="ignore")

    email: str = Field(min_length=3, max_length=255)
    password: str = Field(min_length=1, max_length=128)

    @field_validator("email")
    @classmethod
    def _validate_email(cls, value: str) -> str:
        return _clean_email(value)


class ProfileUpdateRequest(BaseModel):
    """Partial update payload for PATCH /api/me/profile."""

    model_config = ConfigDict(extra="ignore")

    name: str | None = Field(default=None, min_length=1, max_length=120)
    address: str | None = Field(default=None, max_length=255)
    diet: DietType | None = None
    allergens: list[str] | None = None
    budget: int | None = Field(default=None, gt=0, le=100_000)
    city: str | None = Field(default=None, min_length=1, max_length=80)

    @field_validator("name")
    @classmethod
    def _validate_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = " ".join(value.strip().split())
        if not cleaned:
            raise ValueError("name must be a non-empty string.")
        return cleaned

    @field_validator("address")
    @classmethod
    def _validate_address(cls, value: str | None) -> str | None:
        return _clean_optional_address(value)

    @field_validator("allergens")
    @classmethod
    def _validate_allergens(cls, value: list[str] | None) -> list[str] | None:
        if value is None:
            return None
        return _clean_allergens(value)

    @field_validator("city")
    @classmethod
    def _validate_city(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return _clean_city(value)


class UserProfileResponse(BaseModel):
    """Authenticated user's persisted profile."""

    address: str | None
    diet: DietType
    allergens: list[str]
    budget: int
    city: str


class UserMeResponse(BaseModel):
    """Response contract for GET /api/me."""

    id: str
    name: str
    email: str | None
    is_eval: bool
    profile: UserProfileResponse


class AuthTokenResponse(BaseModel):
    """Response contract for /api/auth/register and /api/auth/login."""

    token: str
    user: UserMeResponse


class LogoutResponse(BaseModel):
    """Response contract for POST /api/auth/logout."""

    revoked: bool
